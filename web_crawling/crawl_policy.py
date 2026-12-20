"""Per-crawl request budgets and conservative robots decisions."""
import asyncio
import re
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlsplit, urlunsplit


class PolicyDenied(ValueError):
    """A request exceeded the configured crawl policy."""


@dataclass(frozen=True)
class CrawlPolicy:
    max_requests: int = 300
    max_seconds: float = 300
    max_pending: int = 1000
    max_retries: int = 2
    html_bytes: int = 2 * 1024 * 1024
    sitemap_bytes: int = 5 * 1024 * 1024
    robots_bytes: int = 512 * 1024

    def __post_init__(self):
        if min(self.max_requests, self.max_seconds, self.max_pending, self.html_bytes,
               self.sitemap_bytes, self.robots_bytes) <= 0 or self.max_retries < 0:
            raise ValueError('Crawl policy limits must be positive and retries nonnegative')


ACTIVE_POLICY = ContextVar('crawl_policy', default=None)
AGENT = 'PortfolioWebCrawler'


def _robots_path(value):
    # Preserve escaped reserved characters and normalize unreserved escapes.
    def normalize(match):
        char = chr(int(match.group()[1:], 16))
        return char if char.isascii() and (char.isalnum() or char in '-._~') else match.group().upper()
    return quote(re.sub(r'%[0-9a-fA-F]{2}', normalize, value), safe="/%?=:+&!$'()*;,@-._~")


def _matches_pattern(pattern, path):
    end = pattern.endswith('$')
    parts = (pattern[:-1] if end else pattern).split('*')
    if not path.startswith(parts[0]):
        return False
    position = len(parts[0])
    for part in parts[1:-1]:
        found = path.find(part, position)
        if found < 0:
            return False
        position = found + len(part)
    if len(parts) == 1:
        return position == len(path) if end else True
    last = parts[-1]
    if end:
        return path.endswith(last) and len(path) - len(last) >= position
    return path.find(last, position) >= 0


class RobotsRules:
    def __init__(self, text='', denied=False):
        self.denied = denied
        self.groups = []
        agents, rules = [], []
        for line in text.splitlines():
            line = line.split('#', 1)[0].strip()
            if ':' not in line:
                continue
            key, value = (part.strip() for part in line.split(':', 1))
            key = key.casefold()
            if key == 'user-agent':
                if rules:
                    self.groups.append((agents, rules))
                    agents, rules = [], []
                agents.append(value.casefold())
            elif key in {'allow', 'disallow'} and agents:
                rules.append((key == 'allow', value))
        if agents:
            self.groups.append((agents, rules))

    def can_fetch(self, agent, url):
        if self.denied:
            return False
        agent = agent.casefold()
        matches = []
        for agents, rules in self.groups:
            specificity = max((len(name) if name != '*' else 0 for name in agents
                               if name == '*' or (name and name in agent)), default=-1)
            if specificity >= 0:
                matches.append((specificity, rules))
        if not matches:
            return True
        best = max(score for score, _ in matches)
        parts = urlsplit(url)
        path = _robots_path((parts.path or '/') + ('?' + parts.query if parts.query else ''))
        decisions = []
        for score, rules in matches:
            if score != best:
                continue
            for allow, pattern in rules:
                if not pattern.startswith('/'):
                    continue
                pattern = _robots_path(pattern)
                if _matches_pattern(pattern, path):
                    decisions.append((len(pattern.replace('*', '')), allow))
        return max(decisions, default=(0, True))[1]


def origin_url(url):
    parts = urlsplit(url)
    host = (parts.hostname or '').lower()
    if ':' in host:
        host = f'[{host}]'
    default = 443 if parts.scheme.lower() == 'https' else 80
    authority = host if parts.port in (None, default) else f'{host}:{parts.port}'
    return urlunsplit((parts.scheme.lower(), authority, '', '', ''))


def retry_delay(value, now=None):
    if not value:
        return 0.0
    try:
        return max(0.0, float(int(value)))
    except ValueError:
        try:
            return max(0.0, parsedate_to_datetime(value).timestamp() - (time.time() if now is None else now))
        except (TypeError, ValueError, OverflowError):
            return 0.0


class CrawlBudget:
    def __init__(self, policy, interval):
        self.policy = policy
        self.interval = max(0, interval)
        self.deadline = time.monotonic() + policy.max_seconds
        self.attempts = 0
        self.denials = 0
        self.next_start = 0.0
        self.robots = {}
        self._lock = threading.Lock()
        self._async_lock = asyncio.Lock()
        self._robots_lock = asyncio.Lock()

    def reserve(self, delay=0):
        with self._lock:
            now = time.monotonic()
            start = max(now, self.next_start, now + delay)
            if self.attempts >= self.policy.max_requests or start >= self.deadline:
                self.denials += 1
                raise PolicyDenied('Request or time budget exhausted')
            self.attempts += 1
            self.next_start = start + self.interval
            return max(0.0, start - now)

    def wait(self, delay=0):
        time.sleep(self.reserve(delay))

    async def wait_async(self, delay=0):
        async with self._async_lock:
            wait = self.reserve(delay)
        await asyncio.sleep(wait)

    def robots_allowed(self, url):
        parser = self.robots.get(origin_url(url))
        if parser is None or not parser.can_fetch(AGENT, url):
            self.denials += 1
            raise PolicyDenied('Robots policy disallows request')

    def remember_robots(self, origin, status, text):
        self.robots[origin] = RobotsRules(text if 200 <= status < 300 else '',
                                         denied=not (200 <= status < 300 or status in {404, 410}))

    def check_time(self):
        if time.monotonic() >= self.deadline:
            self.denials += 1
            raise PolicyDenied('Crawl time budget exhausted')

    def exhausted(self):
        return self.attempts >= self.policy.max_requests or time.monotonic() >= self.deadline
