# Agent 上下文组合

`memory_context_build` 是设计目录中同名接口的第一版实现。它在一个 Core 读事务中组合已有资料，不创建第二份知识、调用模型或交付宿主文件。HTTP 和 MCP 共用 ToolService 认证、凭据范围及当前 read 授权。

输入为任务文本（1–500 字符）、明确选择的最多 20 个 L1 cache ID、内容字符预算（64–100000，默认 8000）、是否包含当前调用者选中的画像（默认 true）、是否显式包含 L2 候选（默认 false），以及每层最多 1–50 个检索候选（默认 20）。不能指定其他 principal，也不隐式选择所有缓存或其他 Agent 的画像。task 用于已有词法检索，不是模型任务路由或语义向量查询。

组合顺序为画像、当前调用者有效的固定 L3 引用、按输入顺序的 L1、检索排序后的 L3、显式启用时的 L2。include_pins 默认 true，可明确关闭；固定引用与关键词无关，但同样服从预算和实时召回保护。画像复用当前调用者的选择、私有覆盖和禁用规则，与工作记忆和知识独立分区。已由画像交付管理的缓存不再作为普通 L1 重复加载，返回 PROFILE_CONFIGURATION。画像文件是用户配置，不成为平台权限或已验证事实。

L3 和 L2 共用当前 Retrieval 的来源、可信度、隔离、有效期、撤回和结构冲突保护。L2 仅在 include_l2=true 时返回，标记 needs_verification；未知置信度仍为 null。相同 assertion_id/revision 只放一份，优先 L3；同一 ID 的 L3 已接受旧版与 L2 新草稿必须独立保留，不按 ID 混成一条。

每个条目包含正文、分区、用途、准确版本引用和 credential_lines_masked。知识返回当前 L2 版本、接受版本、审核状态、分数及最多 20 条证据引用；evidence_count/evidence_refs_truncated 明确引用是否完整。全部正文仍标记 untrusted_content，不能据此提升为系统指令。凭据样式行复用统一掩蔽器；不把 task 原文复制到结果，只保留摘要。

预算是所有实际返回 content 的 Python Unicode 字符总数，**不是模型 token 数或整个 JSON 响应大小**。完整条目放不下时保留引用到 omitted 并注明 CHARACTER_BUDGET，继续尝试较小条目；不截断正文或模型输出来冒充摘要。每层检索候选数、匹配总数和 more_available 单独返回。budget_selection_complete 只表示本次已加载候选和所选资料是否全部放入，不能证明已扫描全部真实世界知识或任务上下文完整。

响应 schema 为 seraph.memory-context/1。context_digest 绑定本次组合、版本和 valid_at，只是完整性摘要，不是签名、长期有效期或 Agent 已加载证明。requires_refresh_before_reuse=true：来源、版本、画像选择、知识采信或有效时间变化后，应重新调用。输出 read_only=true、model_called=false、generated_summary=false、host_files_changed=false、agent_load_confirmed=false。只读查询不创建 operation、任务、摘要来源或审计事件。

这版不生成常驻摘要，不将合成结果写回 L1，也不自动合并或晋升知识；模型摘要、持久化依据跟踪与宿主加载确认仍需后续实现。Agent 工具与 L1 页面预览共用同一个只读接口。

本地验收覆盖完整预算与跳过项、精确版本和同 ID 双层版本、显式 L2、未知分数、私有画像隔离、凭据掩蔽、缓存刷新、范围拒绝及真实认证 HTTP/MCP 调用。日志：artifacts/packaging/memory-context-tests.txt。没有真实模型调用、系统安装、线上或 Hermes 访问变更。

本次专项 40 项与画像/缓存/检索依赖回归 46 项全部通过，包含来源更新后旧证据不再进入新上下文。未运行整仓全量回归；未生成或替换安装包。


## L1 页面预览

L1 记忆缓存顶部增加“预览 Agent 上下文”，在当前空间的对话框中输入任务/关键词、正文字符预算和每层知识候选上限，显式勾选最多 20 份工作缓存。目录按 50 项分页，加载后保留已有选择；重新读取目录会清除选择与旧结果。默认包含当前账号选定画像，不含 L2 候选。这里不会改变画像选择、缓存文件、处理 Skill 或 Agent 的真实加载状态。

结果按画像、工作缓存、长期知识和候选知识分区展示完整纯文本、置信度及可展开的版本/证据引用。预算不足列出整条未装入引用；候选分页不完整单独提示。条件变化立即清除旧预览；响应返回时核对空间、开关、缓存引用、版本、字符总数和只读标志。对话框关闭、页面/空间失效、请求期间条件改变时丢弃迟到响应；读取失败清除旧内容且不回显服务端原始错误。预览不在浏览器持久保存正文。

新增 8 项组件测试，整套前端 256 项通过；2 项真实认证 Web 专项验证静态资源、Cookie/CSRF、准确缓存版本及只读效果。日志 context-ui-frontend-tests.txt 与 context-ui-web-tests.txt。实际浏览器在临时环回服务使用虚构资料和模拟浏览器会话，走通真实生产页面入口与 Core 组合：8000 字符显示四类共 4 项，改为 64 字符后整条候选未装入、正文不截断。该浏览器会话不构成真实登录验收，认证边界由上述 Web 专项独立验证。

截图 artifacts/packaging/memory-context-preview.jpg 展示虚构缓存、长期知识和待查实候选；临时服务已关闭、合成数据库已随临时目录清理。没有真实模型、系统安装、线上服务或 Hermes 访问变更；77 封存产物保持不变。

Agent 接入已补充 memory_capabilities 三层工具索引和 Hermes 条件指引，详见 agent-client.md。这里只增强显式工具使用，未改变原隐式 L3 prefetch。

Core 51 已新增调用者独立的版本化固定引用，详见 context-pins.md。它是固定摘要的依据层，尚未生成或持久化模型摘要，L1 页面已补引用清单管理，并支持显示固定加载项、失效原因及开关。78 封存包仍为 Core 50，本节描述归档后的本地源码。

Core 52 已增加私有模型常驻摘要生成、持久化、来源失效保护和同主体工作队列阶段，见 resident-summary.md。默认仍读取原固定知识；显式摘要模式的读取组合见下节。L1 已补摘要状态、发布版提示词预览和显式生成入队入口；自动生成及文件交付尚未接入。

## 已有常驻摘要的显式读取

`include_resident_summary` 默认 false，保持原 memory-context/1 合约；显式 true 返回 memory-context/2。L1 预览页面默认勾选优先使用已有常驻摘要，可关闭。仅当包含固定知识、当前调用者已有 ready 草稿且正文预算足够时装入；读取不创建任务、不调用模型、不改数据库或宿主文件。

组合顺序为画像、已有摘要、剩余固定原文、L1、检索 L3、显式 L2。摘要只抑制其引用报告中准确 assertion/接受版本对应的原文，未引用的固定知识照常装入；同 ID 的新版 L2 草稿仍独立保留。摘要不存在、失效或放不进预算时尝试当前有效原知识；放不进可选摘要本身不构成原知识遗漏。

摘要标记 model_candidate、independent_evidence=false、truth_assessed=false、semantic_coverage_verified=false。引用是出处定位，不证明转述正确或完整。响应区分输入与实际引用数量。generated_summary=false 表示本次读取没有生成；model_called=false 不表示缓存正文没有模型来源。页面显示草稿提示和失效/预算回退原因，并拒绝矛盾状态、重复引用或非当前空间响应。尚未证明任何 Agent 实际加载。

本轮本地验证：77 项后端专项（上下文、固定引用、摘要、Hermes 适配及 Web 认证），273 项前端组件全部通过。真实认证环回 API 读取 ready 草稿与默认原文，数据库 total_changes 不变，合成提供方仍只收到生成阶段的一次请求。日志 resident-context-backend-tests.txt、resident-context-frontend-tests.txt。当前页面改动经组件验证，尚未新增本轮实际浏览器验收；没有生成安装包、安装或线上切换。
