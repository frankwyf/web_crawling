import asyncio
import re
import time
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from functools import wraps
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from tqdm import tqdm

from .crawl_policy import ACTIVE_POLICY, CrawlBudget, CrawlPolicy, PolicyDenied, origin_url, retry_delay
from .storage import atomic_write_json, read_index, validate_index

try:
    import httpx
except ImportError:  # pragma: no cover - handled by runtime guard
    httpx = None

RED_COLOR = '\033[91m'
BLUE_COLOR = '\033[94m'
YELLOW_COLOR = '\033[93m'
GREEN_COLOR = '\033[92m'
GREY_COLOR = '\033[90m'
END_COLOR = '\033[0m'

DEFAULT_BASE_URL = 'https://quotes.toscrape.com'
DEFAULT_POLITENESS_INTERVAL = 1.0
DEFAULT_INDEX_FILE = 'invert_index.json'
DEFAULT_CRAWL_REPORT_FILE = 'crawl_report.json'
DEFAULT_WEB_HOST = '127.0.0.1'
DEFAULT_WEB_PORT = 8000
REQUEST_TIMEOUT = 15
CONNECT_TIMEOUT = 5
MAX_REDIRECTS = 5
REDIRECT_STATUSES = {301, 302, 303, 307, 308}
REQUEST_HEADERS = {
    'User-Agent': 'PortfolioWebCrawler/1.0 (+https://github.com/frankwyf/web_crawling)'
}
MAX_RETRIES = 3
RETRY_STATUS_CODES = (429, 500, 502, 503, 504)
DEFAULT_CRAWL_MODE = 'sync'
DEFAULT_ASYNC_CONCURRENCY = 8
DEFAULT_CRAWL_PROFILE = 'generic'
CRAWL_PROFILES = {'generic', 'quotes'}
_TRACKING_QUERY_KEYS = {'dclid', 'fbclid', 'gclid', 'mc_cid', 'mc_eid', 'msclkid'}

index = {}


@dataclass
class CrawlStats:
    started_at: str
    finished_at: str
    base_url: str
    pages_crawled: int
    pages_failed: int
    total_tokens: int
    unique_tokens: int
    avg_tokens_per_page: float
    discovered_links: int
    sitemap_seeds: int
    duration_seconds: float
    request_attempts: int = 0
    policy_denials: int = 0


@dataclass(frozen=True)
class _FetchedPage:
    html: str
    url: str
    resolution_url: str


LAST_CRAWL_STATS: Optional[CrawlStats] = None


class CrawlerSession(requests.Session):
    def resolve_redirects(self, *args, **kwargs):
        # Requests prepares Response.next even when redirects are disabled.
        # That preparation consumes the redirect body. The crawler owns redirects.
        if kwargs.get('yield_requests'):
            return iter(())
        return super().resolve_redirects(*args, **kwargs)


def _build_session():
    session = CrawlerSession()
    session.trust_env = False
    adapter = HTTPAdapter(max_retries=0)
    session.mount('http://', adapter)
    session.mount('https://', adapter)
    session.headers.update(REQUEST_HEADERS)
    return session


def _with_crawl_policy(func):
    """Give each crawl its own budget, including tasks and sitemap requests."""
    import inspect

    def activate(args, kwargs):
        policy = kwargs.get('policy') or CrawlPolicy()
        interval = kwargs.get('politeness_interval', args[1] if len(args) > 1 else 0)
        budget = CrawlBudget(policy, interval)
        return budget, ACTIVE_POLICY.set(budget)

    def finish(budget, token):
        ACTIVE_POLICY.reset(token)

    if inspect.iscoroutinefunction(func):
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            budget, token = activate(args, kwargs)
            try:
                return await func(*args, **kwargs)
            finally:
                finish(budget, token)
        return async_wrapper

    @wraps(func)
    def wrapper(*args, **kwargs):
        budget, token = activate(args, kwargs)
        try:
            return func(*args, **kwargs)
        finally:
            finish(budget, token)
    return wrapper


def _normalize_url(base_url, href):
    if not href:
        return None
    if href.startswith('#'):
        return None
    try:
        normalized = urljoin(base_url, href)
        parsed = urlparse(normalized)
        if (parsed.scheme not in {'http', 'https'} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None):
            return None
        parsed.port
    except ValueError:
        return None

    query_params = parse_qsl(parsed.query, keep_blank_values=True)
    query_params = [
        (key, value)
        for key, value in query_params
        if not key.casefold().startswith('utm_') and key.casefold() not in _TRACKING_QUERY_KEYS
    ]
    clean_query = urlencode(query_params)

    clean_path = parsed.path.rstrip('/')
    clean = f'{parsed.scheme}://{parsed.netloc}{clean_path}'
    if clean_query:
        clean += f'?{clean_query}'
    return clean


def _is_same_origin(base_url, candidate):
    def origin(url):
        parsed = urlparse(url)
        scheme = parsed.scheme.lower()
        hostname = parsed.hostname
        if scheme not in {'http', 'https'} or not hostname:
            return None

        port = parsed.port
        if port is None:
            port = 443 if scheme == 'https' else 80
        return scheme, hostname, port

    try:
        base_origin = origin(base_url)
        return base_origin is not None and base_origin == origin(candidate)
    except ValueError:
        return False


def _allowed_request_url(base_url, candidate):
    try:
        parsed = urlparse(candidate)
        return (
            parsed.username is None
            and parsed.password is None
            and _is_same_origin(base_url, candidate)
        )
    except ValueError:
        return False


def _redirect_target(base_url, current_url, response, visited):
    if response.status_code not in REDIRECT_STATUSES:
        return None
    location = response.headers.get('Location', '').strip()
    if not location or len(visited) > MAX_REDIRECTS:
        raise ValueError('Missing redirect location or redirect limit exceeded')
    target = urljoin(current_url, location)
    if not _allowed_request_url(base_url, target) or target in visited:
        raise ValueError('Rejected redirect target')
    return target


def _check_content_type(response, allowed, budget):
    content_type = response.headers.get('Content-Type', '').split(';', 1)[0].strip().lower()
    if content_type and content_type not in allowed:
        if budget:
            budget.denials += 1
        raise PolicyDenied('Unexpected response content type')


def _read_sync(response, limit, budget):
    chunks = []
    size = 0
    for chunk in response.iter_content(chunk_size=16384):
        if budget:
            budget.check_time()
        size += len(chunk)
        if size > limit:
            if budget:
                budget.denials += 1
            raise PolicyDenied('Response exceeds byte budget')
        chunks.append(chunk)
    return b''.join(chunks).decode(response.encoding or 'utf-8', errors='replace')


async def _read_async(response, limit, budget):
    chunks = []
    size = 0
    async for chunk in response.aiter_bytes(chunk_size=16384):
        if budget:
            budget.check_time()
        size += len(chunk)
        if size > limit:
            if budget:
                budget.denials += 1
            raise PolicyDenied('Response exceeds byte budget')
        chunks.append(chunk)
    return b''.join(chunks).decode(response.encoding or 'utf-8', errors='replace')


def _ensure_robots_sync(url, session, budget):
    origin = origin_url(url)
    if origin not in budget.robots:
        try:
            response = _request_sync(origin + '/robots.txt', session, robots=True)
            try:
                text = ''
                if 200 <= response.status_code < 300:
                    _check_content_type(response, {'text/plain'}, budget)
                    text = _read_sync(response, budget.policy.robots_bytes, budget)
                budget.remember_robots(origin, response.status_code, text)
            finally:
                response.close()
        except (requests.RequestException, ValueError):
            budget.remember_robots(origin, 503, '')
    budget.robots_allowed(url)


async def _ensure_robots_async(url, client, budget):
    origin = origin_url(url)
    async with budget._robots_lock:
        if origin not in budget.robots:
            try:
                response = await _request_async(origin + '/robots.txt', client, robots=True)
                try:
                    text = ''
                    if 200 <= response.status_code < 300:
                        _check_content_type(response, {'text/plain'}, budget)
                        text = await _read_async(response, budget.policy.robots_bytes, budget)
                    budget.remember_robots(origin, response.status_code, text)
                finally:
                    await response.aclose()
            except (httpx.HTTPError, httpx.InvalidURL, ValueError):
                budget.remember_robots(origin, 503, '')
    budget.robots_allowed(url)


def _request_sync(url, session, robots=False):
    if not _allowed_request_url(url, url):
        raise ValueError('Rejected request URL')
    budget = ACTIVE_POLICY.get()
    if budget and not robots:
        _ensure_robots_sync(url, session, budget)
    current = url
    visited = {current}
    retries = 0
    delay = 0
    while True:
        if not _allowed_request_url(url, current):
            raise ValueError('Rejected request URL')
        if budget:
            if not robots:
                budget.robots_allowed(current)
            budget.wait(delay)
            delay = 0
        try:
            response = session.get(
                current, timeout=(CONNECT_TIMEOUT, REQUEST_TIMEOUT), allow_redirects=False, stream=True
            )
        except requests.RequestException:
            if not budget or retries >= budget.policy.max_retries:
                raise
            delay = 0.4 * (2 ** retries)
            retries += 1
            continue
        if budget and response.status_code in RETRY_STATUS_CODES and retries < budget.policy.max_retries:
            delay = retry_delay(response.headers.get('Retry-After')) or 0.4 * (2 ** retries)
            response.close()
            retries += 1
            continue
        if not _allowed_request_url(url, str(response.url)):
            response.close()
            raise ValueError('Rejected response URL')
        try:
            target = _redirect_target(url, str(response.url), response, visited)
        except ValueError:
            response.close()
            raise
        if target is None:
            return response
        response.close()
        visited.add(target)
        current = target


async def _request_async(url, client, robots=False):
    if not _allowed_request_url(url, url):
        raise ValueError('Rejected request URL')
    budget = ACTIVE_POLICY.get()
    if budget and not robots:
        await _ensure_robots_async(url, client, budget)
    current = url
    visited = {current}
    retries = 0
    delay = 0
    while True:
        if not _allowed_request_url(url, current):
            raise ValueError('Rejected request URL')
        try:
            if budget:
                if not robots:
                    budget.robots_allowed(current)
                await budget.wait_async(delay)
                delay = 0
                request = client.build_request('GET', current, timeout=httpx.Timeout(REQUEST_TIMEOUT, connect=CONNECT_TIMEOUT))
                response = await client.send(request, stream=True, follow_redirects=False)
            else:
                response = await client.get(
                    current, timeout=httpx.Timeout(REQUEST_TIMEOUT, connect=CONNECT_TIMEOUT), follow_redirects=False
                )
        except httpx.TransportError:
            if not budget or retries >= budget.policy.max_retries:
                raise
            delay = 0.4 * (2 ** retries)
            retries += 1
            continue
        if budget and response.status_code in RETRY_STATUS_CODES and retries < budget.policy.max_retries:
            delay = retry_delay(response.headers.get('Retry-After')) or 0.4 * (2 ** retries)
            await response.aclose()
            retries += 1
            continue
        try:
            if not _allowed_request_url(url, str(response.url)):
                raise ValueError('Rejected response URL')
            target = _redirect_target(url, str(response.url), response, visited)
        except ValueError:
            await response.aclose()
            raise
        if target is None:
            return response
        await response.aclose()
        visited.add(target)
        current = target


def _extract_internal_links(html_content, current_url, base_url):
    soup = BeautifulSoup(html_content, 'html.parser')
    links = set()
    for anchor in soup.find_all('a', href=True):
        normalized = _normalize_url(current_url, anchor['href'])
        if not normalized:
            continue
        if _is_same_origin(base_url, normalized):
            links.add(normalized)
    return links


def _sitemap_candidates(base_url, session):
    sitemap_url = _normalize_url(base_url, '/sitemap.xml')
    if not sitemap_url:
        return set()

    try:
        response = _request_sync(sitemap_url, session)
        try:
            if response.status_code >= 400 or not _is_same_origin(base_url, response.url):
                return set()
            budget = ACTIVE_POLICY.get()
            if budget:
                _check_content_type(response, {'application/xml', 'text/xml', 'text/plain'}, budget)
            text = _read_sync(response, budget.policy.sitemap_bytes, budget) if budget else response.text
            root = ET.fromstring(text)
        finally:
            response.close()
        if root.tag.rsplit('}', 1)[-1] != 'urlset':
            return set()
        urls = set()
        for loc in root.findall('./{*}url/{*}loc'):
            if not loc.text:
                continue
            normalized = _normalize_url(base_url, loc.text.strip())
            if normalized and _is_same_origin(base_url, normalized):
                urls.add(normalized)
        return urls
    except (requests.RequestException, ET.ParseError, ValueError):
        return set()


def _fetch_page_result(url, politeness_interval, session=None):
    http = session or _build_session()
    try:
        response = _request_sync(url, http)
        try:
            response.raise_for_status()
            resolution_url = str(response.url)
            final_url = _normalize_url(url, resolution_url)
            if not final_url:
                return None
            budget = ACTIVE_POLICY.get()
            if budget:
                _check_content_type(response, {'text/html', 'application/xhtml+xml'}, budget)
            html = _read_sync(response, budget.policy.html_bytes, budget) if budget else response.text
        finally:
            response.close()
        if not ACTIVE_POLICY.get():
            time.sleep(politeness_interval)
    except requests.RequestException as e:
        print(RED_COLOR + f"Failed to fetch page: {url}" + END_COLOR)
        print(e)
        return None
    except ValueError as e:
        print(RED_COLOR + f"Failed to resolve final URL for page: {url}" + END_COLOR)
        print(e)
        return None
    finally:
        if session is None:
            http.close()
    return _FetchedPage(html, final_url, resolution_url)


def fetch_page(url, politeness_interval, session=None):
    result = _fetch_page_result(url, politeness_interval, session=session)
    return result.html if result else None


async def _fetch_page_result_async(url, politeness_interval, client):
    try:
        response = await _request_async(url, client)
        try:
            response.raise_for_status()
            resolution_url = str(response.url)
            final_url = _normalize_url(url, resolution_url)
            if not final_url:
                return None
            budget = ACTIVE_POLICY.get()
            if budget:
                _check_content_type(response, {'text/html', 'application/xhtml+xml'}, budget)
            html = await _read_async(response, budget.policy.html_bytes, budget) if budget else response.text
        finally:
            await response.aclose()
        if politeness_interval > 0 and not ACTIVE_POLICY.get():
            await asyncio.sleep(politeness_interval)
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        print(RED_COLOR + f"Failed to fetch page: {url}" + END_COLOR)
        print(e)
        return None
    except ValueError as e:
        print(RED_COLOR + f"Failed to resolve final URL for page: {url}" + END_COLOR)
        print(e)
        return None
    return _FetchedPage(html, final_url, resolution_url)


async def fetch_page_async(url, politeness_interval, client):
    result = await _fetch_page_result_async(url, politeness_interval, client)
    return result.html if result else None


def _tokenize_text(text):
    processed_text = re.sub(r'(?<=\d),(?=\d)', '', text)
    words = re.findall(r'\b[\w\d\u4e00-\u9fa5\u3040-\u30ff\u0400-\u04ff]+\b', processed_text.lower())
    return list(words)


def _validate_crawl_profile(profile):
    if profile not in CRAWL_PROFILES:
        raise ValueError(f"Unsupported crawl profile: {profile}. Choose from: {', '.join(sorted(CRAWL_PROFILES))}")


def _extract_quotes_text(soup):
    short_text = soup.find_all('span', class_='text')
    detailed_text = soup.find_all('div', class_='author-description')
    tags = soup.find_all('a')
    by_author = soup.find_all('small', class_='author')
    author_born_date = soup.find_all('span', class_='author-born-date')
    author_born_location = soup.find_all('span', class_='author-born-location')
    author = soup.find_all('h3', class_='author-title')
    detail_title = soup.find_all('strong')
    top = soup.find_all('h2')
    footer = soup.find_all('p', class_='text-muted')

    made_with = []
    copyright_node = soup.find('p', class_='copyright')
    if copyright_node is not None:
        made_with = copyright_node.get_text(' ', strip=True).split()

    tags_divs = soup.find_all('div', class_='tags')
    small_tag_names = []
    for tags_div in tags_divs:
        for text in tags_div.strings:
            if 'Tags:' in text:
                tags_header = text.strip()
                small_tag_names.append(tags_header)
                break

    span_tag = soup.find_all('span')
    by_whom = []
    for span in span_tag:
        for text in span.strings:
            if 'by' in text:
                tags_header = text.strip()
                by_whom.append(tags_header)
                break

    login_labels = soup.find_all('label')
    text_short = ' '.join(tag.get_text() for tag in short_text)
    text_detail = ' '.join(tag.get_text() for tag in detailed_text)
    text_tag = ' '.join(tag.get_text() for tag in tags)
    text_author = ' '.join(tag.get_text() for tag in by_author)
    text_born_date = ' '.join(tag.get_text() for tag in author_born_date)
    text_born_location = ' '.join(tag.get_text() for tag in author_born_location)
    text_author_title = ' '.join(tag.get_text() for tag in author)
    text_top_title = ' '.join(tag.get_text() for tag in top)
    text_footer = ' '.join(tag.get_text() for tag in footer)
    text_strong = ' '.join(tag.get_text() for tag in detail_title)
    made_with_text = ' '.join(tag for tag in made_with)
    text_small_tag_names = ' '.join(tag for tag in small_tag_names)
    by_whom_text = ' '.join(tag for tag in by_whom)
    text_login_labels = ' '.join(tag.get_text() for tag in login_labels)

    combined_text = (
        text_short + ' ' + text_detail + ' ' + text_tag + ' ' + text_author + ' ' + text_born_date + ' '
        + text_born_location + ' ' + text_author_title + ' ' + text_top_title + ' ' + text_footer + ' '
        + made_with_text + ' ' + text_strong + ' ' + text_small_tag_names + ' ' + by_whom_text + ' '
        + text_login_labels
    )
    return combined_text


def _extract_generic_text(soup):
    title = soup.title.get_text(' ', strip=True) if soup.title else ''
    content = soup.find('main') or soup.find('article') or soup.body or soup
    excluded_tags = ['script', 'style', 'noscript', 'template', 'svg', 'nav', 'header', 'footer', 'aside', 'form']
    excluded_nodes = content.find_all(excluded_tags)
    top_level_excluded_nodes = [node for node in excluded_nodes if node.find_parent(excluded_tags) is None]
    for node in top_level_excluded_nodes:
        node.decompose()
    body_text = content.get_text(' ', strip=True)
    return ' '.join(part for part in (title, body_text) if part)


def extract_text(html_content, profile=DEFAULT_CRAWL_PROFILE):
    _validate_crawl_profile(profile)

    soup = BeautifulSoup(html_content, 'html.parser')
    outward_links = soup.find_all('a', href=True)
    if profile == 'quotes':
        extracted_text = _extract_quotes_text(soup)
    else:
        extracted_text = _extract_generic_text(soup)
    return _tokenize_text(extracted_text), len(outward_links)


def _document_record(html, url):
    soup = BeautifulSoup(html, 'html.parser')
    title = soup.title.get_text(' ', strip=True) if soup.title else ''
    if soup.title:
        soup.title.decompose()
    text = _extract_generic_text(soup)
    if not text.strip():
        return None
    return dict(url=url, title=title, text=text, fetched_at=datetime.now().astimezone().isoformat())


def _initial_crawl_urls(base_url, profile, sitemap_urls=(), max_pending=None):
    _validate_crawl_profile(profile)

    base_seed = _normalize_url(base_url, base_url) or base_url.rstrip('/')
    initial_seeds = [base_seed]
    if profile == 'quotes':
        login_seed = _normalize_url(base_url, '/login')
        if login_seed:
            initial_seeds.insert(0, login_seed)

    if max_pending is not None and len(initial_seeds) > max_pending:
        initial_seeds = [base_seed]
    initial_seed_set = set(initial_seeds)
    sitemap_seeds = sorted(set(sitemap_urls) - initial_seed_set)
    if max_pending is not None:
        sitemap_seeds = sitemap_seeds[:max(0, max_pending - len(initial_seeds))]
    return initial_seeds + sitemap_seeds, len(sitemap_seeds)


@_with_crawl_policy
def crawl_website(
    base_url,
    politeness_interval,
    max_pages=150,
    include_sitemap=True,
    profile=DEFAULT_CRAWL_PROFILE,
    document_sink=None,
    policy=None,
):
    global LAST_CRAWL_STATS
    _validate_crawl_profile(profile)

    pages = []
    page_urls = []
    page_links = []
    seen_urls = set()
    failed_urls = set()
    pending_urls = []
    total_discovered_links = 0
    started_at = time.perf_counter()
    started_stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    session = _build_session()

    def append_page(target_url):
        nonlocal total_discovered_links
        if target_url in seen_urls or target_url in failed_urls:
            return None

        fetched_page = _fetch_page_result(target_url, politeness_interval, session=session)
        if not fetched_page:
            failed_urls.add(target_url)
            return None

        canonical_url = fetched_page.url
        if canonical_url in seen_urls:
            seen_urls.add(target_url)
            return None

        html_content = fetched_page.html
        if document_sink:
            record = _document_record(html_content, canonical_url)
            if record:
                document_sink(record)
        words, links = extract_text(html_content, profile=profile)
        if profile == 'quotes' and (canonical_url.endswith('/login') or '/login/' in canonical_url):
            words.append('login')

        pages.append(words)
        page_urls.append(canonical_url)
        page_links.append(links)
        seen_urls.update((target_url, canonical_url))

        internal_links = _extract_internal_links(html_content, fetched_page.resolution_url, base_url)
        total_discovered_links += len(internal_links)
        for item in sorted(internal_links):
            if (item not in seen_urls and item not in failed_urls and item not in pending_urls
                    and len(pending_urls) < ACTIVE_POLICY.get().policy.max_pending):
                pending_urls.append(item)
        return html_content

    try:
        sitemap_urls = set()
        if include_sitemap:
            sitemap_urls = _sitemap_candidates(base_url, session)
        pending_urls, sitemap_seed_count = _initial_crawl_urls(
            base_url, profile, sitemap_urls, max_pending=ACTIVE_POLICY.get().policy.max_pending
        )

        with tqdm(desc='Crawling Pages', dynamic_ncols=True) as pbar:
            while pending_urls and len(pages) < max_pages and not ACTIVE_POLICY.get().exhausted():
                page_url = pending_urls.pop(0)
                html_content = append_page(page_url)
                if not html_content:
                    continue
                pbar.update(1)
                pbar.set_postfix_str(f"Pages Crawled: {len(pages)}")

    finally:
        session.close()

    finished_stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    duration_seconds = round(time.perf_counter() - started_at, 3)
    total_tokens = sum(len(page) for page in pages)
    unique_tokens = len({token for page in pages for token in page}) if pages else 0
    avg_tokens = round(total_tokens / len(pages), 3) if pages else 0.0

    LAST_CRAWL_STATS = CrawlStats(
        started_at=started_stamp,
        finished_at=finished_stamp,
        base_url=base_url,
        pages_crawled=len(pages),
        pages_failed=len(failed_urls),
        total_tokens=total_tokens,
        unique_tokens=unique_tokens,
        avg_tokens_per_page=avg_tokens,
        discovered_links=total_discovered_links,
        sitemap_seeds=sitemap_seed_count,
        duration_seconds=duration_seconds,
        request_attempts=ACTIVE_POLICY.get().attempts,
        policy_denials=ACTIVE_POLICY.get().denials,
    )

    return pages, page_urls, page_links


def _sitemap_with_session(base_url):
    session = _build_session()
    try:
        return _sitemap_candidates(base_url, session)
    finally:
        session.close()


@_with_crawl_policy
async def crawl_website_async(
    base_url,
    politeness_interval,
    max_pages=150,
    include_sitemap=True,
    concurrency=DEFAULT_ASYNC_CONCURRENCY,
    profile=DEFAULT_CRAWL_PROFILE,
    document_sink=None,
    policy=None,
):
    global LAST_CRAWL_STATS

    if httpx is None:
        raise RuntimeError('Async crawl mode requires httpx. Install it with: pip install httpx')
    if concurrency < 1:
        raise ValueError('concurrency must be >= 1')
    _validate_crawl_profile(profile)

    pages = []
    page_urls = []
    page_links = []
    seen_urls = set()
    failed_urls = set()
    pending_urls = []
    in_flight = set()
    total_discovered_links = 0
    started_at = time.perf_counter()
    started_stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    sitemap_urls = set()
    if include_sitemap:
        sitemap_urls = await asyncio.to_thread(_sitemap_with_session, base_url)
    pending_urls, sitemap_seed_count = _initial_crawl_urls(
        base_url, profile, sitemap_urls, max_pending=ACTIVE_POLICY.get().policy.max_pending
    )

    async with httpx.AsyncClient(headers=REQUEST_HEADERS, follow_redirects=False, trust_env=False) as client:
        with tqdm(desc='Crawling Pages (async)', dynamic_ncols=True) as pbar:
            while pending_urls and len(pages) < max_pages and not ACTIVE_POLICY.get().exhausted():
                batch = []
                while pending_urls and len(batch) < concurrency and len(pages) + len(batch) < max_pages:
                    candidate = pending_urls.pop(0)
                    if candidate in seen_urls or candidate in in_flight or candidate in failed_urls:
                        continue
                    batch.append(candidate)
                    in_flight.add(candidate)

                if not batch:
                    continue

                batch_results = await asyncio.gather(
                    *(_fetch_page_result_async(target, politeness_interval, client) for target in batch)
                )

                for target_url, fetched_page in zip(batch, batch_results):
                    in_flight.discard(target_url)
                    if not fetched_page:
                        failed_urls.add(target_url)
                        continue

                    canonical_url = fetched_page.url
                    if canonical_url in seen_urls:
                        seen_urls.add(target_url)
                        continue

                    html_content = fetched_page.html
                    if document_sink:
                        record = _document_record(html_content, canonical_url)
                        if record:
                            document_sink(record)
                    words, links = extract_text(html_content, profile=profile)
                    if profile == 'quotes' and (canonical_url.endswith('/login') or '/login/' in canonical_url):
                        words.append('login')

                    pages.append(words)
                    page_urls.append(canonical_url)
                    page_links.append(links)
                    seen_urls.update((target_url, canonical_url))

                    internal_links = _extract_internal_links(html_content, fetched_page.resolution_url, base_url)
                    total_discovered_links += len(internal_links)
                    for item in sorted(internal_links):
                        if (item not in seen_urls and item not in in_flight and item not in failed_urls
                                and item not in pending_urls
                                and len(pending_urls) < ACTIVE_POLICY.get().policy.max_pending):
                            pending_urls.append(item)

                    pbar.update(1)
                    pbar.set_postfix_str(f"Pages Crawled: {len(pages)}")

    finished_stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    duration_seconds = round(time.perf_counter() - started_at, 3)
    total_tokens = sum(len(page) for page in pages)
    unique_tokens = len({token for page in pages for token in page}) if pages else 0
    avg_tokens = round(total_tokens / len(pages), 3) if pages else 0.0

    LAST_CRAWL_STATS = CrawlStats(
        started_at=started_stamp,
        finished_at=finished_stamp,
        base_url=base_url,
        pages_crawled=len(pages),
        pages_failed=len(failed_urls),
        total_tokens=total_tokens,
        unique_tokens=unique_tokens,
        avg_tokens_per_page=avg_tokens,
        discovered_links=total_discovered_links,
        sitemap_seeds=sitemap_seed_count,
        duration_seconds=duration_seconds,
        request_attempts=ACTIVE_POLICY.get().attempts,
        policy_denials=ACTIVE_POLICY.get().denials,
    )

    return pages, page_urls, page_links


def crawl_website_by_mode(
    base_url,
    politeness_interval,
    max_pages=150,
    include_sitemap=True,
    crawl_mode=DEFAULT_CRAWL_MODE,
    concurrency=DEFAULT_ASYNC_CONCURRENCY,
    profile=DEFAULT_CRAWL_PROFILE,
    policy=None,
    document_sink=None,
):
    if crawl_mode == 'async':
        return asyncio.run(
            crawl_website_async(
                base_url,
                politeness_interval,
                max_pages=max_pages,
                include_sitemap=include_sitemap,
                concurrency=concurrency,
                profile=profile,
                policy=policy,
                document_sink=document_sink,
            )
        )
    return crawl_website(
        base_url,
        politeness_interval,
        max_pages=max_pages,
        include_sitemap=include_sitemap,
        profile=profile,
        policy=policy,
        document_sink=document_sink,
    )


def build_index(pages, invert_index_file, page_urls, outward_links):
    if not pages:
        raise ValueError('No pages were crawled; existing index was not replaced.')
    if len(pages) != len(page_urls) or len(pages) != len(outward_links):
        raise ValueError('Page content, URLs, and link counts must have equal lengths.')
    file_index = {}
    total_lines = sum(len(page_content) for page_content in pages)
    with tqdm(total=total_lines, desc='Building Inverted Index', dynamic_ncols=True) as pbar:
        for i, page_content in enumerate(pages):
            for j, word in enumerate(page_content):
                if word not in file_index:
                    file_index[word] = []
                word_doc = next((doc for doc in file_index[word] if doc['Page'] == i), None)
                if word_doc:
                    word_doc['Frequency'] += 1
                    word_doc['Positions'].append(j)
                else:
                    file_index[word].append(
                        {
                            'Page': i,
                            'Frequency': 1,
                            'URL': page_urls[i],
                            'Positions': [j],
                            'Links': outward_links[i],
                        }
                    )
                pbar.update(1)
                pbar.set_postfix_str(f"Processed {pbar.n}/{total_lines} Tokens")
    validate_index(file_index)
    atomic_write_json(invert_index_file, file_index)
    print(GREEN_COLOR + 'Inverted index of ' + str(len(file_index)) + ' words built successfully.' + END_COLOR)

    return file_index


def load_index_json(invert_index_file):
    global index
    loaded = read_index(invert_index_file)
    index.clear()
    index.update(loaded)
    return index


def print_index(word, index_data):
    word = word.lower()
    print(f"Searching for '{word}' in the index...")

    if word in index_data:
        entries = index_data[word]
        entries = [(item['URL'], item['Frequency']) for item in entries]
        if entries:
            print(f"Pages containing the word '{word}':")
            print(GREEN_COLOR + '************************************************************************' + END_COLOR)
            print(entries)
            print(GREEN_COLOR + '************************************************************************' + END_COLOR)
        else:
            print(RED_COLOR + f"No pages found for '{word}' in the index." + END_COLOR)
    else:
        print(RED_COLOR + f"'{word}' not found in index." + END_COLOR)


def page_rank(page_set, case):
    # Each score is the sum of the other pages' link weights. Aggregate once
    # so common queries do not require a quadratic pass over the result set.
    if case in (0, 1, 2) and page_set:
        link_index = 4 if case == 1 else 3
        weights = {}
        for item in page_set:
            weights[item[0]] = weights.get(item[0], 0.0) + 1 / (len(page_set) * max(item[link_index], 1))
        total = sum(weights.values())
        scores = {page: max(0.0, total - weight) for page, weight in weights.items()}
        if case == 0:
            return sorted(((r[0], r[1], r[2], scores[r[0]]) for r in page_set),
                          key=lambda x: (-x[2], -round(x[3], 12), x[0]))
        if case == 1:
            return sorted(((r[0], r[1], r[2], r[3], scores[r[0]]) for r in page_set),
                          key=lambda x: (-x[2], -round(x[4], 12), x[0]))
        return {(r[0], r[1], r[2], scores[r[0]], r[4]) for r in page_set}
    return [] if case in (0, 1) else set()


def each_word_rank(item, query_words):
    page_id, url, frequency, score, word = item
    word_order = query_words.index(word)
    return word_order, -frequency, -score, page_id


def search_query(query, index_data):
    query_words = query.lower().split()
    if not query_words:
        return {'type': 'empty', 'query': query, 'ranked_pages': []}

    if len(query_words) == 1:
        single_query_result = set()
        if query_words[0] in index_data:
            for doc in index_data[query_words[0]]:
                single_query_result.add((doc['Page'], doc['URL'], doc['Frequency'], doc['Links']))

        ranked_pages = page_rank(single_query_result, 0) if single_query_result else []
        return {
            'type': 'single',
            'query': query,
            'query_words': query_words,
            'ranked_pages': ranked_pages,
        }

    phrase_result = set()
    any_order_result = set()
    each_query_result = set()

    for word in query_words:
        if word in index_data:
            for doc in index_data[word]:
                each_query_result.add((doc['Page'], doc['URL'], doc['Frequency'], doc['Links'], word))

    first_word = query_words[0]
    if first_word in index_data:
        for doc in index_data[first_word]:
            phrase_result.add((doc['Page'], doc['URL'], doc['Frequency'], tuple(doc['Positions']), doc['Links']))

        required = Counter(query_words)
        frequencies = {
            word: {doc['Page']: doc['Frequency'] for doc in index_data.get(word, [])}
            for word in required
        }
        for page, url, _frequency, _positions, links in phrase_result:
            if all(frequencies[word].get(page, 0) >= count for word, count in required.items()):
                occurrence = sum(frequencies[word][page] for word in required)
                any_order_result.add((page, url, occurrence, links))

        for offset, word in enumerate(query_words[1:], 1):
            positions_by_page = {doc['Page']: set(doc['Positions']) for doc in index_data.get(word, [])}
            filtered_docs = set()
            for page, url, _frequency, starts, links in phrase_result:
                positions = positions_by_page.get(page, set())
                matching = tuple(start for start in starts if start + offset in positions)
                if matching:
                    filtered_docs.add((page, url, len(matching), matching, links))
            phrase_result = filtered_docs

    duplicate_any_order = set()
    duplicate_each_query = set()

    for doc in phrase_result:
        for doc2 in any_order_result:
            if doc[0] == doc2[0] and doc[0] not in duplicate_any_order:
                duplicate_any_order.add(doc2[0])

    for doc in phrase_result:
        for doc3 in each_query_result:
            if doc[0] == doc3[0] and doc[0] not in duplicate_each_query:
                duplicate_each_query.add(doc3[0])

    for doc in any_order_result:
        for doc2 in each_query_result:
            if doc[0] == doc2[0] and doc[0] not in duplicate_each_query:
                duplicate_each_query.add(doc[0])

    any_order_result = [doc for doc in any_order_result if doc[0] not in duplicate_any_order]
    each_query_result = [doc for doc in each_query_result if doc[0] not in duplicate_each_query]

    phrase_result = page_rank(phrase_result, 1)
    any_order_result = page_rank(any_order_result, 0)
    each_query_result = page_rank(each_query_result, 2)
    each_query_result = sorted(each_query_result, key=lambda x: each_word_rank(x, query_words))

    return {
        'type': 'phrase',
        'query': query,
        'query_words': query_words,
        'phrase_result': phrase_result,
        'any_order_result': any_order_result,
        'each_query_result': each_query_result,
    }


def find_pages(query, index_data):
    print(f"Searching for '{query}' in the index...")
    result = search_query(query, index_data)
    query_words = result.get('query_words', [])

    if result['type'] == 'single':
        print(GREEN_COLOR + '*****************************************************************************************' + END_COLOR)
        if result['ranked_pages']:
            print(RED_COLOR + f"Pages containing the word '{query_words[0]}':" + END_COLOR)
            for page_id, url, frequency, links in result['ranked_pages']:
                print(f"Page {page_id}: {url}, Occurrence: {frequency}, Score: {links}")
        else:
            print(f"No pages found containing the word '{query_words[0]}'.")
        print(GREEN_COLOR + '*****************************************************************************************' + END_COLOR)
    else:
        phrase_result = result['phrase_result']
        any_order_result = result['any_order_result']
        each_query_result = result['each_query_result']

        print(GREEN_COLOR + '******************************************************************************************' + END_COLOR)
        if phrase_result:
            print(RED_COLOR + f"Pages containing phrase (conjunctive process) '{query}':" + END_COLOR)
            for page_id, url, frequency, position, links in phrase_result:
                print(f"Page {page_id}: {url}; Occurrence: {frequency}; Score: {links}")
        else:
            print(f"No pages found containing phrase (conjunctive process) '{query}'.")
        print(GREEN_COLOR + '******************************************************************************************' + END_COLOR)

        print(BLUE_COLOR + '******************************************************************************************' + END_COLOR)
        if any_order_result:
            print(RED_COLOR + f"Pages containing phrase (term at a time) in '{query}':" + END_COLOR)
            for page_id, url, frequency, links in any_order_result:
                print(f"Page {page_id}: {url}; Occurrence: {frequency}; Score: {links}")
        else:
            print(f"No pages found containing phrase (term at a time) in '{query}'.")
        print(BLUE_COLOR + '******************************************************************************************' + END_COLOR)

        print(GREY_COLOR + '******************************************************************************************' + END_COLOR)
        if each_query_result:
            print(RED_COLOR + f"Pages containing each word in '{query}':" + END_COLOR)
            for page_id, url, frequency, links, word in each_query_result:
                print(f"Term: {word}; Page {page_id}: {url}; Occurrence: {frequency}; Score: {links}")
        else:
            print(f"No pages found containing each word in '{query}'.")
        print(GREY_COLOR + '******************************************************************************************' + END_COLOR)


def ensure_index_loaded(index_path):
    load_index_json(index_path)


def get_last_crawl_stats():
    if LAST_CRAWL_STATS is None:
        return None
    return {
        'started_at': LAST_CRAWL_STATS.started_at,
        'finished_at': LAST_CRAWL_STATS.finished_at,
        'base_url': LAST_CRAWL_STATS.base_url,
        'pages_crawled': LAST_CRAWL_STATS.pages_crawled,
        'pages_failed': LAST_CRAWL_STATS.pages_failed,
        'total_tokens': LAST_CRAWL_STATS.total_tokens,
        'unique_tokens': LAST_CRAWL_STATS.unique_tokens,
        'avg_tokens_per_page': LAST_CRAWL_STATS.avg_tokens_per_page,
        'discovered_links': LAST_CRAWL_STATS.discovered_links,
        'sitemap_seeds': LAST_CRAWL_STATS.sitemap_seeds,
        'duration_seconds': LAST_CRAWL_STATS.duration_seconds,
        'request_attempts': LAST_CRAWL_STATS.request_attempts,
        'policy_denials': LAST_CRAWL_STATS.policy_denials,
    }


def generate_crawl_report(report_path, pages, page_urls, page_links, index_data, crawl_stats):
    top_terms = []
    for term, postings in index_data.items():
        total_frequency = sum(item.get('Frequency', 0) for item in postings)
        top_terms.append({'term': term, 'total_frequency': total_frequency})
    top_terms = sorted(top_terms, key=lambda x: (-x['total_frequency'], x['term']))[:30]

    page_summaries = []
    for idx, url in enumerate(page_urls):
        page_summaries.append(
            {
                'page': idx,
                'url': url,
                'token_count': len(pages[idx]),
                'outgoing_links': page_links[idx],
            }
        )

    page_summaries = sorted(page_summaries, key=lambda x: (-x['token_count'], -x['outgoing_links']))[:20]

    report = {
        'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'crawl_stats': crawl_stats,
        'index_stats': {
            'unique_terms': len(index_data),
            'total_pages': len(page_urls),
            'total_tokens': sum(len(doc) for doc in pages),
        },
        'top_terms': top_terms,
        'top_pages': page_summaries,
    }

    atomic_write_json(report_path, report)
    return report
