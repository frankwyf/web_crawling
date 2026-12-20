# AI 与安全升级审计

调研日期为 2026-12-20。审计基线为 [v0.2.0 / 1c6491e][baseline]，当日远程默认分支 `master` 与该标签指向同一提交。目标用户是维护说明文档、小型静态网站或教学语料的人。产品定位为本地运行的授权站点抓取与可追溯搜索工具，继续支持 CLI、Web UI 和 Quotes 示例。

本轮阅读了抓取、索引、Flask、模板、评测与发布代码，复核了 GitHub 发布记录和上游文档。以下是源码观察与设计风险。未请求目标网站、动态验证漏洞或刷新依赖漏洞清单。发布记录中的 98 项测试、78% 分支覆盖率和离线查询回放来自 [v0.2.0 验证报告](releases/v0.2.0-validation.md)。[Release workflow][run] 的最终状态为 success。公共 API 返回当前 release 的 `immutable=false`，可见 ruleset 列表为空。传统 branch protection、私密报告开关及账户权限没有核实。

## 证据与优先级

P0 是下次安全维护优先项。P1 进入后续常规版本。P2 需要价值或需求证据。等级只表示本项目的处理顺序。

| ID | 优先级 | 源码证据与适用边界 | 升级方向 |
| --- | --- | --- | --- |
| A01 | P0 | 同步页面和 sitemap 使用 Requests 的默认跳转行为，异步明确允许自动跳转。同源检查发生在最终响应之后。现有外域回归测试验证结果被丢弃，未证明传输层从未请求外域。客户端也未显式退出环境代理或 Requests 的环境认证。 [页面与 sitemap][fetch] · [客户端初始化][session] · [现有用例][redirect-test] · [Requests 源码][requests] · [HTTPX 环境变量][httpx] | 保留本地操作者提供入口的模式。发出每次请求前检查协议、用户信息和同源，显式管理每一次跳转，对页面、robots 和 sitemap 一致。使用合成传输记录验证。 |
| A02 | P1 | 同步适配器拥有重试，异步没有同等重试，每个异步任务在收到响应后各自休眠。成功页计数限制不了总尝试次数。两条路径读取响应后才解析 XML 或 HTML，无显式正文、队列或总时长预算。 [同步与异步请求][fetch] · [同步队列][sync-queue] · [异步批次][async-queue] | 统一 robots、每源请求间隔、重试与总预算，流式限制解码后字节数，在解析前判定内容类型。记录有限类别的拒绝原因。 |
| A03 | P1 | Flask 工厂清理模块级 `index` 和 `_SEARCH_CACHE`，所有实例共享同一份数据。搜索缓存读取模块级索引，仪表盘也直接读取它。三条查询入口读取 `q`，日志默认记录原始查询和部分原始参数，仪表盘读取匹配的日志文件。风险首先表现为同进程应用状态串扰和本地敏感查询残留。 [缓存][cache] · [仪表盘][dashboard] · [日志与工厂][app] · [查询和导出][search-api] | 每个 app 拥有独立快照、缓存和明确配置的日志来源。缩小默认日志内容和读取预算，保留可用的诊断指标。 |
| A04 | P1 | 旧索引 `URL` 字段允许任意非空标识，Web 模板直接使用该值作为链接地址。CSV 导出将索引和部分日志字符串交给 CSV writer。HTML 文本转义和 CSV 字段转义分别处理其格式，展示 URL 的协议和电子表格对单元格的解释仍需单独约束。本轮未做浏览器或电子表格动态验证。 [索引验证][storage] · [模板][template] · [CSV 导出][csv] | 在渲染边界决定哪些值可点击，在 CSV 输出边界处理可解释为公式的文本。保留旧标识以及 JSON API 的原值。 |
| A05 | P0 | 既有门禁覆盖 lint、离线测试、分支覆盖率、严格 pip-audit 和安装包验证，发布复用同批 Linux 产物并生成校验和。Actions 使用可变版本标签，写权限的发布 job 运行 checkout、setup 和下载动作。审计 job 的 freeze 包含审计工具本身，且同一运行跨平台安装包未使用完全相同的解析环境。 [CI][ci] · [发布][release] | 固定 Actions 依赖并收窄 job 权限，保留 strict audit。区分运行依赖与审计/构建依赖，发布实际交付产物的来源证明与明确范围的 SBOM。 |
| A06 | P0 | 元数据允许 Python 3.10，CI 只覆盖 3.10–3.12，而上游列出 3.10 于 2026-10-01 结束支持。 [项目元数据][metadata] · [CI][ci] · [Python 生命周期][python] | 单独提交支持策略变更。维持已有发布可安装，建议下一 minor 的支持下限为 3.11，新增一个当前受支持版本的覆盖，再按平台结果宣布支持。 |
| A07 | P1 | 抽取得到的文本被转成词项，索引中保留位置、频次、URL 等字段，未保存可引用的原始段落。现有回放按耗时、结果个数和非空率度量，没有从人工标注的相关性推导检索质量。 [抽取][extract] · [倒排索引][index] · [回放][benchmark] | 增加独立的文档快照和离线相关性评测。保留现有关键词基线，AI 检索先用相同语料与它比较。 |
| A08 | P2 | 当前发布没有模型、生成、工具调用或向量索引。将来若把抓取正文交给生成模型，网页文本会成为不可信输入。跨语料库召回、内容撤回及模型来源是新增边界。 [OWASP Prompt Injection 2026][owasp-injection] · [Vector and Embedding Weaknesses 2026][owasp-vector] · [Agentic Applications 2026][owasp-agent] | 首版语义功能只返还受数据集约束的搜索结果与原文段落。生成问答另行评估，要求引用校验，并由应用层约束权限。 |

### 目标边界

仓库当前以本地、受信任操作者为假设。授权来源是操作者配置，robots 表达站点的爬取偏好。同源判断的目标是约束准入和跳转，DNS、代理、自定义传输、本地网络和进程权限属于独立边界。公共服务接收任意 URL、私有站点账号以及跨用户授权均超出本路线的目标。

未来的文章、标题、片段和向量来自受控导入流程，内容本身属于不可信数据。它们可以参与检索和展示。配置、存储写权限、网络和发布权限由源码和操作者掌握。文档、片段和向量按同一数据集归属管理，模型及索引使用各自版本，模型与索引日志只保留必要元数据。

## GitHub 开源项目调研

版本是调研日通过 GitHub Releases API 获取的 latest 快照，只用于记录研究时间点。选型应以实际运行环境、许可证和评测结果为准。

| GitHub 项目 | 可借鉴的做法 | 本项目的采用方式 |
| --- | --- | --- |
| [Scrapy][scrapy-rc] 2.20.0 | 用下载层设置超时、大小和域名并发，AutoThrottle 以下载槽为调度单位。 [下载设置][scrapy-size] · [AutoThrottle][scrapy-rate] | 保留现有 crawler 与 profiles，先在两种传输之间共享规则和退出预算。将来需要持久化队列或复杂 middleware 时，再评估替换成本。 |
| [Meilisearch][meili-rc] v1.60.2 | 将全文检索、向量检索与混合比例作为独立配置。 [Hybrid ranking][meili] | 保留可控的关键词基线，实验模式比较纯关键词、纯向量和混合。独立搜索服务需要部署、权限和数据运维，当前小型本地语料暂不需要。 |
| [sqlite-utils][sqlite-rc] 4.4 | 暴露 FTS 能力检测、更新和重建流程，SQLite FTS5 提供 BM25 与多种 tokenizer。 [sqlite-utils API][sqlite-api] · [SQLite FTS5][fts] | 文档快照先解决来源与一致性。FTS5 可做额外的词法对照，优先探测 Python 自带 SQLite 是否具备 FTS5。中日文分词质量单独评测，不能从 Unicode 支持推定。 |
| [FastEmbed][fast-rc] v0.10.0 | 通过 ONNX 在 Python 进程里生成向量，支持多种模型和语言。 [官方模型表][fast] | 仅评估可选的 CPU 本地编码器。先用 Fake 验证接口；选择真实模型前检查许可证、下载后占用、语言覆盖、模型 revision 与 wheel 支持。 |
| [Haystack][hay-rc] v3.6.0 | `DocumentJoiner` 支持 Reciprocal Rank Fusion（RRF），按排名融合两种来源。 [DocumentJoiner][hay] | 先比较简单、确定性的排名融合，避免把不同量纲的分数直接相加。当前无需引入编排框架。 |
| [ir_measures][ir-rc] v0.4.3 | 使用 qrels（每个查询对应的文档相关性标签）来计算 nDCG 与 Recall。 [评测接口][ir] | 固定一个有许可的中英小型语料，离线评测和人工复查按查询类别输出。工具仅用于开发评测。 |
| [zizmor][ziz-rc] v1.33.1 与 [OpenSSF Scorecard][scorecard] | 检查 GitHub Actions 引用、权限与工作流模式。 [zizmor 集成][ziz] · [Scorecard 检查项][scorechecks] | 先跑离线工作流静态检查，显式验证检查真的会在问题出现时失败。Scorecard 用作自查清单，避免仅追求徽章分数。 |
| [CycloneDX Python][cdx-rc] v9.0.2 与 [actions/attest][attest] | 从实际安装环境出具组件清单，并将工件摘要与构建身份关联。 [CycloneDX 用法][cdx] · [GitHub 验证命令][attest-doc] | 干净环境生成按平台、Python 和 extras 标注的运行依赖 SBOM，保留 SHA256 校验。对最终上传的 wheel 和 sdist 验证来源。 |
| [PyPA pypi-publish][pypi-action] | GitHub OIDC Trusted Publishing 可将发布绑定至指定仓库和工作流。 [PyPI Trusted Publishing][pypi] | 当安装需求和维护政策明确后单独评估 PyPI。保留 GitHub Release 作为现有分发入口。 |

当前对产品最有用的趋势有三条。小型项目可以先用本地嵌入和混合检索改善同义词召回，投入前用标注语料证明效果。OWASP 2026 把检索数据、向量和模型依赖纳入可信边界，先保留来源与访问控制，再考虑生成。GitHub 的 [workflow 依赖锁文件][action-lock]、[构建来源证明][attest-doc] 和 [不可变发布][immutable] 解决不同问题，分别管理运行的 Actions 代码、包如何构建、发布的资产能否被替换。固定完整 SHA 是可先落地的方案，锁文件可以在确认功能可用、有更新流程后增补。

下一步见[升级流程](ai-security-upgrade.md)和 [Luna 实施提示词](luna-upgrade-prompts.md)。

[baseline]: https://github.com/frankwyf/web_crawling/releases/tag/v0.2.0
[run]: https://github.com/frankwyf/web_crawling/actions/runs/39802487997
[session]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/core.py#L77-L92
[fetch]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/core.py#L152-L235
[redirect-test]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/tests/test_core_modes.py#L330-L404
[sync-queue]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/core.py#L348-L413
[async-queue]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/core.py#L439-L521
[cache]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/webui.py#L16-L43
[dashboard]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/webui.py#L369-L453
[app]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/webui.py#L485-L550
[search-api]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/webui.py#L661-L762
[storage]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/storage.py#L18-L56
[template]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/templates/search.html#L66-L75
[csv]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/webui.py#L202-L242
[ci]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/.github/workflows/ci.yml
[release]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/.github/workflows/release.yml
[metadata]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/pyproject.toml#L5-L40
[extract]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/core.py#L309-L330
[index]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/core.py#L575-L607
[benchmark]: https://github.com/frankwyf/web_crawling/blob/1c6491ec9730f2c59a7f076d2372b0b7b232b077/web_crawling/benchmark.py#L50-L106
[requests]: https://github.com/psf/requests/blob/v2.34.2/src/requests/sessions.py
[httpx]: https://www.python-httpx.org/environment_variables/
[python]: https://devguide.python.org/versions/
[owasp-injection]: https://genai.owasp.org/llm2026/llm012026-prompt-injection/
[owasp-vector]: https://genai.owasp.org/llm2026/llm092026-vector-and-embedding-weaknesses/
[owasp-agent]: https://genai.owasp.org/top-10-for-agentic-applications-2026/
[scrapy-rc]: https://github.com/scrapy/scrapy/releases/tag/2.20.0
[scrapy-size]: https://docs.scrapy.org/en/latest/topics/settings.html
[scrapy-rate]: https://docs.scrapy.org/en/latest/topics/autothrottle.html
[meili-rc]: https://github.com/meilisearch/meilisearch/releases/tag/v1.60.2
[meili]: https://github.com/meilisearch/documentation/blob/main/capabilities/hybrid_search/advanced/custom_hybrid_ranking.mdx
[sqlite-rc]: https://github.com/simonw/sqlite-utils/releases/tag/4.4
[sqlite-api]: https://sqlite-utils.datasette.io/en/stable/reference.html
[fts]: https://www.sqlite.org/fts5.html
[fast-rc]: https://github.com/qdrant/fastembed/releases/tag/v0.10.0
[fast]: https://qdrant.tech/documentation/embeddings/fastembed/
[hay-rc]: https://github.com/deepset-ai/haystack/releases/tag/v3.6.0
[hay]: https://docs.haystack.deepset.ai/docs/3.1/documentjoiner
[ir-rc]: https://github.com/terrierteam/ir_measures/releases/tag/v0.4.3
[ir]: https://github.com/terrierteam/ir_measures/blob/main/docs/getting-started.rst
[ziz-rc]: https://github.com/zizmorcore/zizmor/releases/tag/v1.33.1
[ziz]: https://github.com/zizmorcore/zizmor/blob/main/docs/integrations.md
[scorecard]: https://github.com/ossf/scorecard
[scorechecks]: https://github.com/ossf/scorecard/blob/main/docs/checks.md
[cdx-rc]: https://github.com/CycloneDX/cyclonedx-python/releases/tag/v9.0.2
[cdx]: https://github.com/CycloneDX/cyclonedx-python/blob/main/docs/usage.rst
[attest]: https://github.com/actions/attest
[attest-doc]: https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations
[immutable]: https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases
[action-lock]: https://docs.github.com/en/actions/concepts/security/workflow-dependency-lockfiles
[pypi-action]: https://github.com/pypa/gh-action-pypi-publish
[pypi]: https://docs.pypi.org/trusted-publishers/using-a-publisher/
