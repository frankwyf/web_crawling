"""Versioned local document snapshots and experimental, offline retrieval."""
import hashlib
import json
import math
from collections import Counter
from datetime import datetime
from urllib.parse import urlsplit

from .core import _normalize_url, _tokenize_text
from .storage import atomic_write_json

SCHEMA = 1
MAX_VECTOR_DOCUMENTS = 1000


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _generation(documents):
    return digest(json.dumps(documents, ensure_ascii=False, sort_keys=True, separators=(',', ':')))


def build_snapshot(dataset_id, records):
    """Build a full replacement from authorized records with url, title, text, fetched_at."""
    if not isinstance(dataset_id, str) or not dataset_id.strip():
        raise ValueError('A dataset ID is required')
    documents = {}
    for record in records:
        url = record['url']
        parsed = urlsplit(url)
        if (parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.fragment):
            raise ValueError('Document URL must be an HTTP(S) URL without credentials or fragment')
        parsed.port
        url = _normalize_url(url, url)
        if not url:
            raise ValueError('Invalid document URL')
        title, text, fetched_at = (record[key] for key in ('title', 'text', 'fetched_at'))
        if not all(isinstance(value, str) for value in (title, text, fetched_at)) or not text.strip():
            raise ValueError('Document fields must be strings with nonempty text')
        stamp = datetime.fromisoformat(fetched_at.replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            raise ValueError('Fetch time must include a timezone')
        doc_id = digest(url)
        doc = dict(id=doc_id, url=url, title=title, text=text, fetched_at=fetched_at,
                   content_hash=digest(json.dumps([title, text], ensure_ascii=False)))
        if doc_id in documents and documents[doc_id] != doc:
            raise ValueError('Conflicting records for the same URL')
        documents[doc_id] = doc
    ordered = [documents[key] for key in sorted(documents)]
    return dict(schema=SCHEMA, dataset_id=dataset_id, generation_id=_generation(ordered), documents=ordered)


def validate_snapshot(snapshot):
    if snapshot.get('schema') != SCHEMA:
        raise ValueError('Unsupported corpus schema')
    rebuilt = build_snapshot(snapshot['dataset_id'], snapshot['documents'])
    if rebuilt != snapshot:
        raise ValueError('Corpus content or generation does not match')
    return snapshot


def save_snapshot(path, snapshot):
    validate_snapshot(snapshot)
    atomic_write_json(path, snapshot)


def load_snapshot(path):
    with open(path, encoding='utf-8') as handle:
        return validate_snapshot(json.load(handle))


def keyword_rank(snapshot, query, limit=10):
    terms = Counter(_tokenize_text(query))
    scored = []
    for doc in snapshot['documents']:
        words = Counter(_tokenize_text(doc['title'] + ' ' + doc['text']))
        score = sum(min(words[term], count) for term, count in terms.items())
        if score:
            scored.append((doc['id'], score))
    return sorted(scored, key=lambda item: (-item[1], item[0]))[:limit]


def _vector(values):
    vector = [float(value) for value in values]
    if not vector or not all(math.isfinite(value) for value in vector) or not any(vector):
        raise ValueError('Encoder returned an invalid vector')
    return vector


def build_vectors(snapshot, encoder, model_id, revision):
    validate_snapshot(snapshot)
    if len(snapshot['documents']) > MAX_VECTOR_DOCUMENTS:
        raise ValueError('Vector experiment supports at most 1000 documents')
    if not model_id or not revision:
        raise ValueError('A pinned model ID and revision are required')
    vectors = {}
    dimension = None
    for doc in snapshot['documents']:
        vector = _vector(encoder(doc['title'] + ' ' + doc['text']))
        dimension = dimension or len(vector)
        if len(vector) != dimension:
            raise ValueError('Encoder dimensions differ')
        vectors[doc['id']] = vector
    result = dict(schema=1, dataset_id=snapshot['dataset_id'], generation_id=snapshot['generation_id'],
                  model_id=model_id, revision=revision, dimension=dimension, vectors=vectors)
    result['vector_hash'] = _generation(vectors)
    return result


def _semantic_rank(snapshot, query, encoder, vector_index, model_id, revision, limit, min_similarity=None):
    if len(snapshot['documents']) > MAX_VECTOR_DOCUMENTS:
        raise ValueError('Vector experiment supports at most 1000 documents')
    if vector_index.get('schema') != 1 or vector_index.get('vector_hash') != _generation(vector_index['vectors']):
        raise ValueError('Vector index integrity check failed')
    if (vector_index['dataset_id'], vector_index['generation_id'], vector_index['model_id'],
            vector_index['revision']) != (snapshot['dataset_id'], snapshot['generation_id'], model_id, revision):
        raise ValueError('Vector index does not match corpus or model')
    ids = {doc['id'] for doc in snapshot['documents']}
    if set(vector_index['vectors']) != ids:
        raise ValueError('Vector index document IDs differ')
    q = _vector(encoder(query))
    if len(q) != vector_index['dimension']:
        raise ValueError('Query vector dimension differs')
    scores = []
    for doc_id, values in vector_index['vectors'].items():
        vector = _vector(values)
        if len(vector) != len(q):
            raise ValueError('Document vector dimension differs')
        score = sum(a * b for a, b in zip(q, vector)) / (math.hypot(*q) * math.hypot(*vector))
        if min_similarity is None or score >= min_similarity:
            scores.append((doc_id, score))
    return sorted(scores, key=lambda item: (-item[1], item[0]))[:limit]


def retrieve(snapshot, query, mode='keyword', *, encoder=None, vector_index=None, model_id=None, revision=None, limit=10, min_similarity=None):
    validate_snapshot(snapshot)
    if mode not in {'keyword', 'semantic', 'hybrid'} or limit < 1:
        raise ValueError('Invalid retrieval mode or limit')
    if min_similarity is not None and (not math.isfinite(min_similarity) or not -1 <= min_similarity <= 1):
        raise ValueError('Minimum similarity must be finite and between -1 and 1')
    lexical = keyword_rank(snapshot, query, max(50, limit))
    status = 'ok'
    ranking = lexical
    if mode != 'keyword':
        try:
            if encoder is None or vector_index is None:
                raise ValueError('Local encoder and vector index are required')
            semantic = _semantic_rank(snapshot, query, encoder, vector_index, model_id, revision, max(50, limit),
                                      min_similarity)
            if mode == 'semantic':
                ranking = semantic
            else:
                scores = Counter()
                for results in (lexical, semantic):
                    for rank, (doc_id, _) in enumerate(results, 1):
                        scores[doc_id] += 1 / (60 + rank)
                ranking = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        except (ValueError, KeyError, TypeError, RuntimeError) as error:
            if mode == 'semantic':
                raise ValueError(f'Semantic retrieval unavailable: {error}') from error
            status = f'keyword fallback: {error}'
    docs = {doc['id']: doc for doc in snapshot['documents']}
    return dict(status=status, results=[dict(id=doc_id, url=docs[doc_id]['url'], title=docs[doc_id]['title'],
                                             snippet=docs[doc_id]['text'][:300], fetched_at=docs[doc_id]['fetched_at'],
                                             score=score) for doc_id, score in ranking[:limit]])


def evaluate(snapshot, queries, qrels, search):
    """Evaluate document IDs; no-answer queries are reported separately."""
    import math

    valid_ids = {doc['id'] for doc in snapshot['documents']}
    groups = {}
    for query in queries:
        relevant = qrels.get(query['id'], {})
        if not set(relevant) <= valid_ids or any(type(v) is not int or v < 1 for v in relevant.values()):
            raise ValueError('Invalid relevance judgments')
        results = [item['id'] for item in search(query['text'])][:10]
        if len(results) != len(set(results)) or not set(results) <= valid_ids:
            raise ValueError('Invalid retrieval results')
        group = groups.setdefault(query['group'], [])
        if not relevant:
            group.append(dict(no_answer_hit=int(bool(results))))
            continue
        def dcg(grades):
            return sum((2 ** grade - 1) / math.log2(rank + 2) for rank, grade in enumerate(grades))
        ideal = dcg(sorted(relevant.values(), reverse=True)[:10])
        group.append(dict(ndcg_at_10=dcg([relevant.get(doc_id, 0) for doc_id in results]) / ideal,
                          recall_at_10=len(set(results) & set(relevant)) / len(relevant),
                          top3=int(bool(set(results[:3]) & set(relevant)))))
    return {name: dict(count=len(rows), **{key: sum(row[key] for row in rows if key in row) /
                  sum(key in row for row in rows) for key in sorted({k for row in rows for k in row})})
            for name, rows in sorted(groups.items())}
