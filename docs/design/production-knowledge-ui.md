# 原型 L2/L3 交互接入持久化平台

正式网页沿用现有账号、会话、空间和实体/断言 ID；恢复独立的 L2 记忆数据库、
L3 知识图谱导航。不会把演示数据或浏览器内存模型发布为生产知识。

## L2：处理过程

knowledge_list 按当前断言版本分页、类型、处理状态、关键词和最低置信度筛选；
审计视图保留候选、隔离和已拒绝项，不能代替 Agent 召回。未知置信度为 null。
详情读取完整知识、来源预览、修订历史及独立的 L3 接受版本。凭据规则命中的内容
默认隐藏，修订接口禁止把隐藏占位文本保存回知识。

反馈调用已有 knowledge_feedback。人工评估调用 knowledge_assess，必须选择当前
版本的附带证据并填写依据，不把反馈或模型自评当作置信度提升。
knowledge_edit(L2) 在同一事务中归档用户提供的修订依据并修订原断言；不覆盖
既有 L3 接受版，也不创建同名实体。撞上既有身份键时整个事务回滚。
knowledge_promote 复用完整晋升策略，不放宽来源、身份、置信度或迁移隔离要求。

## L3：实体、关系及直接编辑

knowledge_graph 中正式 L3 关系必须通过当前检索保护。可选择同时展示 L2 候选
关系，虚线和状态明确区分；展示不构成接受。接受版比当前 L2 旧时，两版保留
独立的边引用，禁止把 L2 草稿静默覆盖到 L3。
knowledge_edit(L3) 仅用于当前已接受版本，在事务中写入修订依据、更新原断言并
更新接受版，保留全部历史。迁移隔离项必须先走已有审核流程。
graph_entity_edit 原子修改既有实体名称、类型、说明和标签，身份与关系端点不变；
类型变化仍受核心对 accepted 知识的 accept 权限限制。

## 共享原型图谱实现

原型与正式网页共用 prototype/shared 下的 graph-view、graph-scope、tag-regions、
layout-storage 模块。web_assets 通过仓库内相对符号链接复用，打包时安装相同字节的
普通资源文件；原型根目录内的导出路径仍可由原来的本地静态服务器加载。
prototype 对应入口只保留导出包装，合成演示留在原型中，
不安装到生产网页。原型与生产导航的 81 项 Node 测试同样覆盖这些共享模块。

节点/连线编辑、关系类型文字、自动/手动排布、平移缩放、类型/标签/关系筛选、
关系边界、分页、当前页/筛选范围全选、类型聚合总览都使用同一套图谱代码。
标签区域支持浅色叠加、显示隐藏、拖动和改变大小，多标签节点受交集约束。
无法满足约束时保留原布局并提示，不通过移动偷偷修改标签归属。

## 标签和布局的持久化

- graph_tags_get/set：platform.entity-tags/1，外部键为既有实体 ID；标签 NFKC、
  casefold 规范化并去重，多对多归属独立于布局。实体类型以派生标签“类型:…”
  用于分组，不反向创建显式标签或修改实体类型。
- graph_view_get/set：platform.graph-view/1，外部键为现有 principal ID；按空间
  及用户保存区域显示状态、圆心、半径、节点位置和视图。版本冲突不覆盖另一个
  浏览器。布局自动保存，不需要把记忆正文写入 localStorage。
- 两类元数据复用核心版本化 sources、事务和 operation_id；不修改 Schema 30，
  不创建另一套知识图谱。generic source_record 不能绕过专用验证器。
- 元数据和其归档/来源链被标记为非知识证据，不能提取、向量化或晋升；也不会
  使 Trilium 的知识 CAS 水位失效。旧的知识来源和同步基线语义不变。

图谱投影上限为 10000 个实体、20000 个断言，超过时明确报告 truncated；
每页只排布有限关系，聚合总览基于已加载范围，而不是伪称完整的 Trilium 超链接地图。
布局引用必须是已授权空间的既有实体，支持版本核对和幂等重放。

快速切换页面时，已失效的 L2、图谱和布局响应会被丢弃，不能覆盖当前页面。
登录退出同样使之前的页面加载失效，避免旧的异步结果重新填充已清空的视图。

## 2026-11-30：L1 与处理 Skill 工作台上线

通过 pacman 将 soul 从 0.3.0-22 升级到 0.3.0-24，Schema 保持 30。
包构建通过 811 项 Python（10 项可选环境跳过）、18 项 Trilium Node 和
83 项原型/正式页面 Node 测试；目标机解包隔离验收 230 项，零失败/错误/跳过，
并完成安装后的合成运行验收。实际模型压缩质量不在本次验收范围内。

原有浏览器登录无需重新认证。实际页面读到 MEMORY.md 2130 字符、USER.md
1320 字符完整正文，全文无高度截断；编辑器、历史、版本选择及两份内置模板
正常。仅打开页面没有产生配置绑定、草稿或发布版本。保留现有容量 2200/1375、
阈值 100%、自动压缩开关及全部正文。手动摘要/编辑/发布写路径只使用合成数据
测试，不拿真实记忆做 UI 写入验收。

平台 API 切换约 1.68 秒；Hermes 网关与面板进程未重启，已有权限、实体、断言、
756 项隔离、33 份配置文档及 483 份 Trilium 映射保留。使用既有 Hermes 身份
真实调用 memory_search(L2,poto,limit=3)，返回 3 项。六个相关服务正常，数据库
完整性/外键、pacman 文件核对、etckeeper 和 chezmoi 状态通过；目标临时隔离目录
已删除，收据保存在既有 migration/upgrade24 目录，没有新增云端对象或凭据。

后续仍包括多套用户画像、设置入口的模型/策略编辑、插件注入界面、Git 技能管理
及更完整的图谱同步管理。整体原型实现目标继续进行，不将本次 L1 上线当作全部完成。

## 2026-12-02：未连线实体浏览（仅本地源码）

后端knowledge_graph原本已返回已授权空间的全部实体，前端GraphWorkspace却再次只保留关系两端，导致无连线实体无法显示、搜索或编辑。现复用同一原生节点ID，增加关系与未连线对象/仅关系中/仅未连线三种显示方式；不创建第二套实体或虚构关系。未连线仅指当前载入的关系投影，关闭候选关系、投影截断等都可能影响判断，不据此宣称实体在整个历史中无任何关系。

关系项目和未连线对象共用25/50/100分页预算；只对当前页节点排布，一万条独立对象模型默认仅绘制25个节点。范围全选跨分页，当前页全选包含独立实体，原型自动排布也清理当前页独立实体的手动坐标。类型/标签/文本可筛选；“仅未连线”模式禁用关系类型和关系边界条件，其他模式指定关系类型时不额外混入未连线对象。类型聚合总览可包含无边对象组，不增加假边。

网页适配器仅传入knowledge_graph已授权节点。原型graphEntities按当前Agent可见事实/笔记引用（含entityId）或实体显式范围提供节点，未指明范围且没有可见来源的独立实体不推断为公共；原型跨不可见范围的整体编辑保护保留。布局继续复用原平台/浏览器保存协议，独立实体可在新读取连接恢复位置。原生API已有entity_get、graph_entity_edit和graph_view_get/set，本轮不新增业务端点或修改权限。

验证：357项Node全部通过（新增8项图谱覆盖），原生知识视图及认证网页HTTP共22项通过，日志位于artifacts/retrieval-capacity/graph-unlinked-final-all-js.txt、graph-unlinked-native-verified.txt。覆盖对象搜索、分页边界、一万节点前端预算、全选、无边总览、私有/未知范围排除、笔记所有权及现有实体编辑/历史/旧版冲突；原生HTTP核实无边节点可读/编辑、外空间实体被拒绝、保存布局后重读，修改不产生断言。首轮Python测试追加在main入口之后导致缩进错误，后修正测试位置；另一个HTTP测试起初错预期404，已按现有400+NOT_FOUND协议检查，未改拒绝行为；原日志保留。

浏览器只操作临时环回静态原型与合成演示资料：切到仅未连线，打开twikoo-media编辑、保存名称及标签并见到回显；补齐原型按钮后再次核实“全选当前画面”显示已选2对象。已保存graph-unlinked-browser.jpg，截图展示第一次编辑回显；第二次选择验证截图捕获失败，选择数依据已观察到的AX状态，不把已有截图冒充第二次全选截图。两次临时监听均已关闭，既有线上标签页未操作。

本轮未部署/安装/打包/推送、未改线上/Hermes或调用模型。前端一万节点模型测试不是大规模后端HTTP性能验收；knowledge_graph的原10000节点/20000断言投影上限和truncated语义保持，整体检索容量目标仍未通过。

## 2026-12-02：实体编辑的异步窗口绑定（仅本地源码）

新增延迟响应回归先复现五类实际问题：较早entity_get或graph_tags_get可覆盖后开的实体编辑框；关闭或切页后旧读取仍打开可编辑表单；已关闭但仍保留DOM的表单可再次提交；旧保存成功响应会重新载入图谱并影响新编辑框。原失败日志entity-editor-race-before.txt保留。

实体点击后立即打开只读加载窗口，读取实体及标签的每次await后重查页面代际、读取序号、弹窗是否仍打开及窗口内容所有权。只有两个返回值均绑定请求实体、实体记录是准确当前整数修订、标签修订及数组格式正确时，才创建可保存表单。读取失败显示固定提示，不展示上游异常正文。通用知识弹窗提交还要求仍打开；deactivate只关闭此控制器拥有的弹窗，不关闭其他视图替换后的窗口。

保存前后再次校验窗口；请求沿用同一operation_id及两个读取修订，不因重复提交产生第二次写入。保存响应实体/标签身份和版本不匹配则保持未确认，不刷新或显示成功；旧响应也不能刷新、关闭或使新编辑框失效。已经发出的服务端写入不因关闭窗口而撤销，本改动不声称取消已提交操作；版本和权限仍由原生API检查。图谱刷新返回是否仍有效，只有原窗口及读取序号仍匹配才提示成功。

10项新增竞态/身份/提交/窗口所有权回归，以及全部367项Node测试通过；日志entity-editor-race-verified-js.txt。原生知识视图和真实认证HTTP实体编辑返回契约20项通过，核实entity.revision==current_revision及标签entity_id/整数修订（entity-editor-native-contract.txt）。第一次全Node回归有三项在未创建弹窗的无DOM场景触发deactivate访问document，已改为仅在确实拥有弹窗时访问，原日志保留，未删除旧测试。此轮DOM行为由实际createKnowledgeUI事件处理器配合可控延迟响应验收，没有将DOM测试称为在线浏览器或生产验证。

没有修改后端业务语义、线上服务/Hermes、权限/凭据、包或Trilium；未推送/安装/部署或调用模型。L2/L3其他操作仍需各自验收，整体实现与容量目标未完成。

## 2026-12-02：关系/L2-L3 知识编辑的窗口及版本绑定（仅本地源码）

继续对实际createKnowledgeUI连线点击及L2修正按钮注入可控延迟，六项原始回归均失败：旧详情覆盖新窗口、关闭/离开后重新打开、错知识ID可进入以请求ID保存的表单、历史/隔离项只有按钮禁用而提交处理器仍可执行、旧保存响应刷新新窗口，以及旧实体目录覆盖新目录。原日志relation-editor-race-before.txt保留。

editKnowledge现在先打开只读加载窗口，详情和实体目录每次await后按页面代际、读取序号、仍打开的弹窗和所属内容检查。知识ID、选定修订、当前修订、审核修订及保护/隔离标记必须匹配；L3还要求当前接受版与所编辑当前知识版一致。历史/受保护/停止使用/迁移隔离项只呈现说明，不创建可提交编辑表单。L2未接受候选仍允许按接受修订0编辑，不借此晋升。实体目录只在仍属于当前窗口时应用，缺失关系端点或目录格式不符时停留只读，不将选择默认为其他对象或创建替代实体。

保存沿用原知识ID、当前断言与接受修订、同一operation_id，重复在途提交不新增请求。回执必须匹配知识ID、L2/L3层级和准确下一断言修订；无法核实的回执不刷新或提示成功。过期保存和刷新结果不能关闭、刷新或使新编辑框失效。新增公共内部刷新收尾用于实体及关系：已确认保存后若视图读取失败，明确提示“修改已保存，视图刷新失败”，不把刷新失败说成保存失败、不自动重发写入，也不把上游错误正文带到提示中。已经发出的写入不因关闭弹窗撤销，后端CAS与权限语义保持。

新增15项关系编辑回归与1项实体刷新回归，全部383项Node通过（relation-editor-final-verified-js.txt）。覆盖旧详情/目录/保存/刷新时序、关闭及切页、错身份/修订/审核/接受状态、缺端点、隔离/历史只读、回执错层/错修订、在途提交合并、L2未接受候选、typed property保留，以及确认保存和刷新失败的区分。实际认证HTTP加原生知识视图21项通过（relation-editor-native-contract.txt）：L2修订产生第2版但原L3第1版保留；未对齐的L3操作返回REVISION_CONFLICT且不新增依据来源；接受当前版后L3修订得到同一ID第3版并保留历史，实体和断言数量不膨胀。客户端所依赖的保护标记、审核与接受版本字段来自同一原生契约。

此轮仅本地源码/DOM事件回归和合成HTTP验收，没有在线浏览器或生产写入验证；没有后端业务/权限/凭据/Schema变化、打包/部署/推送、线上/Hermes或模型调用。其他L2处理入口仍需独立验收，整体实现与检索容量目标继续未完成。

### L2 feedback and assessment window safety

Feedback and assessment now open a read-only loading window immediately. Detail and save results are bound to the initiating page generation, detail request and actual dialog form. Closing, leaving or opening another record prevents an older response from replacing or refreshing the new window. Latest assertion identity and revision plus the native review identity/revision are checked before editing; returned save receipts are checked before reporting success.

Assessment sends the displayed assertion revision, global review CAS revision and only explicitly checked current evidence references. Blank/nonfinite/out-of-range scores and empty reasons cannot submit. Source updates remain protected by native transactional revision checks. Feedback remains available for protected content without displaying its raw body; this does not grant assessment or promotion privileges. Assessment acknowledgements permit policy-derived status and additional review revisions and no longer falsely promise that L3 cannot change: automatic promotion still follows existing native policy and evidence gates.

Validation: `node --test prototype/*.test.mjs` passed 392 tests, including nine new real-handler race/identity/evidence/receipt cases. `test_knowledge_review`, `test_promotion` and the authenticated HTTP feedback/assessment contract test passed 30 tests. Logs: `artifacts/retrieval-capacity/review-editor-js.txt` and `review-editor-native-verified.txt`. An initial HTTP assertion incorrectly compared the detail-only audit metadata with the smaller assessment receipt; it was corrected to compare the receipt fields and rerun. No production service, model, credentials or permissions were changed. Capacity acceptance remains outstanding.

### Promotion dialog version and lifecycle guards

The L2→L3 promotion flow now uses the shared editable form submission guard rather than a free-standing async button. Loading, check and write results are scoped to the owning page/request/dialog. Closing or switching records prevents old results from reopening or closing another window; pending repeated submissions share one operation and cannot launch a second write. The knowledge identity/current version, protection flags, acceptance revision and promotion report are validated before offering confirmation. The native write still pins both assertion and acceptance revisions and rechecks current policy/evidence transactionally.

Receipts distinguish accepted, unchanged, blocked, disabled, manual hold and disputed outcomes; only a matching accepted receipt can claim a new promotion. Unchanged must also report a ready current version. Changed conditions are not rendered as successful promotion. Existing localized rejection reasons remain available. None of these UI guards relax native review, independent evidence or permission requirements.

Validation: 399 frontend tests passed, including seven new promotion race/closed-window/identity/duplicate-submit/receipt/policy-change cases. Forty relevant native tests passed (`test_knowledge_views`, `test_promotion`, authenticated promotion HTTP contract). The new HTTP test verifies blocked promotion leaves no acceptance and stale acceptance CAS cannot overwrite a later manual decision. Evidence logs: `artifacts/retrieval-capacity/promotion-editor-js.txt` and `promotion-editor-native.txt`. Local synthetic data only; no deployment or Hermes changes. This does not complete the overall platform or capacity acceptance.

### Withdrawal preview and receipt identity

Withdrawal now opens its read-only loading dialog before requesting the impact preview and binds the result to the current page, request and owning form. A closed preview cannot reopen and an older preview cannot replace a later dialog. Successful completion refreshes only its own window via the common guarded refresh path.

The existing immutable withdrawal session validates the native preview schema, assertion identity, revision bounds, digest and preservation flags, as well as the impact counters used by the confirmation screen. A write is acknowledged only when the receipt identifies the same knowledge and target version with the next acceptance revision and retracted status; the separately returned current state must have matching identity and a nondecreasing version. Replays can legitimately return a later restored current state and are not misrepresented as current withdrawal. Malformed replies remain uncertain and explicit retries reuse the original operation and reason; there is no automatic retry.

Validation: 402 frontend tests passed. Thirteen lifecycle and authenticated HTTP tests passed, including the native receipt fields, exact replay, scope/version fences, history preservation and task invalidation. Logs: `artifacts/retrieval-capacity/withdrawal-window-js.txt`, `withdrawal-window-native.txt`. No production deployment, provider call, credential or permission change; Hermes unchanged. Overall implementation and retrieval capacity acceptance remain incomplete.

### Current source full regression after dialog guards

At source commit af036dd, the complete offline Python discovery ran 2051 tests in 467.666 seconds: 2038 passed, 13 explicitly optional host tests skipped, no failures or errors. The skip identities and reasons were compared against the previous full-regression receipt and match exactly: verified Caddy binary, explicit Hermes checkout and opt-in Trilium installed/editor runtimes remain unverified in this run. No previously executed test was disabled to obtain this result. All prototype and Trilium local JavaScript handler tests ran together: 420 passed, zero skipped or failed.

New evidence: `artifacts/retrieval-capacity/current-ui-full-regression.txt`, `current-ui-full-js.txt`, and `current-ui-regression-receipt.json` (source commit, log SHA-256 and exact skip list). An initial receipt parser duplicated each method name already included in Python's parenthesized test ID; the comparison rejected it before writing a receipt. It was corrected to use the complete parenthesized ID, then revalidated against all 13 existing skips. Source files did not change during the test run. This verifies offline compatibility of the current source, not installed package compatibility, production behavior, model quality or capacity. The latest sealed package remains older than these source changes. No package installation, remote mutation, actual provider call or Hermes change occurred.

### Package cold-source test repair (candidate build still pending)

The first new candidate source archive (release 86) failed makepkg check: the archive omitted `scripts/benchmark_http_retrieval.py`, HTTP benchmark tests assumed an existing artifacts directory, and the lexical benchmark did not create its scratch directory. All seven reported failures/errors are preserved in `artifacts/packaging/logs/build-86.txt`. Release 87 then exposed another undeclared dependency in a cold archive: the lexical protocol test tried to archive a Git baseline from a nested source directory. Its failed cold-run log is `benchmark-cold-source-tests.txt`; this archive was also preserved.

The explicit source whitelist now includes the HTTP benchmark script. Benchmark tests create their own scratch parents, and the lexical CLI supports an explicit `--baseline current-source` protocol-check mode that copies only platform Python/SQL sources and records their hashes. That mode records null Git commit/dirty metadata and identifies itself as current-source, never claiming a Git-version performance comparison. The normal Git baseline mode remains available and passed a separate 10-row smoke check.

Thirteen relevant tests passed in the worktree and again from release 88's pristine archive with no artifact directories and Git ancestor discovery disabled (`GIT_CEILING_DIRECTORIES`): `benchmark-self-contained-verified.txt`, `benchmark-cold-source-verified.txt`. No test was removed or skipped to fix the cold run. Release 88 complete makepkg check is running at the time of this note; no completed package, unpacked-runtime pass or upgrade result is claimed here. Source archives 86 and 87 and their failed evidence are not overwritten. No installation or production change occurred.

### Release 88 local package acceptance completed

The existing makepkg process completed successfully and produced `artifacts/packaging/packages/seraph-memory-0.3.0-88-any.pkg.tar.zst` (SHA-256 `1655eefb25eab6ce81d5826b18253da83b0300696894841942abf4ff3d2814eb`). Its sealed source test run finished with 2051 Python tests, 2038 passed and the same 13 optional-host skips; 402 frontend and 18 Trilium local JavaScript tests passed. No test was dropped following the release 86/87 cold-source failures. Those source archives/logs remain intact.

The package archive verifier passed metadata, installed source/asset/checked-bytecode hashes, actual extracted imports, CLI/schema checks, migration import/reconcile/rollback and repeat-operation checks. An additional 107 extracted-package tests passed without skips, verifying origins of 98 loaded platform modules; these include knowledge UI API contracts, review, lifecycle, promotion, authenticated web requests, execution admission and privacy classification. Eleven existing local Hermes/Trilium host tests also passed without skips and loaded package modules; this is the existing local host, not a fresh soul capture, and it does not replace every optional full-suite host test.

Synthetic actual-archive upgrade from release 85 to 88 remained on Schema 60 and preserved 162 tables, original data/grants, legacy integer IDs and entity identity/history. Queued work, new updates/removals, reopen, foreign keys and same-schema old-package compatibility passed. The original database and both archives remained unchanged. No pacman installation, soul connection, production data/model call, access or permission change occurred.

Evidence and log hashes are collected in `artifacts/packaging/package88-acceptance.json`. The archive was sealed with release/test repairs present as uncommitted changes on base 37eda3c; those repairs were subsequently committed as 237efff. The manifest explicitly records the dirty-at-seal state and hashes every included file; it must not be described as a clean-commit build. Overall platform implementation, target-host deployment and retrieval capacity acceptance remain unfinished.

### Bounded result-digest batching (local source after release 88)

Canonical result hashing previously invoked JSON encoding once per result. It now encodes batches of at most 64 records, stripping only each batch's outer array delimiters and inserting the same canonical commas. Sorted keys, UTF-8, separators, finite-number rejection, full record membership and cursor digest bytes are unchanged. This bounds additional serialization to a batch rather than the complete result set; a single large record can still be large. No authorization, evidence, privacy, revision or source gate was removed, and no cross-request cache was added.

Forty-six retrieval/index/benchmark protocol tests passed. New checks compare exact canonical JSON SHA-256 across empty, 63/64/65, 127/128/129 and 10000-record boundaries and one-shot iterators, including nested/escaped/Unicode content and invalid numbers after batch boundaries. Existing large-record and cursor checks remain.

A local same-database, separate-process Git-baseline comparison against fa9de54 with 10000 assertions/entities, 100 facts per source and seven repeats measured L2 broad median 366.907→340.615 ms and selective 94.895→92.200 ms. Complete response/cursor digests matched; result totals remained 10000 and 1, evidence queries 79 and 1, and read writes stayed zero. This is a fixed-order warm local sample, not an isolated production performance guarantee (`batched-digest-direct-10000.json`).

Actual authenticated loopback HTTP with 10000 assertions/entities, ten readers, one native execution slot, candidate index and one measured broad-query round returned nine 200s and one SERVER_BUSY 503; warmup failures zero. Successful sample p95 was 5096.526 ms. The CLI correctly returned 1 and preserved the failure report; full database inventory was unchanged and read writes zero (`batched-digest-http-10000.json`). This differs in case/round count from older HTTP measurements and is not a controlled before/after comparison. Capacity acceptance remains failed; the improvement does not resolve broad-query concurrency. Release 88 was not modified or resealed; these later sources are not packaged or deployed. Hermes unchanged.

### Broad-query current-source profile: source checks are not the bottleneck

Captured a single-process cProfile around one native L2 broad read of a synthetic 10000-assertion/10000-entity database with 100 facts per source. The current-source comparison runs the same source in two isolated interpreters; it is a diagnostic, not a before/after performance claim. `artifacts/retrieval-capacity/broad-profile-captured.txt` retains both profiles, and `broad-profile-captured.json` retains read digests/counters. The first diagnostic sent profile output to child stderr which the existing successful-child runner discards (`broad-profile-current.*`); it contains only normal benchmark results and must not be cited as a captured profile. The corrected wrapper captured child stderr without changing production source.

The first profiled read took 593 ms under instrumentation: eligibility 497 ms cumulative, credential gate 83 ms, JSON loads 80 ms, lazy evidence accessor 79 ms, result digest 64 ms, candidate iteration 45 ms, normalization 25 ms, entity names 13 ms. Timings are nested and must not be summed; profiler overhead makes these unsuitable for the 300 ms gate. Only 100 `_source_eligible` calls occurred (13 ms cumulative), confirming the existing transaction-local shared-source cache prevents 10000 duplicate source checks. SQL execution itself was about 8 ms, while cursor fetch and result assembly account for separate costs.

A marker prefilter microprobe compared the existing generator with explicit boolean checks and a combined regex on 10000 synthetic strings: medians about 4.58, 2.65 and 7.71 ms. The approximately 2 ms potential improvement does not justify changing security-sensitive classifier code in this step; no classifier modification was made. This is a rejected optimization, not an implementation or acceptance result.

The next broad-read design must address full eligible-result scanning/assembly and exact full-set cursor hashing, with the canonical native path retained for differential verification. Faster source validation alone cannot meet the measured gap. Any reusable read projection must explicitly bind scope, current authorization and snapshot revision, time validity, source withdrawal/review/acceptance/identity/policy changes; a last-query cache or silently truncated result set is insufficient. Capacity acceptance remains failed and production/Hermes unchanged.

### Result projection prerequisite: temporal eligibility is independent of DB revision

Added native retrieval regressions proving that an outbox watermark, total_changes and even an unchanged managed transaction token cannot alone certify reusable eligible results. A single read-only SQLite snapshot sees the same scheduled assertion transition 0→1→0 at valid_from/valid_until, with the same watermark and no writes. Another case expires a result exactly at a fractional-second deadline and verifies an existing cursor is rejected as CURSOR_STALE despite no database mutation. A clock-rewind case rechecks a previously active assertion and excludes it before its start. All 23 retrieval tests passed (`artifacts/retrieval-capacity/projection-time-boundaries.txt`). No production cache is enabled.

Consequences for the proposed broad-query projection:

- Keep the canonical path available and compare exact page bytes, totals and existing full-result cursor digests; candidate truncation or weaker evidence gates are not acceptable substitutes.
- A projection certificate needs an atomic snapshot identity covering all relevant native writes, not only the currently filtered outbox watermark. Authentication and live delegation/grants must still be checked on every read. A connection-local data_version observation alone is not yet established as a cross-connection snapshot certificate and must not be assumed to be one.
- The temporal certificate must bind the time used for evaluation and the earliest future validity transition among all matching candidates, including currently excluded not-yet-valid records. Reuse requires `evaluated_at <= now < next_transition`; a backwards clock step invalidates it. Fractional seconds and exact inclusive/exclusive boundary behavior must match canonical retrieval. A short fixed TTL is insufficient.
- Revocation/source withdrawal, review, acceptance, entity identity, migration quarantine and policy changes need explicit mutation coverage. No cross-request result memo should be wired into the existing pool until these invalidation tests and exact differential checks pass.

A decoder microprobe also measured only about 1.85 ms savings across 10000 synthetic JSON bodies by bypassing json.loads wrappers; it was not implemented, since it does not address the measured full-scan/concurrency gap. This step adds the temporal acceptance contract, not a performance improvement. Overall capacity remains failed and the candidate package remains release 88, unchanged; current test additions are local source only.

### Temporal eligibility component implemented (no cross-request reuse)

Canonical retrieval now delegates its existing time check to `TemporalEligibility` in `seraph_platform/retrieval_time.py`. One instance captures the evaluation time per eligibility scan. `observe(body)` preserves inclusive valid_from and exclusive valid_until behavior and tracks the earliest observed future transition, including a currently excluded scheduled candidate. `time_unchanged(timestamp)` rejects backwards clock movement, exact deadline arrival and invalid timestamps. It is explicitly only the temporal portion of a potential certificate: it does not certify authorization, policy, evidence or database state. The currently accumulated boundary is not yet published as a complete reusable-result certificate or used to serve cached responses; observation coverage must be widened and paired with atomic mutation coverage before doing so.

This replaces the old inline generator condition without changing the scope, source, privacy, review or promotion gates. The helper retains the old short-circuit behavior for future valid_from. Four direct tests include 2000 deterministic randomized differential cases, microsecond and timezone boundaries, no-expiry records, nonmutation and clock reversal. Sixty-eight retrieval/time/index/promotion tests passed, followed by 21 read-pool and actual loopback HTTP benchmark tests. Logs: `artifacts/retrieval-capacity/temporal-eligibility-component.txt`, `temporal-eligibility-read-runtime.txt`.

This is a fast-path prerequisite, not a measured speed improvement or cross-request cache. There is no schema change, installation, provider call or production/Hermes change. Package 88 remains immutable and does not include this later source component. The next required part is a complete snapshot/mutation certificate and differential reusable-result path; capacity acceptance remains failed.

### Native read-connection DB version observation implemented

Inspection confirmed `PlatformStore.set_grants` commits permission changes without an outbox event. Consequently even a global outbox maximum is not a complete result-reuse certificate. SQLite's official [data_version documentation](https://www.sqlite.org/pragma.html#pragma_data_version) states that external commits change the value observed by the same connection, but local commits do not and values from different connections cannot be compared. Its [isolation documentation](https://www.sqlite.org/isolation.html) describes committed-state visibility and WAL read snapshots. These constraints guide the new primitive, rather than treating data_version as a database-global generation.

`ReaderDatabaseVersion.capture` is restricted to native mode=ro readers inside a managed read-only transaction with query_only on, read_uncommitted off and only the main database attached. It verifies the existing file/schema identity (anchoring the read snapshot) before recording data_version, connection/store identity, transaction token, thread and local total_changes. Only an active current observation can compare a prior observation from the exact same store/connection. A closed transaction's observation cannot itself certify a current operation. The connection may be safely reborrowed on another thread, but another connection's numerically equal version is never sufficient. This does not authorize any operation or certify time/query/result ownership.

Nine new native tests exercise stable reborrowing, no-outbox grant revocation and fresh authorization rejection, external commit during an anchored snapshot, commit between anchor and observation, external rollback, cross-connection rejection, writer/unmanaged/weakened-isolation rejection, thread reborrowing and a separate process's native grant commit. Along with existing read-pool and temporal tests, 26 tests passed (`artifacts/retrieval-capacity/reader-version-verified.txt`). The earlier seven-test primitive plus related suites passed 24 tests before cross-thread/process cases were added; original log retained.

No cache or service opt-in is wired yet. The next step must bind a bounded immutable result projection to current authorization, exact query, this connection-local revision observation and complete temporal coverage, with canonical differential tests. This is not a proof of L3 temporal dependency coverage, target-host portability or capacity. No schema change, installation, external credentials, provider call, production or Hermes change. Package 88 remains unchanged.

### Opt-in native L2 result projection implemented and exercised

`Retrieval(result_projection=True)` now supports full-result immutable L2 projections on native mode=ro readers only. The trusted `ToolService(l2_result_projection=True, read_connections=...)` constructor propagates the opt-in when creating pooled reader services, before binding tool handlers. Defaults stay false, no CLI switch or Agent tool argument enables it, writer-only hosts reject it, and L3 continues through the canonical path. This currently accelerates the bound `memory_search` path; it does not claim coverage of every context/hybrid/knowledge-list API.

Each read still checks current tool credentials, live delegation and native scope authorization before projection access. A key binds principal and the existing scope/query/layer/limit/confidence digest. Reuse requires the current active connection-local DB observation to match the prior one and the complete L2 scan's temporal interval to remain unchanged. Any committed main-DB mutation invalidates the connection's projections, including grant changes without outbox events. The canonical scan observes time boundaries for matching L2 candidates before source filtering, including not-yet-valid records. Existing watermark and full-result digest checks continue to validate cursors. L3 structural dependency time coverage is deliberately not inferred from this L2 implementation.

Cold reads retain every native eligibility gate, sorting, full-set digest and total. Projections store independently encoded immutable record bytes plus that exact result digest; hits decode only the requested page. Caller mutation cannot alter retained bodies/evidence. The LRU allows four entries and an 8 MiB accounted byte budget per reader (serialized buffers, per-record references and a metadata allowance; not a whole-process RSS guarantee). An oversized result is not truncated or partially served: the native response is returned and not cached. No projection is persisted to the DB. Statistics expose only counts and accounted size to the trusted host.

Validation: 73 targeted projection/retrieval/connection/time/read-pool/HTTP tests passed; 56 additional service/client/MCP/execution/index-host tests passed. Cases include cold/warm and every cursor page equality, identity/query/scope separation, mutated responses, source updates, source trust retraction, review holds, knowledge retraction, no-event grants (denied and still-authorized callers), time transitions/rewind, malformed cursor digest, byte/LRU fallback, L3 bypass, host-switch rejection and actual HTTP token expiry before cache access. Evidence: `l2-projection-final-verified.txt`, `l2-projection-service-regression.txt`.

The first synthetic HTTP harness replaced `service.retrieval` after ToolService had bound `memory_search` to the original instance. Diagnostic counters were all zero, proving that replacement never exercised projections. Its 2273.845 ms p95 in `l2-projection-http-10000.json` is not a projection performance measurement; `l2-projection-http-diagnostic.json` records the zero counters. Both files are preserved. A native constructor opt-in and bound-tool HTTP regression corrected this, rather than altering handlers after initialization.

Corrected actual authenticated loopback run (`l2-projection-native-http-10000.json`): 10000 assertions/entities, ten readers, one native execution slot, candidate index, three rounds; all 30 timed requests matched canonical full responses/cursors, no errors or warmup failures. Median 9.528 ms, successful sample p95 16.369 ms. Counters recorded one initial miss and 39 hits (nine remaining warmups plus all 30 measured reads), one projection accounting for 5898295 bytes, no oversize/version/time invalidation during this read-only run. Full DB inventory unchanged and read writes zero. This is L2 warm-read evidence on a synthetic static corpus, not a controlled before/after comparison or cold/mutation/L3/100000-row acceptance. `capacity_gate_passed` remains false. Source and evidence hashes are bound in `l2-projection-local-acceptance.json`.

No deployment, package rebuild, installation, model call or production/Hermes change occurred. Package 88 remains unchanged. Before enabling a host configuration or claiming overall capacity, cold-load cost, mutation churn, larger-result budget behavior and L3 dependency coverage still need dedicated verification.

### Cold reads and source changes between HTTP rounds

The reusable synthetic HTTP benchmark now has an explicit native `--l2-result-projection` switch, recording the first request separately before warmups, plus `--source-updates-between-rounds`. The latter revises only the pre-existing synthetic source (system `synthetic`, external ID `0`) before each measured round, recomputes the current canonical answer and records per-round totals/response hashes/latencies. It does not run a writer concurrently with requests. Inventory and total_changes are verified independently around each read phase after intentionally committed fixture writes. The report distinguishes initial/final inventory equality from inventory unchanged during reads; it no longer labels intentional mutations as an unchanged database. A failed cold request contributes to overall verification failure even if every later warm request succeeds. The existing read-only default remains unchanged.

Forty-one benchmark/projection/read-pool tests passed (`l2-cold-churn-final-tests.txt`), including cold-vs-warm counts, per-round expected hashes, explicit mutation accounting, failure in cold-only requests and an actual HTTP warmed projection denied after no-outbox grant revocation. Restoring grants still forces a new projection miss/DB-version invalidation before returning the unchanged canonical answer; denied requests do not access cached results. Reader connection writes remain zero.

Actual run `l2-projection-cold-source-rounds-10000.json`: 10000 assertions/entities, ten HTTP readers, one native execution slot, candidate index, three source-update rounds. The initial cold request matched canonical and took 302.494 ms. All 30 post-update timed responses matched current canonical answers with zero failures; median 278.599 ms and sample p95 297.550 ms. Per-round p95s were 297.828, 284.866 and 268.308 ms. Updating the one source left its 100 previous evidence references stale, so the current eligible total became 9900, matching canonical; records/history were not deleted. Counts were four misses, 37 hits and three DB-version invalidations, with 5839712 accounted bytes retained.

There were exactly three intentional synthetic source mutations; initial/final inventory therefore differs. Inventory stayed identical within every read phase and read writes were zero. Cold latency is over 300 ms in this single sample, the post-update p95 has little margin, and this is neither continuous concurrent-write nor L3/100000-row acceptance. Capacity remains failed. The measured script and every platform source hash were rechecked against the report; the evidence receipt is `l2-projection-cold-source-rounds-receipt.json`. No production service/configuration, Hermes, model or package was changed.

### Single-pass encoding for cold L2 projections

Cold projection construction previously ran full canonical digest encoding and then encoded every record again for immutable storage. The projection now encodes 64-record JSON arrays once and feeds the same exact array fragments into the full-set SHA-256. It stores those immutable batch bytes, the record count and canonical digest. A native page of at most 100 records decodes at most three intersecting batches; caller mutation still cannot reach stored content. Retained byte accounting charges batch buffers/references plus the existing metadata allowance. This does not bound the whole process RSS or promise a byte-sized bound on the transient 64-record encoding buffer.

Projection admission returns the complete immutable projection and digest only after every batch fits and encodes successfully. Oversized or invalid-version admission returns no projection, and retrieval computes the original canonical full digest and returns all eligible results without truncation. Invalid JSON numbers do not publish a partial entry. Disabled/L3 paths continue using the original digest function and no projection.

Sixty-six targeted tests passed (`l2-projection-batch-encode-verified.txt`). New primitive differential tests cover zero, 1, 63/64/65, 127/128/129, 257 and 10000 records, one-shot iterators, exact canonical digests, offsets around every boundary with page sizes 1/10/64/100, past-end pages, nested/Unicode/escaped values, caller mutation and nonfinite values after a batch boundary. Existing native HTTP cold/source-update, grant/expiry and oversize fallback tests remain active.

Actual authenticated loopback repeat using the same configuration (fresh independent synthetic corpus): 10000 assertions/entities, ten readers, one native execution slot, index and three source updates between measured rounds. Initial cold request 243.239 ms; all 30 timed responses exactly matched canonical current results, median 230.629 ms and successful sample p95 241.968 ms. Individual round p95s: 230.560, 244.108, 235.986 ms. Four misses, 37 hits and three version invalidations were observed, with 5450222 accounted retained bytes. Intentional source changes again yield 9900 eligible results; read-phase inventory unchanged and read writes zero. The prior run used a different fresh corpus and was not controlled against machine load, so the difference is not a rigorous causal speedup claim.

Evidence: `l2-projection-batched-cold-rounds-10000.json`, `l2-projection-batched-local-receipt.json`. Script and all reported platform source hashes were rechecked. This L2 scenario's measured cold sample and post-update sample p95 are below 300 ms, but overall capacity remains failed/unaccepted: persistent concurrent writes, larger corpus/budget fallback, L3 time dependencies and production/Agent behavior are still outstanding. Defaults remain disabled; no CLI host configuration, package rebuild, installation, provider call, online or Hermes change.

### Actual 100000-row L2 HTTP budget baseline: failed capacity

Ran the native authenticated loopback benchmark with 100000 assertions, 10000 entities, ten readers, one execution slot, candidate index and opt-in projection, one measured round (`l2-projection-100000-budget-baseline.json`). The initial cold read matched canonical and took 2821.169 ms. Of ten timed requests, two succeeded with canonical responses and eight returned SERVER_BUSY; eight warmup requests also failed. Successful sample p95 5289.455 ms. The report retained total 100000, not a truncated subset. Counters show five misses, five oversized projection admissions, no hits and no retained entries under the unchanged 8388608-byte budget. Full inventory remained identical, read writes zero; the CLI correctly exited 1 after preserving the failed report. This is authoritative failure evidence, not an accepted capacity result.

A separate small native probe with a 700-byte budget confirmed identical canonical responses but oversized admission increments from one to two on repeated unchanged reads (`projection-oversize-reencoding-before.json`). The current path reattempts encoding rather than remembering an admission rejection. This is extra work on an already uncacheable result, not a correctness failure. No production code was changed during the HTTP run; its recorded source hashes were rechecked afterward.

Codec feasibility probes use representative records constructed from a real native synthetic result, not an actual HTTP projection. 100000 records account for 55243938 uncompressed bytes including current batch/reference charges. The first insertion-order probe reported about 6.98 MB at zlib level 1, but its adjacent shared sources do not represent native equal-score UUID ordering and it must not establish feasibility. Corrected UUID-sorted probes exceed 8 MiB with plain per-batch zlib: about 9.48 MB at level 1 and 8.68 MB at level 6. A 32768-byte source-ID dictionary at level 1 still exceeded the budget (8.74 MB).

The UUID-sorted level-6 dictionary probe accounted for 7964334 bytes, including the dictionary, versus 8682921 without the dictionary on that same synthetic corpus. Every decoded block exactly equalled its original JSON bytes. Compression alone took about 522 ms with the dictionary (351 ms without), so this does not solve cold latency. It is evidence to implement and verify optional compressed immutable blocks under the existing admission budget, not evidence that the actual native 100000-row HTTP cache now fits or performs adequately. UUIDs/corpora differ across separate probe files; these are not controlled cross-run timing comparisons.

Probe files, failed HTTP evidence and source hashes are bound in `l2-100000-budget-investigation-receipt.json`. Next work must preserve exact canonical digest/page bytes, bound compressed retention and page decompression, test invalidation/fallback, then rerun actual large-corpus HTTP before claiming success. No budget increase, result truncation, model call, deployment, installation or production/Hermes change occurred. Capacity remains failed; L3 and true concurrent writers remain unaccepted as well.

### Adaptive compressed L2 projection under the same retention budget

Implemented an adaptive codec in the existing immutable projection. Raw 64-record JSON batches remain the first choice. Only when they exceed the unchanged byte budget does construction compress already encoded batches and subsequent batches with stdlib zlib level 6. A bounded sample of at most 4096 evidence IDs (at most 200 characters each) provides a deterministic dictionary of at most 32768 bytes, with frequent strings at the end as specified by [Python's zlib documentation](https://docs.python.org/3/library/zlib.html). Sampling or compression never changes records or canonical SHA-256: the digest still consumes every original JSON fragment exactly once. The retained dictionary, compressed buffers, raw-length integers/references and metadata allowance all contribute to byte admission. Incompressible results still return fully via canonical fallback, never a partial projection.

Each independently compressed block records its original byte length. Page reads decode at most three blocks under the native page-size limit, with an 8 MiB uncompressed-block admission/decode ceiling. Decompression uses a maximum of recorded length plus one and requires exact output length, complete EOF, no trailing/unused/unconsumed bytes and the expected record count. The dictionary is immutable. Unknown codec, bad JSON, wrong dictionary, truncated/extra bytes and invalid length bounds invalidate the projection and cause a fresh native read in the same authorized snapshot. A failed decode is counted as a miss/failure, not a successfully served cache hit. These controls follow the documented decompressobj/max_length/eof semantics; compression is not an authentication mechanism or a whole-process RSS bound.

Seventy targeted tests passed (`compressed-projection-verified.txt`). New coverage forces compression on one-shot input and checks canonical digest and boundary pages, native compressed hits plus source invalidation, six injected decode faults with complete fallback, invalid numbers after compression starts (no partial publication), and oversized raw-block rejection. Existing raw/default/L3 bypass, authority, expiry, time and memory-budget tests remain active. The initial unchanged test set passed 66 tests before these cases were added; its log is retained.

Actual authenticated loopback HTTP (`l2-compressed-projection-100000-http.json`): 100000 assertions, 10000 entities, ten readers, one native execution slot, index, one cold request then warmup and three timed rounds. Cold canonical read 3138.457 ms. All 30 timed requests matched full canonical responses/cursors, total remained 100000, no request/warmup failures. Median 10.967 ms, successful sample p95 16.352 ms. Counts: one miss, 40 hits, one compression attempt, one compressed entry, no oversize admissions or decode failures. Retained accounted size 8023775 bytes is below the unchanged 8388608-byte budget. Full DB inventory identical and read writes zero; the source and script hashes were verified against actual files after execution.

The prior 100000-row failure and this success use fresh independent corpora and different round counts, so this is not a controlled timing speedup claim. It proves actual complete large L2 warm projection admission and correct HTTP calls, rather than only a codec probe. Cold latency still fails 300 ms by a large margin. True concurrent-write behavior, L3 dependency coverage, full regression/packaging and production acceptance remain unfinished; overall capacity stays false. Receipt: `l2-compressed-projection-local-receipt.json`. The default remains disabled and there was no deployment, package rebuild/install, provider call or production/Hermes change.

### Compressed projection invalidation and concurrent snapshot regressions

Added three native compressed-path regressions, rather than relying solely on raw projection coverage. Scheduled knowledge transitions 6→7→6 across inclusive start/exclusive expiry and clock rewind continue to match canonical retrieval while retained entries use zlib; only unchanged-time requests reuse the projection. Revoking read grants without any outbox event prevents projection lookup entirely, and restoring grants still triggers DB-version invalidation and a new native result. A separate writer thread commits a source revision while an existing read snapshot is held: compressed and canonical readers both retain that original snapshot, then the next transaction sees the changed source, filters the obsolete evidence and invalidates the retained projection. Reader writes remain zero.

The 52-test projection/version/time/read-pool set passed (`compressed-projection-invalidation-tests.txt`). This is deterministic concurrency correctness coverage of a single commit, not a sustained concurrent-write performance acceptance. No production code or package changed in this step; defaults and online/Hermes state remain unchanged. A complete current-source offline regression is the next verification step, not yet claimed by this note.

### Complete current-source regression after compressed invalidation coverage

At clean source commit d7d20e5, full offline Python discovery completed 2117 tests in 423.155 seconds: 2104 passed, 13 explicitly optional host tests skipped, no failures/errors. All 13 test identities and reasons exactly match the previous full-regression receipt: verified Caddy binary, explicit Hermes checkout and opt-in installed/editor Trilium environments remain outside this run. No new skip was introduced. All prototype and Trilium local JavaScript handler tests ran together: 420 passed, zero failures/skips.

The start snapshot's tracked platform/test/prototype/integration file hashes were compared again after execution and all matched; HEAD stayed fixed and the worktree was clean at verification. Logs: `compressed-current-full-regression.txt`, `compressed-current-full-js.txt`, `compressed-projection-invalidation-tests.txt`. Source identity, exact skips and log hashes are recorded in `compressed-current-full-regression-receipt.json`, with the start snapshot retained separately. This refreshes whole-source offline compatibility evidence for the current compressed projection implementation and concurrency regressions; it does not imply installed-package, live-host or performance acceptance.

Package 88 has not been rebuilt or replaced. Default projection opt-in remains disabled and no production/Hermes service, permissions, credentials or provider was changed. The measured 100000-row cold latency is still about 3.14 seconds; L3 projection coverage and sustained concurrent-write performance remain unfinished. Overall platform/capacity goal remains active and unaccepted.

### Query-independent body preparation for the cold-read index

Inspected the existing candidate index: `lexical_documents` contains normalized text/predicate and entity references, while full-body privacy, exact canonical body rendering and validity fields are absent. Its text also replaces NUL for candidate matching. Thus ready candidate coverage does not justify skipping full-body credential checks or substituting candidate text for exact canonical matching. No existing candidate/index truth boundary was relaxed.

Added the pure `prepare_body` / immutable `PreparedBody` component in `seraph_platform/lexical_payload.py`. It binds the exact input bytes by SHA-256, preserves canonical sorted finite JSON and its SHA-256, exposes exact text/predicate/entity-reference/validity strings and body-only normalization with NUL preserved, and reuses the native full-object credential classifier. Unknown legacy fields remain in the canonical body. For rule-matched credential content it retains only exclusion/fingerprint/format metadata, not another canonical body or searchable text. Decoding unprotected bodies creates fresh containers; protected bodies cannot be decoded from this preparation. Fixed error messages do not expose malformed input. It does not validate truth, identities, confidence, interval activity, provenance or authorization.

Thirty-three preparation/classifier/index tests passed (`prepared-read-body-final-tests.txt`). Coverage includes exact canonical bytes, distinct raw vs canonical fingerprints, unknown fields, mutable-decoding isolation, Unicode/escaped/control text, nested private qualifiers, invalid/nonfinite JSON, 1000 deterministic randomized comparisons with native privacy/normalization, and a native counterexample: equal candidate document text for two assertions, one credential-bearing in qualifiers, still requires canonical privacy exclusion. Initial 32-test log is retained; a quote syntax error in the added SQL test was corrected to use a bound parameter before rerunning the final 33-test set (the failed import log is also retained).

This is a preparation contract for a later certified read-payload index, not an enabled cold-read engine or another knowledge store. No derived tables/schema were added, no body writes were performed by the helper, and it is not registered as an Agent tool. Future integration must bind scope/assertion/revision, complete coverage, the current preparation rules and the live snapshot; current source/review/acceptance/time/authorization gates remain mandatory. No cold-latency improvement is claimed by these tests: the actual 100000-row cold result remains about 3.14 seconds. Full regression from d7d20e5 predates this newly added component; these are targeted tests only. Defaults, package 88, production and Hermes remain unchanged.


### 名称别名编辑入口：实施约束基线（首版结果见后节）

当前实体弹窗已维护实体名称、类型、说明与标签，并有强身份别名拆分入口；它尚不维护Core79的非唯一名称别名。名称别名使用独立来源修订，与实体修订、标签修订、强身份键和重定向分开。下一阶段在现有实体弹窗增加“名称别名”入口，复用entity_aliases_get/set，不新建实体接口、数据源或插件。同名只作检索提示，页面明确不证明同一身份、不自动合并、不提高置信度，也不改L3采信。原有别名拆分继续维护其强身份语义，不与名称别名混用。

独立弹窗按entity_id读取当前别名及其修订；读取失败、停用、身份/版本或返回形状不匹配时，不以空列表替代，更不能提交清空。保持页面generation、详情请求序号及弹窗归属三重围栏，迟到读取/写入不得覆盖另一个实体、scope或页面。名称逐行编辑以保留名称中的逗号，最多128项；输入规范化和候选唯一性仍由原生接口处理，不用浏览器自建另一套Unicode身份规则。清空已有列表须显式确认，原因必填，不允许凭据内容。

保存只带准确实体ID、独立别名expected_revision、完整名称列表、原因和稳定operation_id。首个提交固定实际参数，禁用重复提交；结果未知时仅用原operation_id和同一参数恢复，不自动刷新基线或另起写操作。历史回执只证明原操作完成；成功后另读当前版本，分别呈现已保存且当前一致、原操作已完成但当前又变更、已保存但当前读取失败。不能将历史回执当作当前状态，也不能因刷新失败宣称原写入失败或自动重写。来源停用仍由原生历史可见性检查阻断。

验收需覆盖：空基线/多名称/同名跨实体/Unicode等价/清空确认/128项容量；独立别名CAS冲突；实体、标签与强身份关系不变；读写迟到/切页/scope切换；写后响应丢失的准确恢复；历史回执遇到后续别名变化；成功写入后当前读取失败；来源停用和错误包不泄露旧名称；真实认证浏览器保存并刷新恢复。需补Node交互和原生MCP/浏览器证据。本节仅为已核对现有代码后的实施约束，不列为功能已完成。


### 名称别名编辑入口首版本地验收（Core80增量）

现有实体编辑弹窗已增加“名称别名”入口，复用entity_aliases_get/set和独立CAS。每行一个名称，保留名称内逗号；修改原因必填，清空已有列表须确认。它维护非唯一检索名称，不改变实体、标签、强身份键、重定向、关系或知识采信。读取失败或返回身份/版本不匹配不会创建空白编辑基线。

客户端固定首次实际提交的参数和operation_id，重复提交共用在途请求；未知结果仅允许原参数重试，变更内容须重新读取。回执按原版本和旧列表校验，另读当前头区分一致、已有后续修改和当前读取失败；已确认写入不因后读失败而再发写入。关闭、切页、切换空间或打开别的实体后，迟到结果不能改写新窗口，也不再发第二次读取。错误仅显示安全代码/中文说明，不透出原始上游异常。

首次真实浏览器保存成功，但当前状态被误报不可用：原生来源读取与首次回执的JSON对象字段顺序不同。修复为递归字段内容相等判断，仍保留数组顺序及身份/修订/旧列表校验；新增顺序差异回归。两个失败日志保留。最终691项Node测试、相关6模块86项Python测试以及1条真实认证浏览器流程通过；浏览器验证保存中文与带逗号名称、刷新后恢复，原生对照实体、强键、关系修订、重定向和采信表无变化。截图已人工检查，日志与源码摘要见`artifacts/retrieval-capacity/entity-name-alias-local-acceptance.json`。

前节“尚未维护”的描述为实施前盘点，本节取代其当前状态。原有Core80全量5018项结果早于本界面增量，本次未重跑整套Python；不据此宣称旧包升级、真实模型、生产容量或原型全部完成。未封包、提交推送、安装或部署，线上与Hermes未变。


### 对象人工自动调整锁入口

实体编辑和知识详情已复用原生锁接口提供独立修订的锁定/明确解除、原因、当前状态读取与稳定参数恢复。当前锁只约束已实现的自动调整执行，不是全部处理冻结；UI说明查实、置信度评估、索引和晋升各自策略继续生效。验收及具体边界见`automatic-adjustments.md`末节与`artifacts/retrieval-capacity/knowledge-lock-ui-local-acceptance.json`。本地712项Node、110项相关Python及认证浏览器流程通过，未据此更新线上或封包。


### 自动调整提案规划观察

L2、实体和知识详情已有只读提案任务入口，支持状态、分页、稳定目标过滤及独立输入资格/历史提案显示。规划完成不是知识执行完成；来源保护或未知格式不展示保存patch。当前未汇总独立复核、实际执行或扫描任务，后续继续补齐。721项Node、87项相关Python及三个入口的认证浏览器流程通过，详情与范围见`automatic-adjustments.md`末节及`artifacts/retrieval-capacity/adjustment-task-ui-local-acceptance.json`，未封包或部署。


### 本地对象形式编辑补充

原生知识编辑器允许在关联既有实体和属性值之间切换。属性支持文本、数字、布尔值和 JSON；切换保留各自草稿，提交仅包含当前对象形式。数字与 JSON 拒绝非有限数值，类型错误在提交前提示。仍通过既有 knowledge_edit 的身份、版本、依据与权限校验保存。

本地验收记录：`artifacts/retrieval-capacity/manual-shape-editor-local-acceptance.json`。810 项前端测试、44 项相关原生编辑/MCP 输出测试、两种已认证只读页面验收及两种 L2 浏览器实际保存/整页刷新回读验收通过。合成场景验证关系转布尔属性、属性转既有实体，错误类型和空实体在写入前拦截；相同知识 ID 的第 3 版回读正确，第 2 版正文、实体表、采信表保持不变，新版未借用旧置信度。另有 L3 原生接口往返转换、采信 CAS 拒绝及歧义对象全事务回滚测试。L3 浏览器保存路径未在本次新增场景中覆盖；未做完整冻结回归、封包或部署，不构成上线验收。


### 混合调整历史

知识候选历史列表支持第 2 版混合任务，单独读取原生混合事务回执，分开显示实体正文、标签/别名独立修订与待查实候选。整批保留不显示部分效果；后续查实与 L3 存储核验仍独立读取。旧格式继续使用原展示。818 项前端测试、89 项相关后端回归及混合提交/保留/旧格式三种已认证只读浏览器场景通过，查看前后全库与假模型计数不变；未封包或部署。完整证据见 `artifacts/retrieval-capacity/adjustment-mixed-history-local-acceptance.json`。


### Core91：L2 待审来源复核页面（本地开发）

L2 总览复用原知识对话框增加“待审来源与证据复核”。按准确游标分页读取登记，明确历史登记不是当前有效状态；逐条读取当前路由、活动支持、来源可用性和模型观察。来源不可用时隐藏原文及观察；反驳、不足、失效或缺少评估不开放批准入口。原文、引文、原因均用文本节点显示，读取准确来源版本，不回退最新版。

当前支持的人工流程分为准确准备、显式批准、单独确认追加。准备摘要绑定知识/来源/修订/任务/采纳；界面校验完整相关身份和回执标记，调用既有原生事务，不新增采用规则。批准及追加分别使用独立且稳定 operation_id；含糊响应原样重试，改变首次原因则阻止继续。追加成功仅表示原生回执已保存，必须重新读取才显示当前活动支持；不增加评分、独立支持计数或 L3 采信。页面离开阻止晚响应及旧写回调。

新增 7 项前端测试：读写分离、文本处理、两次确认、含糊批准/追加的原样重试、错配回执、来源暂停/反驳/失效和导航竞态。全套前端 816 项通过。实际认证生产页面资源在隔离环回 HTTPS 中完成准确原文读取、未勾选拒绝、批准、另一次确认追加、当前活动支持回读；与相关原生接口回归共 12 项通过（23.059 秒），原生评分前后一致。已实际查看 artifacts/evidence-review-verified.png。首轮验收脚本多写一个括号导致导入失败，修正后运行；未涉及运行时修复或门禁放宽。日志 evidence-review-renderer-native-final.log，回执 evidence-review-ui-acceptance.json。

这是本地流程入口，尚无已批准但未追加记录的分页续办入口，刷新后不能自动恢复当前两步表单；批准审计已由原生数据库保存，不代表已追加。列表也尚未支持服务端按知识筛选。待审来源冲突专用 Agent 派发、全平台容量及新候选包/上线仍待完成；未打包、部署、推送、调用真实模型或改动 Hermes。


### Core92：持久批准发现与刷新后续办（本地开发）

复用既有不可变原生批准声明，不增加批准表或新的身份。migration_v92 只增加按 workspace、准确 scope/extension、批准者和操作 ID 排序的 JSON 部分索引；完整原生声明、输入指纹、当前准备和授权仍是裁决依据。发现页至多25条，准确双字段游标，读取前检查单条及整页字节预算；缺失或异形索引拒绝使用，不退回整表扫描。版本升级不能在运行时默默补索引。

新增只读 Agent 工具 evidence_review_approval_list/get，纳入权限目录及封闭输出合同。列表只返回原批准身份，不把它当作当前有效批准。准确读取重验原声明、当前准备、原批准者权限、当前来源支持和原采纳管理员；停用时隐藏摘要，不返回原批准原因或来源正文。eligible_for_apply 还需真正提交时通过凭据上限和原生写门禁，不借用批准者身份。已追加来源显示当前活动支持，输入变化/停用/失权均不可续办。

网页从具体来源进入“批准记录与续办”，刷新后重新读取平台原批准，不再创建一份批准。核对当前状态后仍须新的追加原因和明确勾选；同一页含糊写入继续沿用原请求身份。未把浏览器存储当作批准权威，也不把历史回执称为当前状态。

专项与相关原生/MCP/浏览器回归72项通过（68.341秒）；实际认证HTTPS页面完成批准后整页刷新、发现原批准、重验并追加，重新读取为活动支持，原生评分保持不变。另有来源停止摘要遮蔽、原批准者权限撤销、只读MCP、两字段分页、带非空91数据的92升级与异形索引拒绝测试。前端新增3项续办测试，全套819项通过；已实际查看 artifacts/evidence-approval-recovery-verified.png。初轮回归误写了不存在的测试模块名，34项实际测试通过但整组为失败；已用准确模块名完成上述72项，不掩盖初轮日志。

未封包、部署、推送、改变线上/Hermes或调用真实模型。高容量全平台验收、待审来源冲突的专用Agent派发和其他剩余原型要求仍未完成；此页尚未提供服务端按知识筛选或失效批准批量治理。

### Core93：来源历史定位与补偿容量边界（本地开发）

migration_v93 为来源复核请求事件增加按 scope、准确 extension 和 sequence 定位的部分索引。历史读取保留原有游标与固定事件上界，只扫描匹配请求；读取时检查索引结构，缺失或异形时拒绝查询，不在读取过程中修复。升级遇到同名未托管索引也拒绝覆盖。此版本尚未封包，最后封存包仍为 Core64 / 0.3.0-91。

补偿读取先检查回执字节长度，再获取和解析正文。多作者依赖仍阻断原采纳者替其他作者撤回；只有其他作者已自行暂停其原生采纳时，原采纳者才可继续补偿，过程中不写其他作者状态。专项覆盖超限、来源报告者损坏、只读失败与事务回滚。

可复跑合成探针 scripts/benchmark_source_compensation.py 使用实际原生准备、核实、提交和候选流程创建依赖，仅模型传输为合成实现。带一万条无关事件的四代依赖案例，历史查询由旧扫描的101页、10060条事件变为1页、1条匹配请求。旧测量与新测量运行条件不同，不据此直接宣称耗时同比提升。

容量仍未达成：隔离旧版十六代案例涉及17个知识版本，预览重建107254条SQL，中位约3.63秒，执行159899条SQL、约5秒（均含追踪开销）。本次索引只消除了历史扫描，未解决深层原生证明重复重建。后续应在准确事务快照与授权边界内减少重复验证，不能通过截断证据或放宽预算绕过。以上均为本地合成测量，不代表生产SLO、真实模型效果或全平台容量通过。

后续专项定位（同为本地未封包增量）：八代依赖的预览中，完整知识读取与证据回调约占九成时间。审核元数据读取不需要正文或活动证据，现改为在原事务内核对读取权限、知识身份和所选版本存在性，再直接读取审核记录。没有跨调用缓存，也不改变证据回调的撤回/回滚隔离。专项新增测试验证不加载正文证据、只读且撤销读取权限即拒绝。

八代原生合成案例，预览SQL由32318降至17712，执行由48027降至18815；结果仍通过准确活动证据、原文保留、只读及外键检查。前测带额外cProfile，后测未带，故不比较耗时增幅。审核、原生根传播及补偿执行共30项回归通过（83.411秒）。深链证据回调仍有重复重建，本项是减少不必要的知识读取，不代表容量目标完成。证据见 artifacts/retrieval-capacity/source-review-metadata-acceptance.json。

探针新增 `--profile-preview artifacts/…pstats`，只分析预览，不包含原生测试数据构造、补偿执行或回执读取。分析文件和报告必须使用工作区 artifacts 内不同的新路径，独占写入，拒绝覆盖已有证据。八代复测仍为17712条预览SQL，原生数据保留与准确活动证据检查全部通过；pstats回读确认没有native_descendant造数函数。3种CLI拒绝场景也核实没有覆盖或生成旁路文件。

优化后的专项剖析显示：9次完整知识读取约占0.457/0.549秒，35次证据回调重建仍是主耗时（带追踪，不是生产延迟）。直接跨回调共享现有Reader会把其行数/字节预算变成多个调用共享预算，且需处理同事务写入、保存点回滚及schema变化，现阶段没有采用。后续方案必须明确“验证结果复用”和每次完整验证预算的区别，补齐失效与权限隔离证明后再修改运行时；不得因缓存命中跳过原本应拒绝的不完整证据。

后续实现采用更小范围：仅在一次递归state验证中复用贡献原始行与版本正文原始行；最外层调用finally立即清空，失败同样清空，不跨SQLite回调。每次逻辑row/body访问仍计行预算，正文仍重新解析并计完整字节预算，不复用授权结果或扩大预算。与禁用原始行复用的对照读取，状态和预算一致；超限仍失败且无临时行遗留。

八代案例预览SQL17712→14798、执行18815→15901。十六代独立复测：17个目标版本、预览46382条SQL，中位1606.933毫秒（三次、含追踪）；执行48261条SQL、1583.779毫秒（一次）。原始知识正文、物理证据边、准确活动证据、只读预览及外键均核实。初轮35项中新增测试误要求无重复行的单代身份案例必须减少查询，导致1项失败，其余34项通过；修正为不增加查询后41项回归通过，与补偿/边界15项合计56项不同用例通过。失败日志保留，不计为整组通过。本轮仍未封包、部署、推送或改动Hermes，整体容量未完成。
