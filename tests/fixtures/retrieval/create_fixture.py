"""Author-maintained synthetic retrieval fixture. Run from the repository root."""
import json
from pathlib import Path

from web_crawling.corpus import build_snapshot

# Title, body, exact query, phrase query, paraphrase, Chinese query.
ROWS = [
    ('Password reset', 'Reset a forgotten password using the recovery email link.',
     'password', 'recovery email', 'forgotten login secret', '重置密码'),
    ('API tokens', 'Rotate API tokens by creating a replacement and revoking the old token.',
     'tokens', 'replacement token', 'replace access credentials', '访问令牌'),
    ('Backup restore', 'Restore a database backup from the nightly archive.',
     'backup', 'nightly archive', 'recover lost database', '恢复备份'),
    ('Cache expiry', 'Cache entries expire after the configured time to live.',
     'expiry', 'time to live', 'stale cached records', '缓存过期'),
    ('Search filters', 'Filter search results by document category.',
     'filters', 'document category', 'narrow matching results', '搜索过滤'),
    ('Audit logs', 'Audit logs record administrative changes and timestamps.',
     'audit', 'administrative changes', 'review operator activity', '审计日志'),
    ('Queue retry', 'Retry failed queue jobs with exponential backoff.',
     'retry', 'exponential backoff', 'repeat unsuccessful jobs', '队列重试'),
    ('TLS certificates', 'Renew TLS certificates before their expiration date.',
     'certificates', 'expiration date', 'renew encrypted connection identity', '证书续期'),
    ('File export', 'Export search results as CSV or JSON files.',
     'export', 'CSV or JSON', 'download search matches', '导出文件'),
    ('Crawl policy', 'Robots rules control which pages the crawler may fetch.',
     'robots', 'which pages', 'respect website access preferences', '抓取规则'),
    ('User roles', 'Assign read only roles to users who cannot edit documents.',
     'roles', 'read only', 'prevent document editing', '用户角色'),
    ('Job schedule', 'Schedule nightly jobs using the scheduler configuration.',
     'scheduler', 'nightly jobs', 'run tasks every evening', '任务计划'),
]


def main():
    folder = Path(__file__).parent
    documents = [dict(url=f'https://docs.example.test/topic/{i}', title=row[0], text=row[1],
                      fetched_at='2026-12-01T00:00:00+00:00') for i, row in enumerate(ROWS)]
    snapshot = build_snapshot('synthetic-docs-v1', documents)
    queries, qrels = [], {}
    for i, row in enumerate(ROWS):
        doc_id = next(doc['id'] for doc in snapshot['documents'] if doc['url'] == documents[i]['url'])
        for j, group in enumerate(('exact', 'phrase', 'paraphrase', 'zh')):
            query_id = f'{i:02}-{group}'
            queries.append(dict(id=query_id, text=row[j + 2], group=group,
                                split='holdout' if group == 'exact' else 'development'))
            qrels[query_id] = {doc_id: 1}
    for i, text in enumerate(('volcano eruption', 'quantum banana', '火星天气', 'unlistedwidget')):
        query_id = f'none-{i}'
        queries.append(dict(id=query_id, text=text, group='no_answer', split='holdout'))
        qrels[query_id] = {}
    for name, data in [('input.json', dict(dataset_id='synthetic-docs-v1', documents=documents)),
                       ('labels.json', dict(version=1, generation_id=snapshot['generation_id'],
                                            queries=queries, qrels=qrels))]:
        (folder / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
