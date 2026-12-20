"""Evaluate local embeddings against manually labeled Kubernetes documentation sections.

Input is a directory of the five pinned CC BY 4.0 source files described in the guide.
The downloaded source is kept outside Git. Queries and relevance labels are original.
"""
import argparse
import hashlib
import re
from pathlib import Path

from scripts.evaluate_retrieval import run_evaluation
from web_crawling.core import _normalize_url
from web_crawling.corpus import build_snapshot, save_snapshot
from web_crawling.storage import atomic_write_json

REVISION = '62f19daf4d8c5966182d190f17f7f97ee6597a43'
BASE = 'https://kubernetes.io/docs/concepts/configuration/'
# Section names correspond to headings in the pinned source files.
CASES = [
    ('configmap', 'ConfigMap object', 'Which fields store text and binary configuration?', '配置对象的文本和二进制字段是什么'),
    ('configmap', 'ConfigMaps and Pods', 'How can a Pod consume a ConfigMap?', 'Pod 如何使用 ConfigMap'),
    ('configmap', 'Immutable ConfigMaps', 'How do I prevent changes to a ConfigMap?', '怎样让配置映射不可变'),
    ('secret', 'Uses for Secrets', 'How can credentials be supplied to containers?', '如何向容器提供凭据'),
    ('secret', 'Immutable Secrets', 'How can I prevent changes to a Secret?', '如何禁止修改 Secret'),
    ('secret', 'Information security for Secrets', 'How should access to Secrets be secured?', '如何限制敏感信息访问'),
    ('manage-resources-containers', 'Requests and limits', 'What is the difference between resource requests and limits?', '资源请求和限制有什么区别'),
    ('manage-resources-containers', 'Resource units in Kubernetes', 'What units can CPU and memory use?', 'CPU 和内存使用什么单位'),
    ('manage-resources-containers', 'Local ephemeral storage', 'How is local ephemeral storage managed?', '如何管理本地临时存储'),
    ('organize-cluster-access-kubeconfig', 'Context', 'What does a kubeconfig context contain?', 'kubeconfig 上下文包含什么'),
    ('organize-cluster-access-kubeconfig', 'The KUBECONFIG environment variable', 'How does KUBECONFIG specify multiple files?', '如何用环境变量指定多个 kubeconfig 文件'),
    ('organize-cluster-access-kubeconfig', 'Merging kubeconfig files', 'How are several kubeconfig files merged?', '如何合并多个 kubeconfig 文件'),
    ('windows-resource-management', 'CPU management', 'How does Windows scheduling priority affect kubelet?', 'Windows 如何设置 kubelet 的 CPU 优先级'),
    ('windows-resource-management', 'Resource reservation', 'How should Windows node resources be reserved?', 'Windows 节点如何预留资源'),
]


def sections(directory):
    docs, keys = [], {}
    for name in sorted({case[0] for case in CASES}):
        text = (directory / f'{name}.md').read_text(encoding='utf-8')
        parts = re.split(r'^## (.+)$', text, flags=re.MULTILINE)
        for source, heading, _, _ in CASES:
            if source != name:
                continue
            matches = [i for i in range(1, len(parts), 2) if parts[i].split(' {#')[0] == heading]
            if len(matches) != 1:
                raise ValueError(f'Expected one section: {name}: {heading}')
            body = re.sub(r'\{\{.*?\}\}', ' ', parts[matches[0] + 1], flags=re.DOTALL)
            body = re.sub(r'`{3}.*?`{3}', ' ', body, flags=re.DOTALL)
            body = ' '.join(body.split())
            anchor = re.sub(r'[^a-z0-9]+', '-', heading.lower()).strip('-')
            url = f'{BASE}{name}/?section={anchor}'
            doc_id = hashlib.sha256(_normalize_url(url, url).encode()).hexdigest()
            keys[(name, heading)] = doc_id
            docs.append(dict(url=url, title=heading, text=body, fetched_at='2026-12-20T00:00:00Z'))
    snapshot = build_snapshot('kubernetes-config-' + REVISION, docs)
    queries, qrels = [], {}
    for i, (name, heading, en, zh) in enumerate(CASES):
        for language, query in (('en', en), ('zh', zh)):
            key = f'{i}-{language}'
            queries.append(dict(id=key, text=query, group=language, split='holdout'))
            qrels[key] = {keys[(name, heading)]: 1}
    for i, query in enumerate(('How do I bake sourdough bread?', 'What is the orbital period of Neptune?')):
        key = f'none-{i}'
        queries.append(dict(id=key, text=query, group='no_answer', split='holdout'))
        qrels[key] = {}
    return snapshot, dict(generation_id=snapshot['generation_id'], queries=queries, qrels=qrels)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--model-dir', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    snapshot, labels = sections(args.source)
    corpus = args.output / 'corpus.json'
    label_file = args.output / 'labels.json'
    save_snapshot(corpus, snapshot)
    atomic_write_json(label_file, labels)
    report, vectors = run_evaluation(corpus, label_file, args.model_dir)
    report['source_revision'] = REVISION
    report['source_license'] = 'CC BY 4.0'
    atomic_write_json(args.output / 'report.json', report)
    atomic_write_json(args.output / 'vectors.json', vectors)


if __name__ == '__main__':
    main()
