"""Local corpus commands. Ollama access is opt-in and restricted to loopback."""
import json

from .corpus import build_snapshot, build_vectors, evaluate, load_snapshot, retrieve, save_snapshot
from .local_encoder import LocalEncoder
from .ollama_encoder import OllamaEncoder
from .storage import atomic_write_json


def read_json(path):
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


def add_encoder_options(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--model-dir', help='Hash-verified local ONNX model directory.')
    group.add_argument('--ollama-model', help='Exact name of an installed local Ollama embedding model.')
    parser.add_argument('--ollama-digest', help='Full SHA-256 digest of the installed Ollama model.')
    parser.add_argument('--ollama-url', default='http://127.0.0.1:11434', help='Trusted loopback Ollama origin.')


def make_encoder(args):
    if args.ollama_model:
        return OllamaEncoder(args.ollama_model, args.ollama_digest, args.ollama_url)
    if args.ollama_digest:
        raise ValueError('--ollama-digest requires --ollama-model')
    if args.model_dir:
        return LocalEncoder(args.model_dir)
    raise ValueError('Specify --model-dir or --ollama-model and --ollama-digest')


def add_commands(subparsers):
    build = subparsers.add_parser('corpus-build', help='Build a document snapshot from authorized local JSON.')
    build.add_argument('--input', required=True, help='JSON with dataset_id and documents.')
    build.add_argument('--output', required=True)
    search = subparsers.add_parser('corpus-search', help='Search a local document snapshot.')
    search.add_argument('--corpus', required=True)
    search.add_argument('query')
    search.add_argument('--mode', choices=['keyword', 'semantic', 'hybrid'], default='keyword')
    add_encoder_options(search)
    search.add_argument('--vectors')
    search.add_argument('--min-similarity', type=float, help='Optional minimum cosine similarity for vector results.')
    vectors = subparsers.add_parser('corpus-vectors', help='Build vectors using an explicitly supplied local model.')
    vectors.add_argument('--corpus', required=True)
    add_encoder_options(vectors)
    vectors.add_argument('--output', required=True)
    evaluation = subparsers.add_parser('corpus-evaluate', help='Evaluate ranking on a labeled local dataset.')
    evaluation.add_argument('--mode', choices=['keyword', 'semantic', 'hybrid'], default='keyword')
    add_encoder_options(evaluation)
    evaluation.add_argument('--vectors')
    evaluation.add_argument('--min-similarity', type=float, help='Optional minimum cosine similarity for vector results.')
    evaluation.add_argument('--corpus', required=True)
    evaluation.add_argument('--labels', required=True, help='JSON with queries and qrels.')
    return {'corpus-build', 'corpus-search', 'corpus-evaluate', 'corpus-vectors'}


def run(args):
    if args.command == 'corpus-build':
        data = read_json(args.input)
        snapshot = build_snapshot(data['dataset_id'], data['documents'])
        save_snapshot(args.output, snapshot)
        print(snapshot['generation_id'])
    elif args.command == 'corpus-search':
        options = dict(min_similarity=args.min_similarity)
        if args.mode != 'keyword':
            if not (args.model_dir or args.ollama_model) or not args.vectors:
                raise ValueError('Semantic and hybrid modes require a model and --vectors')
            try:
                encoder = make_encoder(args)
                options = dict(encoder=encoder, vector_index=read_json(args.vectors),
                               model_id=encoder.model_id, revision=encoder.revision,
                               min_similarity=args.min_similarity)
            except (OSError, ValueError, RuntimeError) as error:
                if args.mode == 'semantic':
                    raise ValueError(f'Semantic retrieval unavailable: {error}') from error
                snapshot = load_snapshot(args.corpus)
                result = retrieve(snapshot, args.query)
                result['status'] = f'keyword fallback: {error}'
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return
        print(json.dumps(retrieve(load_snapshot(args.corpus), args.query, args.mode, **options),
                         ensure_ascii=False, indent=2))
    elif args.command == 'corpus-vectors':
        encoder = make_encoder(args)
        vectors = build_vectors(load_snapshot(args.corpus), encoder, encoder.model_id, encoder.revision)
        atomic_write_json(args.output, vectors)
        print(f'Vectors written: {args.output}')
    else:
        snapshot = load_snapshot(args.corpus)
        labels = read_json(args.labels)
        if labels['generation_id'] != snapshot['generation_id']:
            raise ValueError('Labels belong to a different corpus generation')
        options = dict(min_similarity=args.min_similarity)
        if args.mode != 'keyword':
            if not (args.model_dir or args.ollama_model) or not args.vectors:
                raise ValueError('Semantic evaluation requires a model and --vectors')
            encoder = make_encoder(args)
            options = dict(encoder=encoder, vector_index=read_json(args.vectors),
                           model_id=encoder.model_id, revision=encoder.revision,
                               min_similarity=args.min_similarity)

        def search(query):
            result = retrieve(snapshot, query, args.mode, **options)
            if result['status'] != 'ok':
                raise ValueError('Evaluation cannot use a fallback ranking')
            return result['results']

        report = evaluate(snapshot, labels['queries'], labels['qrels'], search)
        print(json.dumps(report, ensure_ascii=False, indent=2))
