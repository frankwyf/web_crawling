"""Benchmark exact hybrid retrieval on a deterministic local corpus."""
import argparse
import math
import statistics
import sys
import time

from web_crawling.corpus import build_snapshot, build_vectors, retrieve
from web_crawling.local_encoder import LocalEncoder
from web_crawling.storage import atomic_write_json

TOPICS = (
    'password reset recovery email', 'database backup restore', 'API token rotation',
    'cache expiry time to live', 'search document filters', 'account access permissions',
    'network request timeout', 'software release verification', 'user session expiration',
    'server error retry', 'index rebuild procedure', 'audit log retention',
)


def benchmark(model_dir, count=1000):
    if not 1 <= count <= 1000:
        raise ValueError('Document count must be between 1 and 1000')
    docs = [dict(url=f'https://fixture.example.test/document/{i}', title=f'{TOPICS[i % len(TOPICS)]} guide {i}',
                 text=f'{TOPICS[i % len(TOPICS)]}. Local synthetic procedure number {i}.',
                 fetched_at='2026-12-01T00:00:00Z') for i in range(count)]
    snapshot = build_snapshot('scale-synthetic-v1', docs)
    start = time.perf_counter()
    encoder = LocalEncoder(model_dir)
    load = time.perf_counter() - start
    start = time.perf_counter()
    vectors = build_vectors(snapshot, encoder, encoder.model_id, encoder.revision)
    build = time.perf_counter() - start
    options = dict(encoder=encoder, vector_index=vectors, model_id=encoder.model_id, revision=encoder.revision)
    groups = []
    for _ in range(3):
        timings = []
        for query in TOPICS:
            start = time.perf_counter()
            result = retrieve(snapshot, query, 'hybrid', **options)
            timings.append((time.perf_counter() - start) * 1000)
            if result['status'] != 'ok' or not result['results']:
                raise ValueError('Hybrid retrieval failed')
        timings.sort()
        groups.append(dict(count=len(timings), median_ms=statistics.median(timings),
                           p95_ms=timings[math.ceil(.95 * len(timings)) - 1]))
    try:
        import resource
    except ImportError:
        rss = None
    else:
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss = rss if sys.platform == 'darwin' else rss * 1024
    return dict(documents=count, model_id=encoder.model_id, revision=encoder.revision,
                model_load_seconds=load, vector_build_seconds=build, peak_rss_bytes=rss, groups=groups)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-dir', required=True)
    parser.add_argument('--count', type=int, default=1000)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    atomic_write_json(args.output, benchmark(args.model_dir, args.count))


if __name__ == '__main__':
    main()
