# Local upgrade checkpoint

## State on 2026-12-20

The initial upgrade was developed on `codex/local-upgrade-2026` from v0.2.0 / `1c6491e`. PR #6 merged to master and v0.3.0 was published. Subsequent verification is recorded below and in the post-release validation report.

| Work | Local evidence | Remaining verification |
| --- | --- | --- |
| R1 | Sync/async redirect and sitemap requests check each destination before sending; mock transports record sends. | Network isolation and DNS rebinding remain outside the trusted-operator scope. |
| S1 | Pinned action commits, read-only defaults, Dependabot, workflow pin tests, scoped runtime SBOM and release artifact checks. Separate provenance job prepared. | GitHub CI, advisory audit, OIDC signing and downloaded artifact provenance verification passed. See post-release validation. |
| C1 | Shared crawl budget, robots rules, spacing, retry limits, byte limits and bounded queues. Offline sync/async transport tests pass. | Full RFC 9309 conformance, real network behavior and platform timing need further validation. Blocking reads may last until transport timeout. |
| W1 | Per-app index and locked cache, restricted links and CSV output, query limits, opt-in redacted access logs. | Reverse proxy and browser URL logs require operator configuration. |
| D1 | Versioned atomic document snapshots, integrity checks, 52 synthetic labeled queries and offline evaluation. | Snapshot/index/report replacement is individually atomic, not one transaction. More representative evaluation data is needed. |
| A1 | Opt-in local ONNX and loopback Ollama adapters, model pin checks, vector generation binding, RRF and fake-encoder tests. | Real ONNX execution verified with multilingual MiniLM FP32 and ARM64 INT8. The installed Qwen3.8-27B Q4_K_S does not declare embedding capability. BGE-M3 real Ollama embedding passed on macOS ARM64. Other model platforms remain unverified. |
| M1 | Support policy documented, informational Python 3.13/3.14 CI added. Existing supported versions unchanged. | Retain Python 3.10 compatibility for now and document the end-of-life tradeoff in support-policy.md. |

## Local evidence

Artifacts live under `.venv/.codex-storage/artifacts/local-upgrade/` on the external SSD. They are intentionally untracked. Reuse the existing Python 3.12 environment and source `.venv/.codex-storage/dev-env.sh` from the repository root before running commands. Set `PYTHONDONTWRITEBYTECODE=1` and put `COVERAGE_FILE`, pytest temporary directories, build output and logs under that directory.

Baseline 98 tests passed, branch-enabled coverage 78%, Ruff passed. After the local upgrades, 291 tests passed and one opt-in model test was skipped in the standard run. Both model variants passed that test separately. Coverage.py reports 99.36% combined coverage, 99.77% statement coverage (2,148 / 2,153) and 98.46% branch coverage (961 / 976). Ruff passed. The combined coverage gate is now 95%. Wheel and source distribution were built with the existing build tools. The wheel was installed with `--no-index --no-deps` into an external target and passed CLI, templates and API smoke checks using existing dependencies. Local SBOM and checksum/tag checks passed. The subsequent GitHub CI passed clean wheel installation and strict dependency audit on the configured matrix.

The initial 21-operation offline search replay measured baseline average 1.997 ms / p95 2.918 ms. Additional tests exposed a three-word phrase matching defect, which was corrected. A measured slowdown in phrase ranking was addressed by aggregating page weights once. The final three replays averaged 0.154, 0.165 and 0.147 ms, with p95 0.530, 0.557 and 0.492 ms. The result rate was 100%. Five repeated batches per implementation measured median average 2.054 ms on the original code and 0.205 ms on the updated code. The latest offline replay averaged 0.149 ms with p95 0.494 ms and a 100% non-empty result rate. These local timings are indicative. Phrase and unordered match semantics changed to require all query terms, and near-equal score ties may order differently.

Synthetic evaluation has 12 exact, 12 phrase, 12 paraphrase, 12 Chinese and 4 no-answer queries. Keyword nDCG@10 / Recall@10 were 1.0 / 1.0 for exact and phrase, 0.469 / 0.5 for paraphrases, and 0 / 0 for Chinese cross-language queries. No-answer hit rate was 0. These labels are small and synthetic. Real model results are recorded below.

## GitHub continuation — 2027-01-05

GitHub Actions quota exhaustion was reported by the user. No remote workflow was triggered in this round. The follow-up was subsequently canceled after successful release. Quota availability needs verification.

Historical checklist retained for context. The release and follow-up checks below supersede it.

1. Verify the external volume, physical repository path, free space, branch and git status. Preserve all local changes.
2. Re-run local tests and review the diff. Verify the current remote default branch and Actions availability. Check dependency advisories and platform support.
3. Obtain explicit authorization for committing and pushing this branch. Once authorized, run the CI matrix, strict dependency audit, package smoke and SBOM checks. Review failures before retrying. Avoid repeated runs while quota remains unavailable.
4. Review the proposed release workflow in a safe authorized context. Actual provenance requires a tag workflow with repository permissions. Verify the release notes and version before any separately authorized tag or publication. Verify downloaded checksums and provenance with the expected repository and workflow identity.
5. Record run URLs, exact commit and results. If quota remains unavailable, stop and record the blocker.

## Storage and risk

At the end of the local run the repository occupied about 80 MiB, the environment 74 MiB, shared project storage 6.7 MiB and local upgrade artifacts 3.0 MiB. These are overlapping totals. The external volume had about 1.4 TiB free and the internal volume 277 GiB free. No large internal writes were observed in the project-directed operations; macOS and applications can still write small system caches. No system-wide disk attribution was performed. Disposable test/build outputs under the artifact directory can be cleared after retaining evidence. No other caches or files were deleted.

The temporary Ollama service was stopped after the capability check. The installed model declared completion, vision, tools and thinking capabilities.

## Real embedding validation

Downloaded the Apache-2.0 sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 at revision e8f8c211226b894fcb81acc59f3b34ba3efd5f42 from the official Hugging Face repository. Verified SHA-256 against the repository's file metadata. FP32 model hash 10f7a088420252b26caf819236ca2c9d2987afd0fc06fec7553b542a5655a05a, ARM64 INT8 hash 783fea82d71a58179b830a4dbd2d58447e640609e98eedf9ffa12622d375a672, tokenizer hash 2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8. The model files and manifests are under .venv/.codex-storage/models/. Both variants produced 384-dimensional vectors on macOS ARM64 and passed opt-in smoke tests. No model files are tracked in Git.

On 12 synthetic documents and 52 queries, hybrid nDCG@10 was 1.000 for exact and phrase queries with both variants. For paraphrases, keyword scored 0.469, FP32 hybrid 0.877 and INT8 hybrid 0.877. For Chinese queries, keyword scored 0, FP32 hybrid 0.938 and INT8 hybrid 0.908. Both hybrid variants returned results for all four no-answer queries. These small, reused synthetic labels do not establish generalization.

Single local runs measured FP32 model load 0.764 s, peak process RSS 1,800 MiB and hybrid median/p95 3.842/6.249 ms. INT8 measured 0.559 s, 794 MiB and 2.802/4.210 ms. RSS is the process high-water mark, and latency includes snapshot validation and ranking. These measurements are not production performance guarantees.

An optional cosine threshold was evaluated on the same fixture. INT8 at 0.18 eliminated the four no-answer hits without reducing the reported group metrics. At 0.20, Chinese recall fell to 0.75. This is exploratory tuning on the evaluation set, so no threshold was made the default. Validate a threshold using separate representative labels.

The JSON reports and vectors are in .venv/.codex-storage/artifacts/local-upgrade/. The comparison script is scripts/evaluate_retrieval.py. The local environment passed pip check. This describes the initial local run. The subsequent release is recorded in the post-release verification section.

## Post-release verification

PR #6 merged to master at `222f03d6e73cba1f78a8fd477a49570c31f295e0`. The [main CI](https://github.com/frankwyf/web_crawling/actions/runs/50620366568) and [release workflow](https://github.com/frankwyf/web_crawling/actions/runs/50620441498) succeeded. [v0.3.0](https://github.com/frankwyf/web_crawling/releases/tag/v0.3.0) was published. The January 5 follow-up was canceled. See [post-release validation](post-release-validation.md) for independent provenance, real Ollama and public-document evaluation, and reproducible scale results.
