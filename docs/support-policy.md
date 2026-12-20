# Support policy

Package metadata permits Python 3.10 and later. Support is verified on the matrix below. The required CI matrix covers Linux 3.10–3.12 and macOS and Windows 3.12. Python 3.13 and 3.14 jobs are informational until their support is explicitly promoted. Consult the latest CI run for current evidence.

Python 3.10 has reached upstream end of life. Retaining it preserves existing installations. New installations should prefer a maintained Python version with a passing matrix. A future minimum-version increase will be announced in release notes and reflected in package metadata and CI together.

The default install has no model dependency. Optional ONNX wheels and models are platform-dependent. The verified real-model configuration is macOS ARM64 with Python 3.12. Other platforms require their own installation and inference checks. Ollama is an independently operated local service.

Security fixes target the latest release. Report issues using the process in SECURITY.md. Public CLI, index and API compatibility is described in the index and API documents. Experimental corpus and semantic interfaces may evolve before 1.0.
