"""Compare retrieval modes on a labeled local snapshot with a verified ONNX model."""
import argparse
import json
import math
import statistics
import sys
import time
from pathlib import Path

from web_crawling.corpus import build_vectors, evaluate, load_snapshot, retrieve
from web_crawling.local_encoder import LocalEncoder
from web_crawling.storage import atomic_write_json


def run_evaluation(corpus_path, labels_path, model_dir, min_similarity=None):
    snapshot = load_snapshot(corpus_path)
    labels = json.loads(Path(labels_path).read_text(encoding='utf-8'))
    if labels['generation_id'] != snapshot['generation_id']:
        raise ValueError('Labels belong to a different corpus generation')
    started = time.perf_counter()
    encoder = LocalEncoder(model_dir)
    load_seconds = time.perf_counter() - started
    started = time.perf_counter()
    vectors = build_vectors(snapshot, encoder, encoder.model_id, encoder.revision)
    build_seconds = time.perf_counter() - started
    options = dict(encoder=encoder, vector_index=vectors, model_id=encoder.model_id, revision=encoder.revision,
                   min_similarity=min_similarity)
    results = {}
    for mode in ('keyword', 'semantic', 'hybrid'):
        timings = []

        def search(query):
            start = time.perf_counter()
            result = retrieve(snapshot, query, mode, **(options if mode != 'keyword' else {}))
            timings.append((time.perf_counter() - start) * 1000)
            if result['status'] != 'ok':
                raise ValueError('Evaluation cannot use a fallback ranking')
            return result['results']

        metrics = evaluate(snapshot, labels['queries'], labels['qrels'], search)
        ordered = sorted(timings)
        results[mode] = dict(metrics=metrics, latency_ms=dict(
            count=len(ordered), median=statistics.median(ordered) if ordered else None,
            p95=ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None))
    try:
        import resource
    except ImportError:
        peak = None
    else:
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform != 'darwin':
            peak *= 1024
    report = dict(model_id=encoder.model_id, revision=encoder.revision, dimension=vectors['dimension'],
                  generation_id=snapshot['generation_id'], documents=len(snapshot['documents']),
                  min_similarity=min_similarity,
                  model_load_seconds=load_seconds, vector_build_seconds=build_seconds,
                  peak_rss_bytes=peak, modes=results)
    return report, vectors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--corpus', required=True)
    parser.add_argument('--labels', required=True)
    parser.add_argument('--model-dir', required=True)
    parser.add_argument('--report', required=True)
    parser.add_argument('--vectors', required=True)
    parser.add_argument('--min-similarity', type=float)
    args = parser.parse_args()
    report, vectors = run_evaluation(args.corpus, args.labels, args.model_dir, args.min_similarity)
    atomic_write_json(args.vectors, vectors)
    atomic_write_json(args.report, report)
    print(f'Report written: {args.report}')


if __name__ == '__main__':
    main()
