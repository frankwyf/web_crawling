# Local upgrade guide

This branch retains the v0.2.0 keyword index, CLI and Quotes profile. The new corpus and semantic commands are experimental. Run tests offline with the project environment.

## Crawl controls

The crawler checks each redirect before sending it. A crawl fetches robots.txt once per origin, applies the most specific matching agent and longest path rule, and prefers Allow on a tie. Wildcards and end anchors are supported. A 404 or 410 permits crawling. Other unsuccessful robots responses stop that origin. Robots redirects remain same-origin. The parser covers the tested RFC 9309 rules and is not a full conformance certification.

Requests share a start interval, including robots, sitemaps, redirects and retries. Default limits are 300 HTTP attempts, 300 seconds, 1,000 queued URLs, five redirects, two retries, 2 MiB decoded HTML, 5 MiB sitemap and 512 KiB robots. Retry-After is honored within the time budget. Missing Content-Type is accepted for compatibility. Unexpected declared types are rejected. No environment proxy or .netrc credentials are used by default. TLS verification remains enabled. The policy is for trusted local operators and is not network isolation or a defense against DNS rebinding.

Programmatic callers can pass `policy=CrawlPolicy(...)` to `crawl_website_by_mode`. Time limits are checked at request scheduling and between decoded chunks. A blocking socket read may last until its transport timeout. Review authorization and site terms before crawling.

## Search UI

Search inputs are limited to 512 characters. Each app owns a copy of its index and its own cache. Access statistics are off by default. Enable them with `web-crawling web --index-file site.json --access-log logs/access.log`. The app omits query text from new logs. Old logs may contain it and remain sensitive. The built-in server removes query strings from request lines; browsers and reverse proxies can still retain URLs. Limit access and retention at those boundaries. Dashboard reads are limited to 30 files and 1 MiB per file.

## Local corpus

From the repository root, using the bundled synthetic fixture

```sh
python -m web_crawling corpus-build --input tests/fixtures/retrieval/input.json --output corpus.json
python -m web_crawling corpus-search --corpus corpus.json password
python -m web_crawling corpus-evaluate --corpus corpus.json --labels tests/fixtures/retrieval/labels.json
```

For an authorized crawl, add `--corpus-file corpus.json --dataset-id my-site` to the build command. The snapshot contains extracted plain text, source URLs and timestamps. The stable ID hashes the normalized URL. Content hashes and a generation hash detect changes. Duplicate identical records collapse; conflicting records fail. Build a replacement to remove documents. Existing vector snapshots then fail generation validation. Remove obsolete local copies explicitly when withdrawing data. Each file is replaced atomically, but the index, report and corpus are not a multi-file transaction.

The fixture is original synthetic text under the repository MIT license. Its 52 queries include 12 exact holdout queries, 12 phrases, 12 paraphrases, 12 Chinese queries and 4 no-answer cases. The labels are in `tests/fixtures/retrieval/labels.json`. This small fixture is a regression check, not evidence of real-world multilingual quality.

## Optional local semantic experiment

Install the `semantic` extra into the project environment only after reviewing platform wheels and storage. The package does not bundle or download models. Review the model license, revision and storage budget before acquiring files. A model directory must contain `model.onnx`, `tokenizer.json` and `manifest.json`. The manifest requires `model_id`, `revision`, `license` and `sha256` mapping both filenames to their expected SHA-256 hashes. An optional integer `max_length` controls token truncation and defaults to 256. Supply a self-contained CPU ONNX sentence model with supported input names and either sentence embeddings or token embeddings suitable for mean pooling. External tensor data is rejected. Hashes establish file consistency with the supplied manifest, so obtain the manifest from a trusted source.

```sh
python -m web_crawling corpus-vectors --corpus corpus.json --model-dir /path/to/approved-model --output vectors.json
python -m web_crawling corpus-search --corpus corpus.json --mode hybrid --model-dir /path/to/approved-model --vectors vectors.json "reset access"
```

An alternative uses an already installed Ollama embedding model. Supply its exact name and full digest from `ollama list` or the local `/api/tags` endpoint. The adapter checks the digest and declared embedding capability, rejects redirects and remote origins, and never pulls models. The loopback server must be trusted because it receives document text and queries. The server must already be running.

```sh
python -m web_crawling corpus-vectors --corpus corpus.json --ollama-model MODEL --ollama-digest FULL_SHA256 --output vectors.json
python -m web_crawling corpus-search --corpus corpus.json --mode hybrid --ollama-model MODEL --ollama-digest FULL_SHA256 --vectors vectors.json "reset access"
```

Use `--ollama-url http://127.0.0.1:11434` to select a different loopback port. Model tags are mutable, so the digest is checked around each embedding request. A server on loopback can still be a proxy or forwarder, so verify its configuration. The adapter rejects models that do not declare embedding support.

Keyword is the default. Semantic mode reports errors; hybrid reports keyword fallback when local model loading or vector validation fails. Vector search is limited to 1,000 documents. Both raw text and vectors are sensitive local data. No generated answers or remote inference are supported. The checkpoint records local macOS ARM64 measurements. Other platforms and representative production quality remain unverified.

## Release and maintenance

Python 3.10 remains in the existing support metadata and CI matrix. Its upstream support has ended. The proposed 3.11 minimum is a separate compatibility decision after CI verifies the replacement matrix. See [the upgrade roadmap](ai-security-upgrade.md) and [the local checkpoint](local-upgrade-status.md).

The release workflow checks tag and distribution metadata, requires the Linux Python 3.12 default-runtime SBOM, and requests build provenance in a separate permissions-scoped job. The SBOM describes that installed runtime dependency closure, excluding optional semantic dependencies and tools. The v0.3.0 release workflow completed signing and publication. Independent verification instructions and evidence are recorded in the post-release validation report.

## Reproducing a real-model comparison

The optional comparison script uses a local, hash-verified model and never downloads at runtime. A validated example used `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` at revision `e8f8c211226b894fcb81acc59f3b34ba3efd5f42` under Apache-2.0. Use the repository's `semantic` extra in the project virtual environment. Keep the model and output files outside version control on approved storage.

```sh
python -m scripts.evaluate_retrieval --corpus corpus.json --labels tests/fixtures/retrieval/labels.json \
  --model-dir /path/to/verified-model --report comparison.json --vectors vectors.json
```

The report contains per-group ranking metrics, latency, model load and vector build time, and peak process RSS. Results on the synthetic fixture are exploratory. Use representative, independently labeled holdout data before changing the default search mode. Keep keyword search available for exact identifiers and no-answer cases.

The optional `--min-similarity` flag on corpus-search, corpus-evaluate and the comparison script filters vector candidates by cosine similarity. It can reduce false positives and also discard relevant results. Hybrid search can still return keyword matches. The default leaves the filter disabled. Calibrate on separate labeled data.

For an explicitly selected local model, run the opt-in smoke test with `WEB_CRAWLING_TEST_MODEL=/path/to/verified-model python -m pytest tests/test_real_encoder.py`. Normal CI skips this test and never downloads a model. See [the checkpoint](local-upgrade-status.md) for measured results and limitations.

## Independent documentation evaluation

The optional `scripts.evaluate_kubernetes` experiment uses 14 sections from the Kubernetes website, with original English and Chinese queries and two no-answer cases. Download the five Markdown files at revision `62f19daf4d8c5966182d190f17f7f97ee6597a43` from `content/en/docs/concepts/configuration/` into an external directory. The source is licensed under [CC BY 4.0](https://github.com/kubernetes/website/blob/62f19daf4d8c5966182d190f17f7f97ee6597a43/LICENSE). Attribute Kubernetes contributors, retain the license, and identify section extraction and text normalization when redistributing. The source text is not bundled.

```sh
python -m scripts.evaluate_kubernetes --source /external/kubernetes --model-dir /external/verified-model --output /external/evaluation
```

The source files are `configmap.md`, `secret.md`, `manage-resources-containers.md`, `organize-cluster-access-kubeconfig.md` and `windows-resource-management.md`. The pinned revision is recorded in the report. This is a small manually labeled external-text check, not a representative production holdout.

The evaluation uses a `?section=` suffix as a stable local document identifier. It does not name a Kubernetes API parameter. To open a section, replace the query with the corresponding heading anchor. For example, [ConfigMap object](https://kubernetes.io/docs/concepts/configuration/configmap/#configmap-object). The source is Kubernetes website contributors, with headings and text extracted and whitespace normalized. Queries and judgments were written for this experiment.
