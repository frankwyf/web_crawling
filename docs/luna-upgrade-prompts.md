# 给 Luna 的实施提示词

先复制下方「首次实施」整段。后续每轮使用同一段，把「本轮只做 R1」替换为对应的单个续用任务。先阅读[审计](ai-security-audit.md)和[升级流程](ai-security-upgrade.md)，以合并后的现状为准。

## 首次实施

```text
你负责实施 frankwyf/web_crawling 的一个工作包。我会安排独立审计和是否发布的决定。仓库在 /Volumes/KIOXIA_SSD/Personal_Project/GitHub_Projects/web_crawling。

先执行 pwd -P、diskutil info /Volumes/KIOXIA_SSD、df -h / .，确认仓库及可用空间在挂载正常的外置 APFS SSD。用 git status、HEAD、远程默认分支和适用 AGENTS.md 核实当前状态。保留已有修改和 docs/roadmap.md、docs/ai-security-audit.md、docs/ai-security-upgrade.md、docs/luna-upgrade-prompts.md 交接文档。以已确认的默认分支提交为实现基线，在独立本地分支工作。如果现有修改仅为这四份文档，且当前 HEAD 等于基线，可以在当前检出位置创建新的实现分支，把文档留在工作区并与实现分开审查。遇到其他用户修改，先选择可安全保留原工作区的外置分支或工作方式。不要清理、覆盖或藏起用户改动。审计基线为 1c6491ec9730f2c59a7f076d2372b0b7b232b077。比较相关代码漂移，避免重复修复。

遵守 External SSD Only Development Policy。复用仓库 .venv（本机现有 Python 3.12）；安装前在实际执行进程中从已核实的仓库根路径加载 .venv/.codex-storage/dev-env.sh（若不存在，用 scripts/dev_env.sh）。逐一核实 .venv 及 UV_CACHE_DIR、UV_PYTHON_INSTALL_DIR、UV_PYTHON_BIN_DIR、UV_TOOL_DIR、UV_TOOL_BIN_DIR、PIP_CACHE_DIR、XDG_CACHE_HOME、XDG_DATA_HOME、TMPDIR、HF_HOME、TORCH_HOME、MPLCONFIGDIR、PLAYWRIGHT_BROWSERS_PATH 的真实路径及设备号。使用 .venv/bin/python，避免全局安装。pytest basetemp、覆盖率文件、Ruff 缓存、benchmark 历史和构建目录放在外置盘。外置盘或任何必要路径不合规，停止对应步骤。禁止先写内置盘再搬迁。任何模型下载都先提交型号、许可证、对应 revision、文件大小和磁盘预算，由我授权。

本轮只做 R1（A01）。先阅读 web_crawling/core.py、tests/test_core_modes.py、SECURITY.md、docs/api.md 和三份交接文档。保留 generic、Quotes profile、同源规则、真实最终响应 URL、相对 URL 解析和现有 query 顺序/重复参数/跟踪字段契约。同步页面、异步页面和 sitemap 共用发送前的准入与跳转决策；在传输层禁用自动跳转。验证 HTTP(S)、主机/端口和不含用户信息，有限地处理同源相对跳转、循环、无效 Location 与预算耗尽。审查当前 Requests 在关闭跳转后可能访问响应体的行为，并记录 TLS、环境代理和认证有无变化。此轮保持本地可信操作者边界。用记录发送动作的 Fixture 或 Mock 验证拒绝的目标没有收到请求。C1 才做 robots、重试和资源预算；本轮只保留演进空间。

执行 Plan → Test → Implement → Review → Iterate。先记录完整本地基线，再用失败测试验证当前行为。只测本地 Mock、合成 Fixture、Flask test client 或 loopback。保留现有离线守卫。不要访问被抓取的真实网站，也不要使用真实凭据、第三方目标或漏洞利用。测试失败时最多三轮诊断、最小修复和复测。验证正常入口和适用的既有回归用例，再运行完整 pytest、Ruff、分支覆盖率和离线 benchmark。不要删除测试或降低覆盖率门槛。

在经确认的外置盘环境中可按下面的命令执行基线与最终测量。复测时把 baseline 改为 final，确保不会覆盖基线产物。覆盖率文件与 pytest 临时目录不得为项目之外的默认位置。

task_evidence="$(pwd -P)/.venv/.codex-storage/artifacts/luna-r1/baseline"
mkdir -p "$task_evidence"
export PYTHONDONTWRITEBYTECODE=1
export COVERAGE_FILE="$task_evidence/coverage.data"
export RUFF_CACHE_DIR="$task_evidence/ruff-cache"
.venv/bin/python -m ruff check .
.venv/bin/python -m coverage run -m pytest --basetemp "$task_evidence/pytest" -o "cache_dir=$task_evidence/pytest-cache"
.venv/bin/python -m coverage report -m
.venv/bin/python -m web_crawling benchmark --index-file invert_index.json --history-file "$task_evidence/benchmark.jsonl" --runs 3

交付最小 diff、用户可见变化和回退方式、基线 SHA、测试失败/通过证据、覆盖率、Ruff 和离线 benchmark 的前后结果。说明未验证的条件，并列出可供审计的绝对证据路径和源代码位置。报告 SSD 容量、仓库/.venv/缓存/临时与测试产物大小，有限范围内观察到的内置盘写入和可清理项；不要删除用户文件。GitHub CI 如果未运行，请注明。保持本地变更可复查，未经本轮单独授权不要推送、合并、创建发布、改仓库设置或部署。完成一个工作包后停下。
```

## 后续工作包

用下方一段替换首次提示词中以「本轮只做 R1」开头的一整段，并同步替换示例证据目录中的 `luna-r1`。实测版本、预算和预期行为以当前合并代码和[验收条件](ai-security-upgrade.md)为准。

### S1 · 发布供应链

```text
本轮只做 S1（A05）。第一个 PR 固定 Actions 的完整 SHA、减少凭据持久化及权限，验证旧门禁继续有效。后续单独 PR 处理依赖更新及发布 SBOM/attestation。对照 CI、Release、prepare_release.py、现有 smoke 入口和上游文档。审计精确注明运行环境；待发布包与当前 workflow 的产物为同一批。先验证负例和不可用情形，必要的远程权限、GitHub 实际出证、发布设置与真实发布单列交维护者授权。不要把 SARIF 的成功退出当成无问题。交付可读的验证命令、待授权项与回退方式。
```

### C1 · 抓取规则

```text
本轮只做 C1（A02），以 R1 已验收为前置。用统一的请求调度管理 robots、重试、Retry-After、间隔与时间/尝试/队列/响应预算。用 Fake 时钟及同一组 Mock 验证 sync/async 的请求边界、有效请求数、超预算、失败退出和可释放资源。将实际默认值、覆盖方式与 robots 状态码规则写入文档，核实已装包的离线 demo 和 Quotes profile。
```

### W1 · 本地搜索边界

```text
本轮只做 W1（A03/A04）。可以按 app 状态隔离与输出/日志边界拆成小 PR。使用两份无敏感词的本地索引做顺序与并发回归，覆盖搜索、导出、仪表盘和缓存。验证旧 JSON 索引与查询返回结构继续可读，非 HTTP(S) 标识正常显示为文本。对 CSV、日志和查询输入用无害合成数据检查边界，文档记录更改后的默认隐私和保留策略。
```

### D1 · 文档快照与基线

```text
本轮只做 D1（A07），以 W1 已验收为前置。保留旧 JSON 并增量增加版本化文档快照。用本地授权 HTML 提取标题、正文及稳定来源，验证重建、删除、失败写入、代际切换与旧索引承接。把 corpus/queries/qrels 固定到可重跑的离线评测，按语言与意图分组，先报告 v0.2 兼容关键词路径的指标。交付人工标注说明和数据许可证。
```

### A1 · 本地语义搜索实验

```text
本轮只做 A1（A08），以 R1/C1/W1/D1 已验收为前置。先实现 Fake 编码器下的可选检索，冻结语料、门槛和候选预算，再提交真实模型的准备计划。获得模型授权才下载权重。默认安装、入口、API 和关键词体验不依赖模型。实验程序按数据集及代际筛选，检索同一语料并提供原文引用，验证离线、兼容、撤回和基线回退。提交 nDCG/Recall、精确查询、无答案、延迟、内存及磁盘结果。实验未达到约定标准时，保持功能关闭并交付证据。此阶段只做检索。
```

### M1 · Python 支持矩阵

```text
本轮只做 M1（A06）。先验证当前官方 Python 生命周期以及预期依赖 wheel，基于实际 CI 结果提议新 minor 的支持矩阵。把 3.10 EOL 与 3.11 或更高的项目下限变更单列，变更 metadata、tox、Ruff、CI 和文档一致性，保留 v0.2.0 的历史安装路径。新版本 test matrix 通过才宣布支持。交付兼容说明和恢复路径。
```

## 审计交接格式

```text
工作包和风险 ID：
基线 SHA / 当前分支或提交：
读取的代码和实际改动：
先失败的用例及根因：
复测命令和证据绝对路径：
兼容性、默认值及回退：
CI/发布验证状态与待授权动作：
未验证行为或剩余风险：
Storage Usage Report：
```
