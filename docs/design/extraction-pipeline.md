# 来源到 L2 的结构化提取任务

`Extraction` 与 MCP extraction_enqueue/get/run_one 构成当前已实现的提取路径；不读取 Agent 家目录或改写线上记忆文件。输入是已归档 source_id/source_revision、明确的 model_revision 和可选同范围实体 ID 列表。最多 80 个实体，按稳定 ID 排序，模型不能凭名称创建或合并实体。

入队去重键绑定来源摘要、来源修订、模型修订、实体 ID 及各实体修订、固定 recipe。相同输入复用任务；知识、来源、配置或实体版本变化后旧任务不能应用。核心 recipe 固定 evidence-spans-v1，并已接入发布 Skill 的不可变快照与自定义指导；旧核心 recipe 任务在版本变更时明确失败，不静默套用新规则。

## 模型输出契约

根对象只允许 schema=seraph.extraction/1 与 facts，最多 50 项。每项包含 body 和 evidence。evidence 具有 start、end、quote，偏移是原始来源的 Unicode 码点位置，右端不包含；quote 必须逐字等于来源切片，body.text 必须逐字等于 quote。

body 继续由核心断言校验：种类、关系/属性、主客体、极性、限定、时间区间均受约束。模型不能输出可信度、采信状态或任意额外字段。关系只能引用本次明确提供的既有实体 ID，未知身份提案留在复核结果，不改图谱。当前只做有原文支持的摘录，不声称模型已准确总结或证明关系语义。

常见带标识的凭据行在模型输入前整行掩蔽，保持原始码点位置；输出证据及正文元数据中出现同类内容则拒绝。本模块不将这些简单规则称为完整敏感信息识别。原文仍在已有权限保护的归档来源中；不打印来源、提案或提供方原始错误。

## 唯一性和复核

正式入库始终调用核心 create_assertion，同一外部实体身份不新建，结构化事实使用核心关系/属性身份键；非结构化事实使用既有 Unicode/空白归一化规则。跨来源重复陈述复用同一断言并附加证据，不增加信任分。

对较长、同种类/极性/限定/事件/有效期的非结构化事实，用三元字符组相似度筛查近似候选。达到 0.85 的非完全相同文本进入 NEAR_DUPLICATE 复核，返回前 10 个候选及总数；不自动合并，也不直接再创建。这是保守候选规则，不是语义等价证明或完备去重器。较短文本与低相似改写尚需后续语义身份裁决，不能称为已保证所有自然语言事实全局唯一。

核心历史身份冲突进入 IDENTITY_AMBIGUOUS 复核，避免重复总结恢复被纠正的旧知识。没有候选不等于允许模型生成实体；当前不会自动建任何实体。

## 事务和证据

run_one 要求 read+write+work，只领取 knowledge.extract。网络调用在数据库事务外；返回后再次检查权限、租约、fencing 和输入版本。模型/来源/实体变化会使结果 superseded；入库中途发生校验失败会回滚全部断言、证据跨度及操作收据，再记录安全失败状态，不留下半批知识。

schema v8 保存不可变 extraction_claims，关联任务、断言修订、来源修订、证据起止位置与 quote 摘要。已入库项返回断言 ID，未决项保存在任务 result.review；成功任务可能只有复核提案，不能将 succeeded 等同于全部知识入库。归档来源加跨度可还原证据，任务输入还保留模型及 recipe 版本。

任务结果没有自动分数、L3 晋升或模型创建的实体。限流及提供方不可达按既有退避重试，其余错误明确失败；未配置或未启用模型不会伪造成功。没有跨网络调用恰好一次保证，重启恢复可能再次请求提供方。

## 已验证与剩余事项

10 项专项测试覆盖同源入队去重、跨来源身份复用、证据持久化、非法 JSON/跨度、半批回滚、未知实体、近似候选、凭据掩蔽、已核实实体复用、跨连接配置变化和撤权；另 1 项真实本机 MCP HTTP 测试走完入队→处理→L2 召回，并证明没有晋升 L3。全仓 Python 218 项、Node 原型 78 项通过，使用合成模型，无真实模型质量结论。

默认宿主模型仍禁用。工作进程已实现指定 L1 来源事件的自动归档、提取和向量化消费者；平台逻辑缓存已支持容量压缩；尚无真实 Agent 文件监控/交付闭环，也没有安装后台系统服务。实际模型与线上自动运行仍待验证。线上、Hermes、现有连接和包产物均未改动。


## 撤回来源与排队任务

提取入队时检查完整来源谱系；已被 disputed/retracted 或失效父来源影响的
内容返回 SOURCE_REVIEW_REQUIRED，不建立新提取任务。已排队任务在模型调用前
再检查，提交模型输出时在完成事务内检查第三次。调用期间另一个连接撤回
来源时，输出不入库、任务记录为 failed，并保留可诊断的安全错误码；不会
自动重试或恢复审核。调用开始后才发生的撤回不能取消已经发出的模型请求。

memory.archive/1 沿 l1_archives 追溯原始来源，不因复制为归档而绕过撤回。
派发器跳过谱系失效的来源事件并继续推进游标，不能让该事件堵住后续有效
记忆。历史证据和审核记录仍保留；这只是旧事实 remove 所需的流水线保护，
尚不代表旧名 remove/update 已实现，也没有开启线上模型或后台服务。

## evidence-segments-v2：由平台定位证据

新增任务采用 evidence-segments-v2。平台把脱敏后的原文按行及每 512 个 Unicode
码点分段，向模型提供稳定的 segment_id 与原文；模型返回 segment_id、精确 quote
及与 quote 相同的 body.text，不再自行计算整篇字符偏移。quote 必须在所选段内
精确且唯一出现（包括重叠匹配检查），再由平台计算绝对 start/end，并继续逐字
核验完整原始来源、脱敏边界及既有断言规则。不做模糊匹配、改写猜测或任意偏移修复。

仍接受旧格式严格 start/end/quote 的有效结果，便于模型协议兼容；旧任务 recipe
不会被静默替换。失败任务保留原记录，按新 recipe 显式入队产生新的可追溯任务。
Skill 的原有核心证据契约不因附加提示词放宽。

## 已保存待审核提案的分页入口

新增 extraction_list(scope_id, needs_review?, state?, after?, limit=25)，按任务 ID 升序列出同空间 knowledge.extract 的保存状态、来源 ID/修订、入库数量和审核提案数量。单页最多 100 项；needs_review=true 筛选 result.review 非空的原任务，包含 succeeded 但有 ENTITY_ID_UNRESOLVED、NEAR_DUPLICATE 或 IDENTITY_AMBIGUOUS 提案的情况。读取原始理由、提案和引用继续用 extraction_get，不在列表输出原文或完整模型结果。

needs_review=false 仅表示没有已保存审核项，也包括尚未执行的 queued 任务，绝不等于知识已批准。返回 current_inputs_checked=false、review_resolution_tracked=false：这是原报告内容的筛选，没有新建“审核已解决”状态；后续人工修改不会悄悄改写原任务报告。接口只需原 scope read 权限，不领取任务、调用模型、核对当前输入、改变置信度或创建新对象。任何范围外来源仍受原权限约束。

17 项提取/列表专项及 1 项实际认证环回 HTTP 专项通过，日志 extraction-list-tests.txt、extraction-list-http-tests.txt。覆盖成功任务仍含保留提案、入库/待审核数量区分、分页不漏不重、空与私有范围、纯读取无写入、queued 不冒充批准以及非法筛选拒绝。当前仅完成后端 Agent/HTTP 接口，L2 页面展示和正式审核解决流程尚待接入。未打包、部署或调用真实模型，75 已封存产物与 Hermes 访问不变。

### L2 保留提案与归档审阅

L2 新增“提取保留提案”入口，默认按 needs_review=true/state=succeeded 读取分页列表，区分已入库数量与原报告保留提案数量。可按需读取 extraction_get 展示实体未解析、近似重复、身份/有效时间冲突的原因、原提案及引用片段；近似知识 ID 可跳转原详情。另按确切 source_id/source_revision 读取归档原文，响应身份与版本不匹配时拒绝显示，正文一律使用文本节点，不执行 HTML。

刷新列表先清除旧统计/续页状态；失败明确提示不可判定，不伪装为零待审核。每个详情区域的后发读取使旧成功/失败响应失效，切页或关闭后不渲染迟到结果，也不继续发送来源读取。保存结果与当前有效性、人工是否已处理明确区分。界面没有创建实体、批准、采信、重新入队或修改知识按钮，正式解决流程仍待实现。

233 项前端测试通过，新增四项覆盖只读筛选、文本提案显示、归档按需精确读取/错配拒绝、刷新失败清空，以及详情竞争与关闭后丢弃；1 项真实 Web 服务静态资源与认证工作台专项通过，新 extraction-ui.mjs 已加入明确静态白名单。日志 extraction-review-frontend-tests.txt、extraction-review-web-tests.txt。

实际浏览器通过虚构只读会话验证 L2 入口、保留提案、时间冲突理由及来源原文；截图 artifacts/packaging/extraction-review-preview.jpg。临时监听已关闭，没有保存配置或修改知识。本轮未另做移动视口验收，75 包不覆盖，源码未打包、部署或访问真实模型，Hermes 访问不变。

## 保留提案处理的只读预览合同

extraction_review_preview 接受已完成原任务的 job_id、确切 ordinal 和拟议 action（dismiss/link_existing）。link_existing 必须提供同空间既有 assertion_id，dismiss 不允许混入目标。预览只读返回原提案、准确来源修订/内容摘要、来源谱系摘要、目标当前 ID/修订/正文、阻碍和 preview_digest；不会改写任务结果、关联证据、关闭审核或创建实体。

link_existing 重新核对归档可读性及谱系失效状态，以原核心断言身份规则比较主体/谓词/目标/极性/条件；未解析实体返回 ENTITY_ID_UNRESOLVED，身份不同返回 ASSERTION_IDENTITY_MISMATCH，kind 或有效时间不一致返回 ASSERTION_CONDITIONS_MISMATCH。不会凭相似文本、用户指定目标或模型结论绕过这些条件。目标修订、原提案、谱系状态和拟议动作进入摘要。摘要只作为后续精确审阅绑定，不是签名、现实身份核实、写入权限或自动采信授权。

当前显式返回 resolution_applied=false、resolution_write_available=false、identity_changes=false、assessment_applied=false、promoted=false。尚未实现正式处理写入器：原 operations 只有操作回执，不能将其或迁移审核表冒充逐条提案的处理账本。后续需要独立的追加式处理记录、权限/版本检查及同事务写入，再接界面；在那之前即使预览无阻碍也不表示处理已完成。

20 项预览/列表/提取测试通过，日志 artifacts/packaging/extraction-review-preview-tests.txt。新增覆盖 dismiss 重读稳定且零数据库变化/原报告不变、未知实体不能关联、目标版本变化改变摘要，以及错误 ordinal/action/目标拒绝。没有模型调用、处理写入、打包或部署；75 封存产物与 Hermes 访问不变。

## Core 49：显式提案处理记录

新增独立 extraction_review_resolutions 追加表，不复用迁移审核或篡改原任务报告。唯一键为 scope/job/ordinal，保存决定、预览摘要、操作者、理由、精确来源及可选目标修订、结果和操作 ID；SQL 拒绝更新/删除，插入触发器要求真实同范围已完成提取任务中存在对应保留 ordinal。迁移只新增空表及元数据，不改变知识、历史、权限或旧报告。旧 48 代码不能新打开 49 库，升级前仍须停完已打开的旧宿主，版本号不能撤销旧进程连接。

extraction_review_resolve 要求 read/write/accept，提供确切预览摘要、理由与幂等 operation_id，同一事务重新生成预览并拒绝版本变化或阻碍。dismiss 只记录明确不采用；link_existing 仅允许核心身份及 kind/有效时间完全一致的当前既有目标，附加该原始归档证据，不新建断言/实体、不修改目标正文、审核分数或 L3。来源和目标证据链的迁移隔离继续阻止关联；未知实体、近似但身份不同或时间不符不能用指定目标强行通过。

决定、证据关联、outbox 和操作回执同事务；注入失败全部回滚，原操作原样重放返回同一结果。每条提案只允许一个最终决定，其他新操作不能覆盖或重复处理。读取使用 extraction_review_resolutions，原 extraction_get 报告仍逐字保留。预览现在标记 resolution_write_available=true，但仍 resolution_applied=false；已经处理会增加 PROPOSAL_ALREADY_RESOLVED 阻碍。当前不支持撤销/重开决定，不能称为完整纠错历史。正式页面按钮及待处理筛选尚未接入；现有只读页改为明确“尚未加载后续处理记录”。

110 项核心/提取/网关/插件/发布与历史迁移相关回归通过，后续最终 6 项处理专项通过（部分重叠），233 项前端测试通过。日志 extraction-resolution-migration-tests.txt、extraction-resolution-final-tests.txt、extraction-resolution-frontend-tests.txt。覆盖权限、精确幂等、不可变、摘要过期/阻碍拒绝、实际证据关联不建对象、不采信，以及审计失败撤销证据/处理/回执；Core 49 迁移语句中断后仍保留 48 元数据且无半建表，再正常打开完成升级。

实际已封存 75 包生成的 Core 48 合成库由当前源码升级到 49：同 inode、138 张原非元数据业务表的全部行摘要一致，来源/知识/人工采信可读，新增处理表为空，完整性与外键检查通过。platform_meta 的版本和迁移摘要按设计更新，不包含在“不变”业务表结论中。证据 artifacts/packaging/source49-compatibility.json；这是旧包到当前源码的兼容验证，尚不是新包解包验收。75 归档/安装包未覆盖，没有系统安装、线上操作或 Hermes 访问变更。

### 未处理数量与 L2 显式不采用入口

extraction_list 继续保留 needs_review 对“原报告 review 非空”的原始语义，另增 pending_review 布尔筛选、resolved_count 与 pending_review_count。在同一读取事务内按 scope/job 关联不可变决定，原提案数量不减；pending_review=true 只返回剩余提案数大于零的任务。review_resolution_tracked 现在为 true；queued 的零保存提案/零未处理仍不等于批准。只读列表不改写任务、处理记录或知识。

L2 默认查看当前未处理提案，可切换全部原报告；详情同时读取原任务与独立处理记录。已处理项展示决定/理由，不再提供重复处理按钮。未处理项可显式选择“不采用”：先取确切预览，核对任务/ordinal/action/只读标志/摘要和阻碍，再要求理由及单独确认。已有 read/write/accept 权限仍由服务端逐次检查，页面不授予权限。当前仅接入 dismiss；link_existing 仍只提供后端合同，未知实体映射与时间冲突不会一键放行。

首次提交后固定理由、摘要及 operation_id；含糊传输或无效回执只允许原请求重试，不换 ID。输入变化/阻碍/权限拒绝会停止旧确认，要求重新读取。确认回执需匹配同任务、ordinal、dismiss 和 resolution_applied=true/assessment_applied=false/promoted=false，成功后提示刷新统计。离开或切换详情使旧预览和写回响应失效；原报告和来源仍保留，不自动采信、晋升或删除数据。

235 项前端测试、9 项列表/处理/HTTP专项及 1 项实际认证 Web 流程测试通过，日志 extraction-decision-frontend-tests.txt、extraction-decision-count-tests.txt、extraction-decision-web-tests.txt。覆盖先预览后写、必填理由、含糊结果冻结原操作重试、处理后数量/过滤、已处理不重复操作，以及真实 Cookie/CSRF 保护、精确回放与原报告不变/无 L3 采信。

实际浏览器在仅存内存的虚构演示中走通预览、填写理由、确认、刷新退出未处理列表及查看原报告中的已处理记录；截图 artifacts/packaging/extraction-decision-preview.jpg，临时监听已关闭。此浏览器演示不声称写过真实业务数据库，真实认证写入边界由上述 Web 专项独立验证。本轮未做移动视口或生产验收，75 封存包不变，未打包部署或改变 Hermes 访问。

## 非空决定账本的备份与受保护恢复

追加两项完整验收，分别先形成 dismiss 与 link_existing 记录，再冻结全部测试空间、生成 FrozenExport 封存备份，通过 ProtectedRestore 发布到独立目标。发布时读取闸门仍阻止提案处理记录读取；完整的空停止日志清单核验并显式解冻后，原提取报告、不可变决定、全部断言证据行和未处理分页结果与备份前一致。原操作 ID 可精确回放原处理回执，不新增决定、对象或 L3 采信；备份原数据库摘要不变，恢复库完整性与外键正常。

同两项测试分别在当前源码和实际封存 76 包解包运行，无跳过；包内运行核实 29 个已加载平台模块均来自实际安装包。测试文件在 76 封存之后编写，包内验收使用封存源码中的原有夹具加这份单独记录摘要的新测试文件，不声称测试文件原本已在 76 归档内。没有覆盖 76 包、源码或原验收记录。日志 extraction-resolution-restore-tests.txt；独立补充证据 artifacts/packaging/package76-resolution-restore.json。

这是实际导出/受保护恢复路径的合成业务数据证据，不仅是 SQLite 复制或空表恢复；不代表跨主机磁盘故障、真实业务全量或与远端 Trilium/Agent 的恢复已经验收。没有系统安装、线上操作、外部模型调用或 Hermes 访问变更。

## L2 关联已有知识入口（76 后源码增量）

未处理提案现在可选择“关联已有知识”，明确输入既有知识稳定 ID 后读取 link_existing 预览。页面核对返回的目标 ID/正整数修订和正文，展示目标版本及拟关联范围；正文、置信度、实体与 L3 均不由此界面改写。原提案未知实体、身份不同、有效时间不一致、谱系待复核或迁移隔离等阻碍逐项说明，不提供确认按钮；指定目标不是强行通过身份核实的授权。

无阻碍时仍需理由及单独确认。与 dismiss 共享原请求冻结/幂等重试流程；回执还必须匹配预览中的 linked_assertion ID/修订，created_entities/created_assertions 均为零，assessment_applied/promoted 均为 false，才显示成功。错误目标回执保持未确认，后发来源读取或切页使旧预览失效。当前选择器是显式稳定 ID 输入，不宣称已实现实体映射、模糊知识搜索或决定重开。

238 项前端测试通过，新增覆盖目标版本展示及确认前零写入、身份/时间阻碍拒绝、错配目标或回执不成功，以及迟到预览不覆盖新来源；1 项真实认证 Web 专项通过，实际调用预览/正式处理并核对已有断言数量不变、目标增加原证据、无 L3 采信。日志 extraction-link-frontend-tests.txt、extraction-link-web-tests.txt。

实际浏览器在虚构内存演示中验证 L2 入口、显式目标 ID、目标修订/正文预览、理由确认及成功回执；本轮未另存浏览器截图。演示没有写真实业务数据，真实认证写入由 Web 专项独立验证；临时监听已关闭。没有实际模型调用、系统安装、线上变更或 Hermes 权限调整；76 封存源码/安装包不覆盖，本源码增量尚未打包。

## Core 50：追加历史的“不采用”重开

保留 Core 49 的首条 extraction_review_resolutions 原样作为第 1 版；新增 extraction_review_events 存放第 2 版起的追加事件，不复制或覆盖原决定。SQL 外键、连续版本及转移触发器限定 dismiss → reopen → 新决定；当前 link_existing 决定不能 reopen。事件更新/删除均拒绝，追加失败同事务撤销事件、outbox 和操作回执。新 Core 50 标记拒绝旧代码新打开；旧宿主既有连接仍须在升级前停完。

extraction_review_reopen_preview 只读绑定原任务/ordinal、当前决定及修订、确切来源与谱系摘要，返回阻碍及预览摘要。extraction_review_reopen 要求 read/write/accept、理由、原样 operation_id、精确新预览摘要及 confirm_reopen=true；只允许重新打开当前“不采用”的决定。不删除关联证据、修改知识/置信度或晋升。源读取停止和范围读取闸门继续生效，不能借重开读取被停止来源。误关联证据需要另行核对与纠错，不能用该入口假装已撤销证据。

重开后 list 的 pending_review_count 恢复为待处理；再次决定写入下一版历史。普通处理预览升级为 seraph.extraction-review-preview/2，摘要包括 decision_revision，避免相同动作经过重开后复用旧预览。旧请求幂等重放只返回历史回执，不再次打开当前已决定状态；要判断当前结果必须重新读取当前决定。新操作使用过期摘要拒绝。

extraction_review_resolutions 返回当前已决定 items、reopened_ordinals 和独立 history；历史按 ordinal/revision 升序，以 history_after 游标、history_limit（1–100）分页，附 history_has_more/history_next_after/history_ordering。当前状态从全部提案各自最新事件读取，不依赖当前历史页，不把“本页没有决定”当成未处理。原报告保持不变，当前 L2 页面仍未提供重开按钮或完整历史翻页。

118 项核心/提取/历史迁移相关回归、后续 18 项处理与恢复专项及 1 项实际认证 Web 专项通过，另最终 4 项重开/转移测试通过（存在重叠，不相加为独立总数）。日志 core50-review-regression-tests.txt、core50-review-final-tests.txt、core50-reopen-web-tests.txt、core50-review-transition-tests.txt。覆盖三版历史、原回执不重新改变状态、旧预览拒绝、权限与确认、事件/回执回滚、SQL 非法转移与不可变、分页与当前状态分离、linked 决定阻止重开、50 迁移失败保留非空 49 账本，以及真实受保护导出/恢复后重开历史和待处理状态一致。

实际已封存 76 包创建带首条“不采用”记录的 Core 49 合成库，由当前源码升级到 50。原 inode、139 张原非元数据业务表的所有行摘要一致；原决定保留并作为第 1 版可读，新事件表为空，来源/知识/人工采信及完整性/外键检查正常。证据 artifacts/packaging/source50-compatibility.json；这是旧包到当前源码兼容验收，未构建或验收 Core 50 新包。76 源码及安装包未覆盖，没有真实模型、系统安装、线上或 Hermes 访问变更。

### L2 显式重开与历史分页

L2 已“不采用”的当前决定现在展示版本，并提供“重新审核这条提案”。先读取独立重开预览，核对原决定版本/摘要和阻碍，展示原理由；填写新理由并单独确认后，提交 confirm_reopen=true 的精确冻结请求。含糊响应仍仅能原样重试；回执需匹配任务/ordinal、下一决定版本、resolution_reopened=true、linked_evidence_removed=false 和未评估/未晋升标志。成功提示只说明原操作已记录，明确要求重新读取当前状态，不以历史回执宣称后来没有新决定。

已关联证据的当前决定不显示重开按钮，后端阻碍也继续解释不得假装撤销关联。处理历史按需调用 review_resolutions，单页 25 项、使用服务端 history_next_after 续页；展示提案序号、版本、动作与理由，并明确非时间排序。历史分页和当前决定分开，历史第 1/2 版不会覆盖当前决定版本；引用错配、历史读取失败或关闭/切换后的旧响应不会冒充成功结果。

242 项前端测试通过，新增覆盖原决定预览、显式确认/幂等重试、linked 不可重开、阻碍不显示确认、历史有界分页与当前状态分离，以及错配/迟到历史拒绝。1 项实际认证 Web 专项同时验证重开和历史游标参数通过真实 HTTP，返回两版审计与重新待处理状态。日志 extraction-reopen-frontend-tests.txt、extraction-reopen-history-web-tests.txt。

实际浏览器在仅存内存的虚构演示中走通全部原报告查看、原决定预览、理由确认、刷新后未处理数恢复为 1，以及原不采用/新重开历史展示；截图 artifacts/packaging/extraction-reopen-preview.jpg。演示不代表真实业务写入，真实 Cookie/CSRF 接口边界由 Web 专项独立验证。临时监听已关闭；没有真实模型、系统安装、线上或 Hermes 访问变更。76 封存产物保持原样，Core 50 新源码尚未打包。


### 自动文本提取的有界近似检查

近似文本检查每条提案最多检查 500 行当前 scoped 知识及 1 MiB UTF-8 body_json；读取上限多一行用于确认截断。行数或字节预算不足均保存原提案为 NEAR_DUPLICATE_SCAN_INCOMPLETE，成功完成提取任务但不自动新建这条知识，不把部分扫描当作无重复证明。L2 展示待审核原因。结构化身份和短文本保持原路径；这不是语义唯一性证明或跨任务总时间预算。

完全一致的 canonical identity 先走唯一身份索引，跳过无必要的近似全表检查，仍由 create_assertion 核验当前身份、kind 和有效时间；历史键存在并不等于当前版本身份相同。历史错配继续保留 IDENTITY_AMBIGUOUS，不附加错误证据。新对象不因预算不足而误建；精确复用仍保留每次原来源的提取 span。

本地 extraction 系列 36 项测试通过，覆盖行数/字节超限、超限后无新增、精确重复复用及双来源 span、历史身份错配。只修改源码，未覆盖 77 封存包或部署线上。

完整本地回归：Python 1516 项（1504 通过、12 项可选依赖跳过），前端 248 项全部通过。日志 artifacts/packaging/bounded-extraction-python-tests.txt 与 bounded-extraction-frontend-tests.txt；差异检查通过。


### 近似候选范围与检查额度

近似检查的 500 行额度改为仅计算无 subject_id、kind/polarity/episode_id/valid_from/valid_until 一致的当前文本候选。结构化关系和已知不兼容的标量条件在 SQL 中排除，避免关系知识占用文本候选额度；qualifiers 仍按 Python 对象比较，不用 JSON 对象键顺序判定身份。这只限制读取到 Python 的候选和相似运算，不承诺数据库底层扫描耗时恒定，也不替代后续向量索引。

新增混合类型/条件候选及确定排序后相似对象位于预算外的测试。提取系列 38 项与 domain extraction 合成 HTTP 全流程 1 项均通过；原有精确身份复用和历史身份错配测试继续通过。此次未更改数据库结构、界面及 77 封存包，未部署或调用真实模型。

## 已关联提案的显式暂停纠错（Core 53 后续源码）

新增 extraction_link_correction_preview / extraction_link_correction 工具，L2 能力索引可发现。它不是解除证据关联或重开决定：旧记录不能证明某条支持证据最初是否由该关联新增，也可能有其他正确来源/引用共享知识身份，不能把删除一条 assertion_evidence 当作安全撤销。此阶段通过现有反馈、审核、采信历史和任务队列暂停整条准确知识版本供查实，原报告、原决定和全部证据保持。

预览只读绑定当前 link_existing 决定修订、准确目标、当前目标修订、全部证据、审核头、采信头、原来源内容摘要及谱系摘要。非关联决定、新目标修订、缺失关联证据、已撤回或另一个接受版本均有明确阻碍；不把旧关联悄悄指向新版知识。来源停止或范围门禁仍生效。预览明确 evidence_ownership_proven=false / linked_evidence_removed=false，不声称可以推断新增证据归属。

提交要求 read/write/accept、原预览摘要、理由、稳定 operation_id 和 confirm_pause=true。同一事务内重建预览并核对，然后添加 uncertain 反馈（不是判定事实为假）、将准确版本置为 needs_review / confidence=null，复用原查实队列；如果仍在采信该版本，再将采信指针追加为 disputed。目标原本未采信时不创建采信。不会创建实体/知识、执行模型、提高置信度、自动重新接受或打开原提案；所有新记录与反馈/查实任务/采信变动/操作回执一起提交，末步失败全部回滚。

暂停影响的是这条知识的正常召回，而不是只隐藏被质疑的某一条证据；其他正确支持也保留，查实期间不会因此恢复默认召回。固定引用变为不可用，已生成摘要读取变为 stale、正文隐藏但历史草稿保留。原关联仍作为已处理决定存在，查实与后续新知识修订走已有独立流程。回放旧操作只是历史回执，requires_refresh_before_reuse=true，不代表后续没有新审核/采信变化。

本地 131 项相关回归通过；最终 uncertain 语义及返回标志调整后，9 项纠错核心与 1 项真实认证 Cookie/CSRF 专项再次通过（与前者重叠，不相加）。覆盖预览只读、确认/权限、准确版本及旧预览拒绝、已采信/已争议/未采信目标、原报告/决定/证据不变、幂等回放、末步失败全事务回滚、固定摘要失效、真实登录与无 CSRF 拒绝。日志 extraction-link-correction-regression.txt / extraction-link-correction-final-tests.txt。全部资料合成，未调用真实模型或外部服务。

未新增数据库迁移，仍为 Core 53；未打包或变更线上/Hermes 访问。页面入口和真正的证据关系撤销/归属账本尚未实现，不能称为完整解除关联或完整纠错闭环。80 封存包仍为 Core 52，保持原样。

## L2 误关联暂停页面

已关联的原保留提案（完整决定修订、目标 ID/版本存在时）新增“误关联纠错：暂停知识”，独立于“不采用”重开入口。默认未处理筛选不展示它，用户可切换“显示全部原报告”查看原关联。页面按原任务、提案序号、来源修订、决定修订和关联目标验证纠错预览；阻碍出现时只解释原因，不显示提交入口。

预览展示完整纯文本目标、准确版本、证据数量、审核/采信状态和整条知识暂停范围，明确全部证据和原决定保留，不把误关联等同事实为假。理由与“确认暂停该知识并查实”是独立步骤。提交请求固定预览摘要与 operation_id；结果未知时冻结原请求，重开同一预览不会替换它。已知冲突/权限/来源问题终止旧确认，要求重新读取。迟到预览/回执在页面或来源视图改变后不显示为新状态。

回执必须匹配原目标/决定版本、needs_review / confidence=null、准确审核修订、预期 disputed 采信版本或无新采信，以及没有删除证据/创建对象/晋升/模型/宿主写入等标志；不匹配保留为未确认。成功后可打开当前知识详情；不以历史回执证明查实完成。父 L2 列表立即失效并隐藏旧行，关闭弹窗后要求明确重新读取，防止继续展示旧 L3 采信徽标。本地列表渲染异常不会把已确认的服务器操作错误地变成“未知写入”。

本地完整前端 307 项通过，新增 12 项组件测试及 1 项提案入口联动测试；后端 Web/纠错 37 项通过（ResourceWarning 按错误处理），覆盖新增静态模块的真实 HTTP 路径及既有 Cookie/CSRF 写入门槛。日志 link-correction-full-frontend-tests.txt、link-correction-web-ui-tests.txt。

两次实际浏览器运行使用生产页面和真实 Core、全部虚构资料与模拟浏览器身份。首次走通原报告→准确范围→理由确认→当前详情，回读显示待复核、第二次有争议采信历史及两条来源；退出报告确认原提取报告/关联决定/证据保留、仅一次反馈。发现背景列表仍显示旧快照后补齐失效机制；第二次重走确认，关闭弹窗显示重新读取提示，重读列表目标仅为 L2 待复核，无旧 L3 徽标。截图 link-correction-ui-preview.jpg / link-correction-ui-final-preview.jpg，初次与最终结果分别记录为 link-correction-ui-browser-result.json / link-correction-ui-browser-final-result.json。

最终临时进程以 143 结束，未执行其退出报告；没有重复提交或重启。随后凭已观察目标/任务准确 ID 只读核对唯一合成数据库：disputed、needs_review、两条原证据、link_existing 决定、一次反馈，并核实目录仅含该临时 SQLite 运行文件后清理。最终运行未保存原报告前后哈希比较，不将该项写作最终运行的独立证明；初次报告和后台专项提供对应保留性证据。两次监听均已关闭，没有真实模型、真实业务资料、安装或线上/Hermes 访问变更。模拟会话不替代独立认证 Web 专项，也不是证据解除关联功能；该功能仍待单独实现。源码仍为 Core 53，未打包。


## Core57：证据贡献账本基础（尚未打包）

新增evidence_contributions追加账本，区分物理证据边与各次命令的贡献意图。同一主体知识/来源/修订可由多次独立操作支持；create_assertion复用已有身份或证据边也记录这次实际执行的命令，edge_added=false表示本次未新增物理边，不表示该命令没有贡献意图。revise_assertion记录准确新修订。既有命令参数、结果与幂等指纹保持不变，重放旧回执不补造贡献。

每个新记录绑定workspace、scope、准确断言/来源修订、操作主体与操作ID；贡献ID由主体/操作确定性生成。延迟外键指向原operations回执，账本、证据边和回执在同一外层事务提交，末步失败全部回滚；记录为只追加，更新/删除均由触发器拒绝。没有新的模型调用、审核、置信度、实体、采信或自动回写行为。

57迁移仅给每条历史物理边创建一个legacy_unknown基线，原操作主体、操作ID、添加结果和创建时间均保持NULL。不从assertion_revisions的创建者、operation字符串或现存共享关系猜测历史归属；两个旧操作共用一条边仍只有一条“历史归属未知”基线。该基线持续保留，新贡献不能覆盖它。业务旧表保持原值，新增账本及索引/不可变触发器，不删除证据。

新增只读工具evidence_contributions_get（L2/L3能力索引）：scope_id、assertion_id和assertion_revision必填；after_sequence默认为0，limit默认50、1..100。按递增sequence分页，返回不透明contribution_id、准确来源/修订、origin_kind、attribution_known、edge_added及created_at；未知结果/时间为null，不返回原始操作ID或操作主体。返回has_unknown_attribution及has_unrecorded_evidence，未记账的直接证据写入只报告、不自动修复。分页只限制返回的贡献条目数，不声明全部元数据查询成本与页大小无关。沿用现有范围权限、令牌上限、撤权及恢复门禁；读取无数据库写入。

exclusive_ownership_proven=false、withdrawal_available=false明确限制本阶段：已知命令贡献不等于该操作独占证据，也不等于知识已验证。尚未将命令贡献绑定为具体提取任务/关联决定的可撤销生产者，没有贡献撤回事件或有效证据投影。现有误关联纠错仍暂停准确知识版本供查实，原预览的evidence_ownership_proven=false和保留全部证据语义不变。安全撤销共享证据需要下一阶段的生产者绑定、引用计数/有效贡献与版本化撤销协议，不能直接删除assertion_evidence。

新增10项覆盖独立贡献/共享边、重放与复用操作ID拒绝、准确新旧修订、顺序分页与非法输入、末事件失败全事务回滚、不可变及缺失真实回执拒绝、两连接同时贡献、私有范围/撤权与未记账边报告、旧56数据归属未知及原回执重放、迁移最后DDL失败回滚、真实loopback HTTP只读凭据与描述/schema。10个方法内含多种断言；48项相关迁移/索引/纠错/贡献回归通过（contribution-ledger-targeted-final-tests.txt），不与单独8项基础测试累加。

首轮专项发现旧实验夹具先移除新格式表却继续用当前核心写入，以及HTTP夹具误调用schemas而非descriptors；修正夹具为先完成当前写入再构造历史53数据库，并修正接口名称/新增表期望，保留初始失败记录。生产路径没有增加“缺少账本时跳过记录”的旁路。历史夹具清理也提前注册，避免setup中断时丢失清理。

实际封存84（Core56）在隔离子进程用两个旧命令共用一个证据边，关闭旧宿主后由当前Core57源码升级：159张原非元数据表及inode保留；历史不被伪造为两个已知生产者；两个旧回执重放均不增记，新操作新增一条已知贡献但不新增证据边，未知基线继续保留。旧84新开连接拒绝57且拒绝后数据不变。证据core57-package84-contribution-validation.json/txt，绑定旧84包摘要、当前全部核心文件和验证支架摘要，核实新旧模块来源。不是新安装包升级验收，当前57未打包、未部署、未调用真实模型。


查询实现只做范围授权和准确修订存在性检查，不加载知识正文或完整证据列表；分页索引、按准确证据边查询索引和历史未知部分索引分别服务贡献页、缺失账本检测和未知标记。新增执行步数检查确认追加200条同边贡献后，limit=1的查询没有线性增长且不调用正文读取方法。最终相关专项21项通过（contribution-ledger-final-boundary-tests.txt），与此前48项重叠，不累加。

首次全量1898项运行仅旧52→最新格式的恢复测试漏列新增evidence_contributions表而失败；原日志contribution-ledger-full-initial-fixture-failed.txt保留。更新准确新增表期望并补上述元数据查询检查/索引后重跑，生产路径仍强制完整记账，不用跳过记录通过测试。最终84→当前57实际合成迁移证据重新生成并绑定当前核心摘要，早期索引版本的证据另外保留为initial-validation，不混作当前结果。


最终全量1899项运行、1886通过、13项既有可选环境跳过（contribution-ledger-full-python-tests.txt），ResourceWarning按错误处理；相关集合重叠，不相加。contribution-ledger-local-acceptance.json绑定当前全部核心.py/.sql摘要、新测试和最终回归/实际84迁移证据，并明确当前为未封包源码增量。无界面变更，未重跑前端或真实模型；84源码/安装包/验收收据摘要复核保持封存值。没有安装、推送、线上服务、权限或Hermes配置变更，本阶段不完成安全解除关联或整个原型目标。


## Core58：新提取执行的生产者绑定（未封包）

新增evidence_producer_bindings只追加表，为新执行的自动入库和人工link_existing决定绑定准确的Core57命令贡献。每个贡献最多一个生产者上下文；上下文由scope/job/ordinal/kind/decision_revision唯一标识。自动提取的decision_revision内部为0，公开显示null；关联决定使用原始决定的准确修订。表外键引用既有贡献/任务，数据库触发器拒绝不同scope、非knowledge.extract任务或非assertion.create贡献；更新/删除绑定均拒绝。

自动路径在写入extraction_claims后，人工路径在保存原决定后核对贡献的主体、操作回执、准确目标/修订和来源/修订。操作ID与内部固定格式完全一致只是必要条件之一，不以字符串相似推断来源。调用核心命令前必须确认该主体的内部操作ID没有旧回执，已存在则明确EVIDENCE_PRODUCER_REUSED，不认领旧贡献、不另建替代任务或改名继续。核心写入、贡献、提取claim/决定、绑定、任务效果及操作回执在原事务内完成，末步失败全部回滚；原模型报告和已完成决定保持。

迁移只建空绑定表，不扫描旧操作猜测生产者。Core57已知命令贡献可继续attribution_known=true但producer=null，两个字段表达不同边界。旧成功回执重放仍返回原结果，不补绑；旧完成任务不重新调用模型。旧待处理任务将来实际执行新效果时可以产生新绑定，不能将“没有历史补绑”误作禁止正常处理旧队列。

只读evidence_contributions_get给每个条目增加producer字段，包含kind、job_id、ordinal、decision_revision或null；继续隐藏原始操作ID。误关联纠错预览增加contribution_binding及contribution_binding_proven，并将它们纳入预览摘要；准确绑定不等于独占所有权，evidence_ownership_proven仍为false。没有证据撤回接口、证据删除、自动再采信或新增模型调用；同一来源重复提取不会因多条贡献而增加独立来源数量。

新增11项覆盖自动绑定/重跑空闲、不同模型任务共享一条边但贡献独立、人工决定与纠错预览准确绑定/幂等、独立共享支持保留、绑定末步失败使自动claim或人工决定/证据/账本/回执整体回滚、两种路径拒绝既有内部操作、绑定不可变/错误上下文拒绝、非空57迁移不补绑及58迁移部分DDL回滚。相关最终51项通过（evidence-producer-final-tests.txt），含多项旧纠错/贡献/迁移回归；与此前53项集合重叠，不累加。首轮新增夹具误将record_source返回的引用当作含正文对象，改为读取已保存准确目标正文后才获得有效结果，原失败日志保留，生产API没有改为返回额外正文。

另从提交63ef0e1b56aff9736f9b2f36a1cb5e7c683ad295的实际Core57模块生成非空自动提取与已完成关联决定数据，再由当前Core58源码迁移：160张原非元数据表及inode保留，旧贡献全部不补绑，原决定回执重放/任务空闲均不调用模型，旧57新开连接拒绝58且拒绝后数据不变。producer-core57-validation.json/txt绑定旧源提交、当前所有核心文件摘要和支架摘要；新旧模块来源核实。该验证使用本地合成模型，当前58未构建新安装包，也不是线上升级验收。


最终全量1909项运行、1896通过、13项既有可选环境跳过（evidence-producer-full-python-tests.txt），ResourceWarning按错误处理。全量结束后额外增加并单独通过1项“驳回→重开→第3修订关联”回归（evidence-producer-revision3-tests.txt），验证events表修订精确绑定和纠错预览，不计入此前1909；生产模块未再修改。evidence-producer-local-acceptance.json绑定当前所有核心文件、新测试、相关回归和实际57迁移证据摘要。84源码/安装包/验收收据再次核对未变；未打包、推送、安装或改动线上/Hermes，未调用真实模型。本阶段不提供贡献撤回、有效共享证据投影或完整解除关联，也不完成整体原型和容量目标。


## 共享证据影响预览（Core58，本地增量）

误关联纠错预览增加shared_evidence_impact，只在已有准确生产者绑定时返回同scope、断言修订、来源修订的贡献群组。输出贡献ID、序号及归属是否已知，不输出主体或操作ID；独占证明和撤回可用性仍为false，物理删除数为0。没有准确绑定时为null，不扫描相似任务猜测贡献。

群组最多完整核对500条，额外读取第501条检测超限；超限时scan_complete=false、other_contributions和has_unknown_attribution为null，不能将截断结果当作完整证明。cohort_digest及群组状态一起进入原纠错预览摘要；完整群组内新增独立共享贡献使旧预览失效，原纠错接口返回REVISION_CONFLICT且不写回执。超限预览仍可用于原有“暂停知识”操作，不用于删边或撤回授权。

新增3项回归覆盖共享贡献影响/摘要变化/旧预览拒绝及零写入、快照和scope边界、501条贡献超限不报告完整计数。证据账本与生产者专项24项通过，提取相关47项通过；补充旧预览拒绝断言后生产者14项再次通过，ResourceWarning按错误处理。此次没有全量测试或打包验收。Core仍58，不迁移数据库，不实现执行撤回或有效证据投影；未部署、推送或修改Hermes，未调用真实模型。


## 单个贡献撤回与有效证据投影（Core59）

新增evidence_contribution_withdrawals只追加记录，外键要求准确的已有生产者绑定及本次操作回执；绑定、scope、workspace与执行身份必须一致。撤回记录禁止修改或删除，事务中后续反馈、查实任务、采信争议、事件或回执任一失败全部回滚。只允许当前断言修订的extraction.auto或extraction.review_link贡献；旧归属不明或没有准确生产者的原生命令贡献不能借此撤回。历史修订、新目标修订、撤回中的目标、已撤回贡献和生产者未完成等情况明确阻断；人工关联还核对当前决定的准确修订、动作、目标及来源。

active_assertion_evidence视图区分保留证据与有效支持：没有账本的历史/异常边保守有效；有账本时，只要仍有一份未撤回贡献，该边继续有效。最后一个可撤回贡献撤回后，该边退出有效投影，原assertion_evidence、来源、贡献、模型报告、关联决定和旧回执全部保留。legacy_unknown和未绑定原生贡献不被自动归给某个任务，仍能保住共享边。贡献数不等于独立来源数，不改变原有来源去重与置信度规则。

核心get_assertion.evidence、批量检索、来源停止使用时的剩余支持检查、迁移隔离和旧事实撤回的有效支持检查统一使用视图。晋升、向量输入/召回、知识图谱、上下文及同步通过原有核心读取/检索门禁获得有效证据。原始证据归属缺口审计、遗忘影响盘点、导入计数和历史审计仍读取物理记录，不能用有效投影掩盖保留内容。get_assertion正文仍可作为授权审计内容读取；撤回不是删除或遗忘，也不清理外部笔记、Agent已加载上下文或备份。

新增Agent工具evidence_withdrawal_preview与evidence_withdrawal_apply，均要求read/write/accept，并在重放时重新检查权限和凭据上限。预览为只读快照，绑定准确贡献、生产者任务/决定、共享群组及撤回状态、当前断言/来源修订、有效证据、审核和采信修订。超过500贡献的群组明确EVIDENCE_SCAN_LIMIT并阻止执行；不会拿截断结果授权。执行需要原preview_digest、原因、稳定operation_id和confirm_withdraw=true；输入变化返回REVISION_CONFLICT，不能覆盖新状态。内部反馈/暂停操作若已经存在旧回执，拒绝认领而不换名重试。

执行只撤回指定贡献，给该知识记录uncertain反馈/needs_review、安排原有knowledge.verify；若当前仍被采信，转为disputed。即使其他共享支持仍有效，也需显式查实后重新评估；不会自动采信、晋升、重新打开原提案或调用模型。发出assertion聚合的evidence.contribution_withdrawn事件，沿用查询游标/知识事件失效机制。相同原请求重放不产生新记录；返回的是历史回执，使用前必须刷新当前状态。

新独立create_assertion命令可以在原物理边上新增贡献，恢复该边有效性并发出evidence.attached事件；edge_added仍记录物理插入结果false。旧创建命令回执重放、旧完成任务空闲、或原撤回回执重放都不会恢复支持。恢复支持不撤销needs_review，也不声称自动重建此前失败的向量任务；自动恢复任务调度仍需后续独立设计。

启动核对有效视图的确切定义，缺失或同名替换拒绝打开。59迁移只新增空撤回表、不可变/上下文触发器和视图，不推断历史撤回，不改变旧证据或生产者绑定。当前包说明schema更新为59，仍未构建新包；封存84仍为Core56，不能直接打开升级后的库。历史测试夹具分层移除59对象/摘要；Core53离线词法候选测试仅在测试连接中使用TEMP只读适配视图，不把它写入历史永久schema或候选DDL，也不为生产查询提供缺表回退。

新增18项专项覆盖共享边/最后一个贡献、人工关联/其他来源、权限/确认/凭据上限及真实HTTP、旧预览拒绝、内部回执拒绝认领、历史/新修订阻断、回滚、不可变记录、缺视图拒绝、501贡献限制、未知/无账本保守支持、旧操作不恢复/新操作恢复、词法/语义/向量输入/审核/晋升/上下文门禁、已撤回物理来源不能救回已停止使用的来源，以及受保护导出恢复后的撤回状态和回执。evidence-withdrawal-boundary-final-tests.txt全部通过，ResourceWarning按错误处理；仅使用本地合成模型。

实际旧源码验证以5983652提交的Core58模块生成自动提取和人工关联合成数据，再由当前Core59升级：161张原非元数据表和inode保留，生产者绑定及旧回执保留，空撤回表不凭空新增；迁移后分别执行撤回/重放验证，自动证据退出有效投影、关联知识保留另一来源。旧58新开连接拒绝59，拒绝后数据不变，当前59重复打开无变更；旧/新模块来源逐一核实。证据artifacts/packaging/withdrawal-core58-validation.json/txt及私有支架validate-withdrawal-core58.py绑定当前所有核心文件和支架摘要。不是包升级、真实提供方、容量或线上切换验收。


最终全量1931项运行、1918通过、13项既有可选环境跳过，ResourceWarning按错误处理（evidence-withdrawal-final-full-python-tests.txt）。首轮1926项出现6个失败，均为同一个继承测试仍匹配旧assertion_evidence查询字符串；改为匹配active_assertion_evidence后，继续保留原有4次批量读取和索引计划断言，并完整重跑通过。初轮日志evidence-withdrawal-full-python-tests.txt保留，不计作通过；最终全量纳入随后补齐的18项撤回专项，集合不累加。

另用本地合成数据走合法重审核流程：撤回人工关联来源，再只用剩余来源审核verified并重新采信。默认扫描与显式词法候选的L2/L3、语义召回均返回同一知识且证据只含剩余有效来源；两条物理证据仍保留。这直接验证有效证据读取，而非仅因needs_review或disputed提前过滤而得到空结果。证据evidence-withdrawal-shared-reassessment-tests.txt及私有支架validate-shared-withdrawal.py；不计入1931项Python发现数量。

包外收据artifacts/packaging/evidence-withdrawal-local-acceptance.json绑定当前全部核心模块/迁移、最终全量、18项专项、实际旧源58升级和共享证据重审核支架摘要。84的源码、安装包、收据SHA-256与封存值再次一致。当前只完成本地核心/工具增量，未构建新包、推送、安装、接入真实提供方或改动线上/Hermes；尚无界面撤回入口、历史贡献自动归属、自动恢复失败向量任务或容量通过证明，整体原型目标继续保持未完成。


## 知识详情中的贡献与撤回界面（Core59，本地增量）

L2知识详情和通过同一详情窗口打开的L3修订增加“贡献记录与撤回”。独立evidence-ui.mjs每页读取25条准确修订的贡献账本，显示来源修订、原插入情况、准确任务/条目/决定修订、撤回审计状态。平台原生命令但未绑定任务的贡献不冒称人工操作；历史归属未知、未绑定或已撤回条目不提供执行按钮。归属未知与无账本的保留支持单独提示，不把贡献次数当作独立来源数。

点击预览后检查贡献ID、准确知识/来源/生产者、审核与采信版本、完整共享群组和有效支持变化；阻碍/超限只显示说明。提交必须填写依据并点击明确的“确认撤回这次贡献并查实”。首次提交固定operation_id、preview_digest和依据，结果不明确时仅提供手动原样重试并锁定输入，不自动重试或重新生成标识；该状态保持在当前窗口内，关闭或刷新不会持久保存未确认请求。后台仍以贡献唯一撤回和新预览重检阻止重复逻辑效果。

当前窗口/页面代次限制异步响应和保留回调，关闭、切页或替换预览后的旧响应不覆盖当前内容。只验证通过的回执才显示成功并使列表/图谱待刷新；回执是历史记录，不代表当前已重新采信或查实结束。本地列表渲染异常不将已确认写入误报成未知请求。所有来源/任务文本使用textContent，不渲染外部HTML。新模块加入原静态资源白名单，复用已有登录会话、防伪令牌、范围和权限，不新增认证路径。

联调发现并修正：新执行wrong/uncertain反馈面对已有needs_review且仍带数值置信度时，追加新的needs_review/null修订并绑定新查实任务；原有needs_review/null且修订相同则保留幂等审查逻辑。旧操作回执仍按原回执重放，不补写或改历史。误关联暂停预览按准确目标修订读取审核，返回selected_review_revision，与全局review_revision并列；新撤回和原暂停界面据此区分“复用当前空置信度待复核”与“追加新修订”，不会把合法回执误报为结果未知。

新增15项前端边界测试覆盖准确修订/分页、历史与已撤回条目、HTML纯文本、畸形列表/预览/回执、明确确认、共享支持、固定重试、双击、迟到响应、已知冲突和全局/所选审核修订。原暂停界面补2项数值待复核/历史审核头回归。最终前端发现349项全部通过，无跳过（evidence-ui-final-frontend-tests.txt）。原生登录网站新增会话/CSRF合成验收：未通过防伪检查不能撤回；有效会话可读账本、预览、执行并重放原回执；模块静态地址实际返回JavaScript。网站专项30项通过（evidence-ui-web-tests.txt）。

浏览器以原生knowledge-ui、evidence-ui和真实本地合成Core数据库完成详情→账本→影响预览→填写依据→撤回→当前知识待复核/null置信度→账本已撤回审计流程，截图artifacts/plugin-migration/evidence-ui-withdrawn.jpg。专用回环预览包装器不含生产账号，未使用线上认证，也不替代原生网站的独立登录会话验收；只支持本地合成数据。浏览器截图后临时服务正常退出并清理库/监听，确认45131端口拒绝连接。截图不是线上页面或真实业务验收。


最终完整Python回归1933项运行、1920通过、13项既有可选环境跳过（evidence-ui-full-python-tests.txt），ResourceWarning按错误处理；前端349项及网站30项均是不同范围的验证，网站/专项已包含在完整Python发现中，不累加成总项数。当前数值待复核置信度清空由新增后端回归直接覆盖，之前Core59验收收据保持不变。

另从同一提交5983652的真实Core58源码生成合成数据并用当前增量重做升级/旧回执重放/撤回/重开拒绝验收，161张既有非元数据表保留（evidence-ui-core58-validation.json/txt）。新的包外收据artifacts/packaging/evidence-ui-local-acceptance.json绑定全部核心及界面文件、最终测试、截图、预览包装器和旧源迁移支架摘要；封存84源码/包/收据摘要再次一致。没有新包、安装、推送、真实模型调用或线上/Hermes变更。仍未完成关闭/刷新窗口后未确认请求的持久恢复、失败向量任务自动恢复、历史贡献归属和容量目标；整体原型继续未完成。
