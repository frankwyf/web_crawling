# v0.3.0 post-release validation

## Release provenance

The [release run](https://github.com/frankwyf/web_crawling/actions/runs/50620441498) succeeded. The downloaded wheel, source distribution and Linux Python 3.12 default-runtime SBOM matched SHA256SUMS. GitHub CLI 2.108.0 independently verified all three attestations against `frankwyf/web_crawling/.github/workflows/release.yml`. The verified statement identifies `refs/tags/v0.3.0` and commit `222f03d6e73cba1f78a8fd477a49570c31f295e0`. The checksums establish file consistency; the verified provenance establishes the expected build identity.

For each downloaded artifact, run

```sh
gh attestation verify ARTIFACT -R frankwyf/web_crawling \
  --signer-workflow frankwyf/web_crawling/.github/workflows/release.yml
```

Inspect the verified statement for the expected tag and commit. The CLI requires GitHub authentication. No credentials belong in the repository.

## External documentation retrieval

Kubernetes website contributors publish the source under [CC BY 4.0](https://github.com/kubernetes/website/blob/62f19daf4d8c5966182d190f17f7f97ee6597a43/LICENSE). The [evaluation guide](local-upgrade-guide.md#independent-documentation-evaluation) identifies the pinned files and transformations. The experiment used 14 sections, 14 English and 14 Chinese queries, and two no-answer queries. Queries and judgments were manually written for this experiment. The source text is not bundled.

| Mode | English nDCG@10 | Chinese nDCG@10 | No-answer hit rate |
| --- | ---: | ---: | ---: |
| Keyword | 0.876 | 0.390 | 1.0 |
| MiniLM INT8 semantic | 0.912 | 0.877 | 1.0 |
| MiniLM INT8 hybrid | 0.974 | 0.806 | 1.0 |
| BGE-M3 semantic | 1.000 | 0.974 | 1.0 |
| BGE-M3 hybrid | 0.947 | 0.885 | 1.0 |

Both models retained English and Chinese Recall@10 of 1.0 in hybrid mode. The keyword baseline had Chinese recall 0.571. Both no-answer queries returned results. The small, manually labeled set provides external-text evidence and does not establish production quality or independently adjudicated relevance. Calibrate abstention on separate representative labels.

## Ollama

BGE-M3 was downloaded to the external SSD in a dedicated Ollama model directory. The pinned digest is `7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab`. The real loopback adapter built 1,024-dimensional vectors and completed semantic and hybrid retrieval. Building the 14-section vectors took 4.03 seconds; hybrid median/p95 was 116.38/118.38 ms, including digest checks and local service calls. The temporary service was stopped afterward. These are single-run measurements.

## Scale

The reproducible `scripts.benchmark_semantic_scale` test used 1,000 synthetic documents and three groups of 12 queries with MiniLM INT8 on macOS ARM64. Model loading took 0.89 s, vector construction 2.55 s, peak process RSS 868 MiB, and hot p95 was 134.7–140.7 ms. The initial 250 ms target was met on this machine. Run

```sh
python -m scripts.benchmark_semantic_scale --model-dir MODEL_DIR --output REPORT_PATH
```

## Remaining scope

[Support policy](support-policy.md) retains Python 3.10 compatibility and documents the upstream end-of-life tradeoff. A future minimum-version increase needs a separate compatibility decision. Real production relevance, other platforms' optional model wheels, and full RFC robots conformance remain unverified.
