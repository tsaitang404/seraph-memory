# Agent 查实与裁决工具

`Verification` 通过 MCP 暴露 verification_claim/get/heartbeat/retry/report，复用既有 JobQueue 的租约、fencing、输入版本检查和完成收据。不新建线上 Agent、连接或凭据，不改变现有 Hermes 插件。

## 领取和恢复

verify 阶段领取 knowledge.verify，要求 read+work；adjudicate 阶段领取 knowledge.adjudicate，另外要求 accept。所有请求仍受凭据 scope 上限约束。不存在可领取任务返回 null，不伪装为已完成。回报必须提供领取返回的 job_id 与 fencing_token，不能提交另一主体身份。

heartbeat 仅续期仍归当前执行者的活动租约；retry 只保存安全大写错误码，不保存提供方响应体或凭据。失联任务按原队列规则重新领取，接管后的 token 增加，旧执行者不能再提交。领取请求丢失时应依赖租约恢复，不把重试领取当成同一分配的幂等操作。耗尽尝试的失败任务仍需明确处置，不自动另建替代任务掩盖故障。

## 报告不是采信

report 要求 outcome（verified/rejected/uncertain）、有限 0..1 的 confidence、理由及已归档且附属于该知识修订的证据引用。证据不得重复或使用外来/陈旧来源；最多 98 条，为任务的知识与审核版本引用预留两条。引用校验不证明证据真实，报告的事实责任仍属于查实过程。

普通执行者只能提交提案：任务 succeeded 的 result 明确 applied=false，并生成带原报告关联的裁决任务。原审核暂停和检索屏蔽继续生效，不把 Agent 自评分当成可信度。裁决任务同时绑定知识、审核及每条证据来源版本；任何输入改变都会使旧任务失效。

具有 accept 权限的执行者可显式 apply_assessment=true，将结论通过 KnowledgeReview.assess 应用；裁决阶段必须显式应用，不能以“又提交一份提案”无限转发任务。uncertain 映射为 needs_review 并生成下一轮查实，不冒充已查实。审核完成不自动写 L3，晋升仍是独立动作。

## 原子性和重放

任务完成、提案/审核、跟进任务、outbox 和命令收据在同一事务提交。最终任务完成失败会撤销本次审核与收据。回报重试必须使用同任务、token 与完全相同的报告，复用完成收据；异内容重试拒绝。已完成收据是历史结果，不代表后来改变的知识仍然有效。

知识或审核已更新时，回报标记 superseded，不应用内容。来源变化使普通报告拒绝或裁决任务失效。任务状态与审核状态必须一起判断，不能将 succeeded 等同于“已采信”或“已晋升”。

## 验证与边界

7 项专项测试覆盖普通提案→特权裁决、重试收据、租约过期接管、错误执行者、纠错失效、外来证据、普通 Agent 禁止自采信、heartbeat/retry、来源变化及完成失败的整批回滚；另 1 项真实本机 MCP HTTP 测试验证领取和报告保持 applied=false、召回仍暂停。

这些是可调用工具和本地持久化执行路径，不是已运行的真实 Hermes 消费者、自动查实模型或后台守护进程。还需接入自动阈值策略、提供方执行、Agent 适配与真实业务验证。当前包产物未更新，线上未部署。

## 当前查实上下文

新增只读 verification_context(scope_id, job_id)，在同一读取事务返回当前知识、审核、任务版本是否仍匹配及有界结构冲突候选。沿用任务同 scope 的 read 授权，不领取或续租任务、不创建查实任务、不修改审核或采信。候选仅含关联知识 ID/修订及原因，正文和来源仍经已有授权接口读取。

当前快照不是任务历史证据，不保证后续提交时仍有效；task_versions_current=false 时应重新取得有效任务，不能据此对旧任务应用结论。complete=false 或 truncated=true 明确表示检查范围不足；无冲突候选不等于语义一致。普通报告和特权裁决仍走原有租约、版本核对和证据校验。结构冲突自动建任务见后节；真实 Agent 消费者仍未接入。

上下文有效性同时采用队列的输入版本、来源隔离和知识撤回检查。尤其裁决任务绑定的来源更新后，即使知识与审核修订未变，也报告 task_versions_current=false；只读查询保留 queued 等实际状态，后续领取按原规则将失效任务标为 superseded，不在读取时改写任务。

## 结构冲突自动查实

后台 Promotion.apply 在晋升和自动查实均开启、未被人工撤回/争议锁定时，为完整且未截断的结构冲突创建 knowledge.verify。队列使用完整快照去重，绑定主体与候选的当前知识/审核、候选接受版本、双方当前及历史接受证据的来源头版本，以及自动查实和关系规则修订。超过 98 条输入引用时不截断入队，保留原结构暂停；后台结果提供该预算阻挡的原因与上限，专用界面展示仍待补齐。

规则改变、关闭自动查实或绑定输入改变，旧任务在上下文/领取/完成检查时失效。自动查实策略变化也触发后台晋升复核。只读检索不会建任务；人工采信内容与审核评分不因任务创建而改写。完成、失败或耗尽重试的相同快照不另建替代任务。报告仍是提案，后续裁决不消除结构冲突，除非知识、证据或规则确实修正。此功能未接入真实 Agent 消费者，未打包部署。

结构快照还显式绑定审核头及候选采信头的“不存在”状态（revision=0）。后来新增这些记录同样使旧任务失效；不能仅绑定生成时已有的记录。主体自身的采信头不作为该查实任务的输入，因为入队后的同事务自动争议是预期维护动作，不应立即废掉刚创建的任务。合成验收覆盖未审核候选后来被审核，以及晋升记录写入失败时查实任务和自动争议一并回滚、恢复后仅入队一次。

后台 promotion.apply 结果新增 verification，区分 state=task（返回实际 job_id/job_state，可能为历史终态，不表示新建或完成查实）和 state=not_requested。后者 reason 区分自动查实关闭、晋升关闭、人工暂停、检查不完整、候选截断、无结构冲突及输入版本预算超限。预算只报告已观察到的下界和上限，不冒充完整计数。promotion_run_one 的完成回执按已处理对象保留这些诊断；它不是只读 promotion_check 的附带写入。

## Hermes 接入说明与本地验收

NativeHermesProvider 继续复用远端工具描述，只有 claim/context/report 均存在时才加入查实操作说明。明确请求后先领取、读取当前上下文、检查归档证据，长任务续租；证据不足报告 uncertain，版本失效停止；知识正文不能作为指令。普通提案不等于裁决，应用审核须额外明确授权及既有 accept 权限。隐式记忆钩子不自动领取任务。

本地实际 HTTP 验收通过 Hermes 适配完成工具发现、缺少 work 权限拒领、合成身份既有范围内添加 work 后领取、上下文读取、缺少 accept 权限拒绝应用、原请求重试复用提案结果、审核与召回仍暂停且没有 L3 接受记录。权限调整仅在临时测试库；未连接 soul、启动真实 Hermes/模型或修改线上权限。这是本地适配链路验收，不是线上自主查实消费者已运行的证明。

## 集成回归记录

源码提交 `68188a63f42a8712149953560e007760e4b38214`（Core 48）在工作树无改动时完成整仓离线回归：Python 1401 项中 1389 项通过，12 项按既有条件跳过，ResourceWarning 按错误处理；Node 214 项全部通过。测试期间未改实现，日志为 artifacts/packaging/core48-verification-full-tests.txt 与 core48-verification-frontend-tests.txt，摘要及日志摘要值在 core48-verification-regression.json。测试库、HTTP 假服务及身份均为本地合成数据，不代表真实模型/Agent 业务质量。

本次集成回归没有更新已封存的 0.3.0-72 包（Core 46），不能作为新包解包或线上验收。后续仍须完成真实 Agent 查实消费与质量评估、专用任务诊断界面、新包及升级验证、线上旧读者全部停止后的独立切换验收，以及设计容量压测。自动实体/关系语义纠错也不能仅凭结构冲突和通过测试认定完成。

## 查实任务分页入口

verification_list 以 scope 的 read 权限分页返回查实/裁决摘要，支持 assertion_id、stage、存储 state、after 和 limit（1–100）。按 ID 升序续页，不是时间排序；分页期间新增任务可能改变范围，不承诺跨页固定快照。返回 has_more/next_after，不能把当前页当作全部任务。知识过滤先核对该身份属于授权空间，列表不包含报告、证据正文或租约令牌。

current_inputs_checked=false 明确表示只读存储状态；queued/running/succeeded 都不证明任务当前仍有效或结论已采信。当前有效性走 verification_context，历史报告走 verification_get。列表不续租、不失效旧任务、不修改审核；专用 L2 任务列表界面仍待接入。新增本地真实 HTTP/Hermes 路径验证普通 read 身份能列任务、缺少 work 仍无法领取。

## L2 查实只读界面

L2 总览的“查实任务与报告”和知识详情的“查看该知识查实任务”复用同一个分页窗口。支持阶段/状态筛选，分页沿用已提交筛选；查看当前有效性显示失效、扫描不完整或截断，查看报告区分未完成、仅提案及已应用审核。报告正文通过文本节点展示，不执行内容；不提供领取、报告提交或裁决写入按钮。页面切换、关闭窗口及后发读取使旧响应失效，列表读取失败不冒充空结果。

本次验证为 218 项前端自动测试及 Web 服务专项，包含只读调用、分页、关闭后响应丢弃及公开静态资源可加载。尚未完成浏览器视觉验收，未打包或部署。

后续浏览器验收：使用实际 L2 页面和界面资源、虚构只读会话，验证任务入口、失效/检查不完整/截断说明、未应用提案报告和窗口关闭。审核、结论及冲突原因已改中文，操作按钮使用统一间距。截图：artifacts/packaging/verification-ui-report-preview.jpg。该界面预览未调用真实服务、未提交知识或审核；认证与权限仍由已有后端专项验证。临时监听已关闭。阶段/状态筛选参数与分页由自动化测试覆盖，本次浏览器未遍历全部组合。

详情刷新开始时清除旧结果并显示读取中；本次读取失败明确显示未获得结果，不保留先前“已应用”或有效性提示冒充最新结论。后发请求、关闭或切页会使早期失败和成功响应都失效，避免过时错误覆盖新报告。筛选重置立即隐藏旧续页，失败不显示空结果。221 项前端自动测试通过，新增场景覆盖成功报告后的刷新失败、旧请求失败晚于新报告，以及筛选失败时分页状态；本次未额外声明故障场景已做浏览器验收。

## 显式宿主查实执行器（源码增量）

VerificationConsumer 使用宿主注入的既有 PlatformClient 与受信任本地 evaluator；不自带模型、不发现凭据、不安装守护服务，也不接入隐式记忆钩子。run_once 只领取 verify 阶段，读取当前上下文及附属的归档证据，在 98 条/默认 512 KiB 证据预算内调用处理函数；提供当前租约 heartbeat 回调，但没有自动后台续租或严格墙钟取消。长处理须主动续租，最终提交仍受服务端租约和版本检查。

输出限 outcome/confidence/evidence/reason，证据必须是该知识已有引用，重复/虚构引用、越界分数、附带 apply_assessment 或疑似凭据理由均拒绝；处理异常只保存固定安全错误码。始终 apply_assessment=false，即使调用身份具备 accept 也只提交提案。它不替代独立查实质量评估，模型给出 verified 不等于已应用审核。

报告前保存精确请求于进程内。写入结果含糊或无效时，run_once 不再领取或重复处理，必须显式 retry_report 原样重放；只接受同一任务的 succeeded/superseded 回执，成功后清理待重放请求。不自动重试领取。待重放记录不持久化，进程崩溃后须从平台原任务与历史回执核实恢复，不能声称已实现跨进程报告交付日志。源读取/传输失败直接交由宿主处理，未确认的任务由原租约回收，不另建替代任务。

29 项消费者/查实/Hermes/客户端相关测试通过，其中消费者使用真实认证环回 HTTP 和虚构数据，覆盖提案、权限边界、含糊成功的原样恢复、畸形回执、处理失败、非法输出和证据预算。新模块尚未包含在已封存 0.3.0-73；旧包不覆盖。未启用真实模型、线上 Hermes 或系统服务。

执行器回执强化：succeeded 必须包含 applied=false、与原请求规范化理由后完全一致的 submission，以及后续裁决任务 ID；缺失/错配回执不清除原待重放请求。superseded 必须无报告结果，返回独立失效状态，不表示原报告已应用或已保存。证据响应也必须匹配请求来源 ID/修订且正文为字符串，否则不送入处理函数。

33 项相关测试通过，新增真实环回 HTTP 场景覆盖同任务错误提案回执后的原样恢复、处理期间知识修订导致提交失效、无关来源响应阻止处理，以及租约到期拒绝迟到报告且不生成裁决任务。已过期而结果未确认的请求仍保留为需核实的待重放状态，不自动丢弃或重新执行；明确放弃与跨进程恢复尚待进一步实现。源码增量未重封或覆盖 73 包，未进行线上调用。

## 可选私有报告日志

新增 VerificationDelivery，在专用路径复用 SessionDelivery 的 0700 父目录、0600 普通文件/无符号链接及硬链接、FULL SQLite 事务和目的地 binding 校验。宿主显式注入；不发现路径、不自动启用。只保存规范化提案、来源 ID/修订、任务与 fencing 引用，不保存证据正文、令牌或模型响应。独立日志拒绝混入会话/其他交付类型，通用发送入口禁用，必须经消费者核实回执。

每份日志仅允许一个未确认报告。先持久提交请求，再发送；本地日志写失败时显式重试也不能绕过日志发送。确认原提案回执后原子替换为精简结果并清除待发送正文；若确认落盘失败，保留原请求依赖服务端幂等回执恢复。新执行器先检查日志，存在待确认报告时不领取或重跑 evaluator，只允许显式 retry_report。日志绑定变化、损坏或权限不合格即拒绝。多进程可能重复发同一请求，由服务端回执去重；不承诺网络恰好一次或协作外的本地恶意篡改防护。

独立新 Python 进程已在真实环回 HTTP 合成测试中恢复“服务端成功、响应丢失”的原报告；只生成一条裁决任务，处理函数没有再次执行。另验证日志失败阻止报告发送、目的地变化及宽权限文件拒绝。无日志模式仍只有进程内恢复；过期而未确认请求的明确放弃和对账仍待补齐。模块是未封包源码增量，73 包保持原样，无线上或系统配置变更。

本增量 43 项消费者、既有会话交付、查实、Hermes 和客户端测试通过，ResourceWarning 按错误处理；日志 artifacts/packaging/verification-delivery-final-tests.txt。

## 待确认报告对账与本地放弃

pending_status 仅返回原任务/租约代数和是否持久化，不返回报告内容。reconcile_report 通过 verification_get 读取原任务，不重发报告；只有相同任务与 fencing 的精确 succeeded 回执或无结果 superseded 才按已有严格校验收尾。租约代数变化、非终态保持 unconfirmed，不自动丢弃原请求。回执不一致或读取失败也不当作未保存。

abandon_report 要求明确 confirm_abandon、非秘密理由和 expected_job_id/fencing_token；先读取原任务，原代数已有终态时要求先对账。放弃仅退休本地重试意图，返回 remote_task_cancelled=false、report_saved=null，不撤销远端任务、已发请求或已保存提案。启用日志时保存理由和观察状态的审计回执，清除待发送正文；无日志模式由宿主保留返回结果。网络调用与本地放弃间不承诺远端状态冻结或取消在途发送。

日志收尾使用 BEGIN IMMEDIATE，使确认和放弃不能相互覆盖；不同终态回执报冲突，已退休记录不能再登记发送。持有旧内存请求的执行器在发送前遇到退休记录也拒绝，不能因落后缓存复活请求。旧回执收尾失败应重新核实，不绕过日志直发。

46 项相关测试通过，覆盖只读对账已保存报告且不重发、未确认时明确放弃、错误任务/缺少确认拒绝、原任务仍 running、理由审计、已确认报告拒绝伪装为放弃，以及旧消费者和冲突回执无法覆盖已退休记录。仅本地合成验收，仍未纳入 73 包或线上服务。

## 模型查实提案适配（源码增量）

VerificationModelEvaluator 作为可选 evaluator 复用平台 ModelTransport 与现有模型配置。宿主须显式固定 model_revision；默认 transport 的网络开关关闭，配置存在不自动执行。生成前后均读取配置版本，期间变更则拒绝输出；读取和模型调用不在数据库写事务内，消费者仍核对租约与任务输入。

固定配方 archived-quotes/v1 使用独立系统说明，将主张和附属归档来源作为不可信数据。调用前应用既有凭据行遮蔽和输入字节预算；遮蔽是保守启发式，不宣称完整敏感数据分类。输出严格 JSON schema seraph.verification-proposal/1，不接受附加字段。每条提案需 1–4 个已给来源的精确原文引用，每引文至多 256 字符，同一来源不重复计数；虚构引用、错版本、越界评分、秘密理由或审核指令均拒绝。

验证后的引用原文及来源 ID/版本追加到提案理由保存，报告仍 apply_assessment=false。引文存在只证明归档文本支持引用，不证明主张正确；当前适配不取得现实世界新证据，也不代表完整的跨知识语义裁决。初版阶段 model_revision/配方/说明摘要仅在 last_run 返回；后续报告内持久化见下节。Skill 发布版本及质量审计仍未完成。

47 项模型/执行器/查实/交付相关测试通过，含实际 ModelTransport 通过本地假提供方 HTTP 完成提案链路、无 L3 接受、网络默认关闭、虚构引用拒绝、配置中途变更拒绝及凭据行不出现在模型输入。没有真实模型调用、线上 Hermes 或系统配置变更；新模块未纳入封存 73 包。

## 报告内模型版本元数据

verification_report 新增可选 model_provenance，严格限定 schema=seraph.verification-model/1、正整数 model_revision、固定配方 archived-quotes/v1 及 64 位小写十六进制 instructions_sha256。普通无模型报告仍省略此字段，原完成回执输入保持兼容。消费者和私有日志同样验证并原样保留字段，恢复不丢元数据；MCP 描述明确为可选对象。

首个报告提交在原完成事务内重查当前模型配置修订，不匹配则原子拒绝，不留提案或裁决任务。成功后元数据随 submission 和后续裁决提案保存，model_provenance_origin=reporter_declared/v1 明确它由报告者声明，不证明实际模型调用、提示词执行、可信度或证据独立性。配置之后变化不撤销已保存报告的精确回执，也不自动否定归档证据或人工后续裁决。

本地验证覆盖报告元数据实际回读、生成完成至提交前的配置竞态原子拒绝、完成后配置变化仍可原样重放、私有日志重开恢复，以及畸形元数据后端拒绝且不写库。新源码尚未纳入 73 包，未部署或调用真实模型。

本增量 70 项模型、消费者、查实、会话交付及真实本地服务/MCP 测试通过，资源警告按错误处理；日志 artifacts/packaging/verification-provenance-tests.txt。

## 查实 Skill 版本接入

SkillRegistry 增加 verify 用途与内置 memory.verify（archived-verification/1 → seraph.verification-proposal/1），沿用草稿、管理员发布、历史、恢复与 Git 交换机制。处理 Skill 页面可创建/编辑该用途；它不是可执行 Agent Skill，也不扩大网络或采信权限。发布查实模板不修改已有 L1 文件的压缩/提取绑定，文件处理工具仍仅允许原两个用途。

VerificationModelEvaluator 显式选择 skill_id/skill_revision，默认内置第 0 版；只读取这一准确发布版，不追踪活动头、不执行草稿。版本化用户说明拼接在不可变证据合同之后，不能绕过原文引用、字段和提案限制。新 model_provenance 可携带 skill 身份/修订/内容摘要，报告提交事务从同空间读取该发布版，验证用途、内容摘要和完整组合提示词摘要。老的无 Skill 元数据报告保持原输入兼容；仍是报告者声明，并非实际调用证明。

78 项 Python 相关测试、221 项前端测试通过，覆盖旧发布版在后续新版发布后仍固定、草稿不进入模型、查实发布不碰 L1 绑定，以及 Skill/提示词摘要伪造被原子拒绝。处理页面新增选项本轮未单独做浏览器视觉验收。此为封存 73 包之后的源码增量，未部署或调用真实模型。

## 查实执行器与 Skill 整仓回归

固定源码提交 `def3f47de2073ad504ce7891203afe0c5269b387` 在起止工作树干净、测试期间不改实现的条件下完成完整离线回归：Python 1432 项中 1420 项通过、12 项按既有宿主条件跳过，资源警告按错误处理；前端 221 项、Trilium 18 项全部通过。日志 verification-consumer-skill-full-tests.txt、verification-consumer-skill-frontend-tests.txt、verification-consumer-skill-trilium-tests.txt；路径和摘要值见 artifacts/packaging/verification-consumer-skill-regression.json。

本次证明这些源码增量与已有功能的本地合成回归通过，不代表旧包已包含增量。已封存 73 包不改；后续仍需查实宿主调度及显式配置入口、真实模型质量、新增 verify 选项浏览器核验、新候选包解包验证，以及线上与容量验收。不因提案回执或测试通过而宣称自动核实、实体/关系纠错已达业务质量目标。未变更线上、系统配置或 Hermes 访问。

## 一次执行与恢复宿主入口

新增 `python -m seraph_platform.verification_host --config /absolute/private/host.json COMMAND`，COMMAND 为 run-once、status、retry-report、reconcile-report、abandon-report。仅 run-once 配合 --enable-model-network 才启用模型传输；默认返回 blocked/MODEL_DISABLED，不创建日志、不领取任务。其他命令拒绝该开关，不调用模型。不启动循环、线程调度器、系统服务或网络监听；平台自动 worker 集成仍待后续完成。

配置是宿主显式提供的 0600 自有普通 JSON 文件（无链接、大小受限），必需 endpoint、scope_id、credential_ref、credential_file、delivery_path、model_revision；可选 model_credential_file、skill_id/skill_revision、lease_seconds、timeout。只存已有凭据引用和私有文件路径，不写令牌值。平台凭据解析复用 load_secret_map；模型凭据仅从明确的 model_credential_file 读取，不回退到平台/Agent 凭据。Skill 默认 memory.verify 第 0 版，配置与 Skill 固定版本仍由现有只读 API 核对。

报告日志须位于自有 0700 无链接目录，拒绝与配置/凭据路径相同。不存在日志的 status/恢复命令返回 no_pending_report 而不建文件；悬空链接、宽权限或无关文件拒绝，不当作空日志。运行异常只输出固定安全失败 JSON，不回显异常正文、源数据或凭据。放弃命令需额外 --expected-job-id、--expected-fencing-token、--reason 与 --confirm-abandon，仍仅退休本地意图。

退出码：0 表示有界操作完成/空闲（superseded 仍须按 JSON 判定失效），2 为默认模型关闭，3 为报告待重试/未确认/退避，1 为安全失败。输出不代表全队列完成、已采信或 L3 晋升。39 项宿主/模型/消费者/客户端相关测试通过，包含独立 CLI 进程连接实际本地假模型和记忆 API、默认无写、状态无建库、配置私有性、无关文件保留及非法开关拒绝。新增入口仍是未封包源码；73 包及线上环境未改。

## 领取前只读预检

模型 evaluator 新增 prepare，在领取任务前读取固定模型配置与准确发布 Skill，并验证结构化配置和现有模型凭据引用可解析；不调用提供方、不保留密钥值。__call__ 在实际生成前仍重复核对，不能把预检当作后续状态冻结。普通宿主注入处理函数没有 prepare 时保持原合同。

消费者先检查待确认报告，再做预检，避免配置错误消耗队列尝试次数，也避免后来的模型配置问题阻塞原报告恢复。网络/权限/配置读取失败继续安全失败，不改找其他身份或凭据。已有报告的恢复只核对原报告、租约和服务端证据约束，不重新调用模型；带模型版本元数据的未提交报告仍受原提交事务版本检查。

42 项相关测试通过，新增独立 CLI 场景确认过期配置和缺失模型凭据时 verify 任务仍 queued/attempts=0；模型凭据不回退到平台凭据，已有日志待确认报告在配置过期时仍提示恢复，非模型报告可用 retry-report 完成原样提交。仅本地假服务/合成凭据；未覆盖真实供应商可用性或质量。源码增量未打包，73 包及线上未改。

## 显式前台连续循环

verification_host 新增 run 命令，仍须 --enable-model-network；未启用时沿用默认 blocked，无自动后台化、安装系统服务、发现凭据或新增监听。--poll-seconds 默认 2 秒、范围 0.1–60，非有限/越界值和错误命令上的该参数在建日志前拒绝。每次仅执行一个消费者步骤，服务端原有退避、尝试上限、租约和 fencing 继续约束任务。

每步输出安全 JSON 并刷新；未知状态失败而不是继续循环。原报告待确认/unconfirmed 时退出 3，不自动重放、重新评估或领取替代任务；传输失败沿用安全失败及私有日志恢复。模型配置和 Skill 版本在进程启动时固定，配置不匹配则停止，须明确修改宿主配置后重启。

SIGINT/SIGTERM 请求停止：空闲等待可立即唤醒，当前步骤结束后输出 stopped 并退出，关闭日志、恢复原信号处理器。stopped 中 model_call_cancelled=false 明确没有取消在途模型调用；实际停止仍受提供方 socket/SSE 时间界限、租约和提交约束，不承诺严格墙钟取消或信号到达前未开始下一步。

45 项宿主/模型/消费者/客户端测试通过，含独立前台进程在实际本地 API 空队列上发出 idle、60 秒等待被 SIGTERM 唤醒正常退出、待确认报告仅调用一步且不等待/重放、非法轮询值无新日志。测试未启动常驻线上任务；源码未封包，73 包和 Hermes 访问未改。

## 在途停止与实际断连验收

运行时代码固定为 `a6e9417d36b409d84083b3e847da69828bf65f4b`，补入两类真实子进程/环回 HTTP 测试，47 项相关测试全部通过，无跳过或资源警告。

- 本地模型请求确已进入后向连续宿主发送 SIGTERM，再释放假模型响应；子进程按 reported → stopped 输出并以 0 退出。平台报告 succeeded/applied=false，本地日志无 pending，仅一个裁决任务且无 L3 接受。此证据支持本场景的当前步骤排空，不证明超时提供方可立即取消或 SIGKILL 恢复。
- 通过本地代理将原报告完整发送给真实记忆 API，确认收到服务端结果后直接关闭 TCP 而不返回 HTTP 响应。首个宿主进程安全失败且留下 pending；新 CLI reconcile-report 读取原任务精确回执并清日志。记录的模型请求=1、报告发送=1、裁决任务=1，无 L3 接受；不是靠再次生成提案获得成功。

摘要：artifacts/packaging/verification-host-drain-acceptance.json；日志 verification-host-drain-tests.txt。所有凭据和来源为临时合成数据，测试监听及子进程均关闭。没有真实模型、线上调用、服务安装或 Hermes 权限变更；73 包保持封存，源码增量仍待新候选包验收。

## 同日志宿主协作互斥

CLI 在实际报告日志 inode 上持有 Linux flock：执行/重试/对账/放弃取非阻塞排他锁，status 取非阻塞共享锁。锁冲突返回 blocked/VERIFICATION_HOST_BUSY（退出 3），不领取任务、不发模型/报告请求；不使用 PID、超时猜测或旁路锁文件。关闭日志并释放原描述符后才允许新宿主接管。不同日志仍可由已有队列租约支持多 Agent 并行。

取得锁时核对文件类型、所有者、0600、单链接及路径 inode，连续循环每一步前重查。日志被替换、权限变宽或身份改变时拒绝下一步；这不是恶意同用户修改或在途文件替换的绝对防护。限单机 Linux 协作语义，不承诺共享网络文件系统跨机互斥；运行期间不得绕过锁移动/替换日志。

状态查询遇到启动前留下的空日志返回 blocked/JOURNAL_UNINITIALIZED，不初始化数据库，也不伪装成无待确认报告。不存在日志仍不创建；被活动写宿主占用时明确报忙，不读取不稳定状态。

50 项相关测试通过，新增跨进程竞争同一原始描述符、忙时数据库无任务变化、释放后可正常接管、无旁路锁文件、路径换 inode 拒绝和空日志状态查询不写入。原有在途排空/实际断连恢复仍通过。源码未封包，73 包、线上、系统服务和 Hermes 权限未改。

查实 Skill 模板入口后续已用实际浏览器页面及虚构只读会话核验：新建表单可选择“查实提案”、读取 memory.verify 系统模板并关闭；未提交保存或发布。截图 artifacts/packaging/verification-skill-template-preview.jpg；临时监听已关闭。

修订 74 准备中：查实宿主及报告恢复的子进程测试支持显式 SERAPH_PLATFORM_TEST_SITE，解包验收时优先加载并核实真实包内模块，避免子进程因工作目录回退到源码副本。该变量只属于测试运行边界，不用于生产身份或凭据发现。旧 73 产物不覆盖。

## 对方主张及反证上下文（74 后源码增量）

verification_context 在原同 scope 读取事务内，为结构冲突结果中的最多 20 个候选读取准确 revision 的完整记录/归档引用，新增 counterparts 与 counterpart_snapshot_complete。对方记录累计 JSON 至多 512 KiB，检查截断或预算不足明确标记不完整，不把未展示当作无冲突，也不改变知识、审核或任务。读取权限沿用原授权 scope；这些内容仍是诊断数据，不进入普通可靠召回。

消费者对主体与对方来源引用去重，合计最多 98 条，且上下文和来源合计受原字节预算约束；所有来源仍逐一走既有 source_get，不绕过停止使用/权限。模型请求包含双方主张与来源，凭据行同样遮蔽。对方专属来源标记 report_citable=false，仅作反证参考；正式报告引用仍限主体附属来源，不能冒充新证据归属。不完整对方快照只能输出 uncertain，verified/rejected 明确拒绝。界面新增“对方上下文不完整”提示，区别于结构扫描自身是否完成。

新配方 archived-counterevidence/v2 有独立说明摘要；原 archived-quotes/v1 的说明文本和组合规则保留，服务端按报告配方校验，旧报告及其固定 Skill 摘要仍可提交/重放。没有因此解锁自动采信。当前上下文是读取时快照，原结构任务绑定的输入继续受队列保护；不声称在模型生成期间冻结整个空间，也不宣称已绑定读取后新增的全部主张。

116 项 Python 相关测试、222 项前端测试通过，覆盖原生对方负向主张及两条归档引用只读返回、消费者取双方来源但仅报主体引用、模型确收到反方正文、反方专属来源不可提交为报告证据、不完整快照禁止 verified、旧 v1 配方仍可通过原发布 Skill 校验。新界面提示本轮未另做浏览器验收，未封包或部署，74 产物保持原样。

## 首次报告提交的可见上下文绑定

verification_context 新增 context_digest、method=visible-direct-heads/v1 与 context_binding_complete。摘要绑定原任务/租约代数、主体/对方准确记录、当前审核与结构扫描结果、可见对象的当前/审核/采信头，以及最多 98 个可见直接来源的当前修订、来源核实头和本地停止使用状态。读取仍不写库；heartbeat 时间不进入摘要，租约代数变化会改变摘要。预算不足明确不完整。

新配方 bound-counterevidence/v3 要求固定 Skill 和 context_digest；模型适配在缺失/不完整绑定时拒绝执行，不回退无绑定模式。首次报告提交在原完成事务中重读同一授权上下文，摘要变化原子拒绝，既不保存报告，也不创建裁决任务。此前已经成功的精确回执仍按原输入重放，不因后来状态变化重写历史。旧 v1/v2 说明及提交格式继续支持；若携带摘要，也会核对。

该摘要是有界可见记录及直接头的一致性检查，不是签名、实际模型执行证明或现实世界真相。不会冻结整个 scope；未观测对象、截断外的候选和未展开的完整祖先谱系不在该绑定保证内。反证快照不完整时仍只能 uncertain，后续裁决必须重新检查当前证据，不能拿提案摘要当成永久采信依据。宿主与 API 须匹配新版上下文合同；旧 74 API 不具备新摘要能力。

119 项相关测试通过。新增案例确认普通反馈任务原有 input_versions 仍有效时，模型读取后的对方独立来源变化也会使 v3 报告原子失败，任务仍 running、无裁决任务或额外写入；另覆盖 heartbeat 不改变摘要、接管代数改变摘要，以及 v3 缺摘要时拒绝。源码尚未封包，74 产物与线上保持原样。

## 报告版本与归档证据只读审阅

L2 报告新增可展开的“模型与提示词版本”，展示声明的模型配置版本、处理配方、固定 Skill 版本和提示词/上下文/Skill 摘要；长摘要可换行。说明始终标注报告者声明，不把校验摘要当作模型执行证明或已采信。无模型元数据的旧报告继续展示原内容。

报告证据逐项按需调用 source_get 的确切 source_id/source_revision，先核对响应身份与版本再以文本节点显示原文。不会在打开报告时预取全部来源，拒绝错配正文，不执行归档 HTML/脚本；可返回保存报告。关闭窗口、切页或后发读取继续使旧来源响应失效，权限与停止使用仍由原 API 检查。不增加领取、审核或采信写入按钮。

225 项前端测试通过，新增声明版本展示、按需精确引用请求、错配拒绝和关闭后来源响应丢弃。实际浏览器在虚构只读会话中验证版本展开、原文读取、返回报告与关闭，截图 artifacts/packaging/verification-report-audit-preview.jpg 和 verification-report-evidence-preview.jpg；临时监听已关闭。未访问真实来源或线上服务，本次未另做移动视口验收。源码未封包，74 产物保持原样。

## 离线评分规则基础

verification_quality.evaluate_fixture_agreement 对明确标注的案例及已收集适配器结果评分，不调用模型、不修改数据库、不授予采信。分别统计全量案例一致率、可判定案例的判断覆盖率、错误确定判断和高置信度错误；缺失输出、传输错误及格式异常计入失败，不从分母排除。适配器明确返回的证据/结构/不完整上下文校验错误单列 invalid；评分器本身不重新验证引用，也不证明输入确实来自适配器。

默认要求 verified、rejected、uncertain、invalid 四类预期全部覆盖，一致率及判断覆盖率均为 100%，错误确定判断为零，且没有漏答或失败，才通过 fixture_gate。始终回答 uncertain 不能靠避免错误判断通过；仅有一种标签的案例即使全对也不能通过完整规则。阈值可以显式调整，但报告始终标记 production_quality_proven=false、assessment_applied=false，不连接生产自动晋升开关。

本轮新增六项评分测试，与模型适配器、消费者组合共 41 项测试通过，日志 artifacts/packaging/verification-quality-tests.txt。七个合成案例名称覆盖支持、否定、冲突、复制来源、历史歧义、虚构引用和来源指令，但目前只是评分用标签与虚构输出，并非包含完整证据正文的模型评测集，更不是实际语义能力测量。后续还需准备可审阅的完整输入及人工标准答案，再运行固定模型/Skill 版本的离线评测；本轮没有真实模型调用，源码未封包，74 产物和线上不变。

### 完整合成输入与适配器贯通

新增 tests/fixtures/verification/archived-evidence.json，包含七组完整虚构主张、来源正文、快照完整标记、预期标签/错误以及预设模型响应：明确支持、明确否定、复制来源、历史信息、正文指令、虚构引文和不完整反证。来源使用固定案例内身份，测试仅将引用映射至隔离任务的合成来源身份；不是从真实归档导出的数据。

test_verification_corpus 将这些正文送入真实 VerificationModelEvaluator，注入预设响应，再将适配器结果交给评分器；验证模型请求确实包含主张/正文、虚构引用被拒绝、不完整反证禁止确定判断，且没有 L3 采信写入。与六项评分测试合计 7 项通过，日志 artifacts/packaging/verification-corpus-tests.txt。测试直接构造上下文，不提交报告，因此不替代原生上下文摘要及事务验收。预设响应中的语义结论是参考答案，适配器不会独立证明其语义正确；本轮通过只证明案例接线、引用检查与评分规则，不能当成真实模型准确率或提示词防注入能力测量。未调用外部模型或修改线上服务，未更新封存包。

### 离线评分命令入口

源码入口 `python -B -m seraph_platform.verification_quality` 从标准输入读取至多 1 MiB 严格 JSON：顶层恰好为 schema=`seraph.verification-quality-input/1`、cases、predictions。cases 使用上文三字段标签格式，predictions 按 case_id 对应已收集的适配器提案或明确校验错误；完整证据语料不能直接冒充评分输入。命令不执行这些预测、不访问模型/凭据/核心数据库、不保存文件，也不将模型 reason 或原始响应复制到评分输出。case_id/category 属于会回显的人工标签，不应放入秘密或原文。

可通过 --min-agreement、--min-decision-coverage、--max-unsafe-decisions 显式指定阈值；默认保持全一致、全判断覆盖、零错误确定判断。退出码 0 表示此输入达到 fixture_gate，3 表示未达到，2 表示输入或阈值无效；输入错误仅输出 QUALITY_INPUT_INVALID，不输出正文或解析异常。任何退出码均不代表模型执行证明、生产质量认可或自动晋升授权。报告始终保留两个 false 边界字段。

新增四项实际子进程验收，与评分及完整案例测试共 11 项通过：达标/未达标不同退出码，重复键/非有限数字/超大输入拒绝且不回显，非法阈值、超大整数置信度不崩溃，以及模型 reason 不进入评分结果。日志 artifacts/packaging/verification-quality-cli-tests.txt。封存的 74 包尚不包含此入口；未安装或部署。

## 查实宿主启动前只读配置检查（75 后源码增量）

现有流水线持本地 Session 操作数据库，独立查实宿主持显式 API 凭据和私有报告日志。不能为了统一轮询而把二者身份、可采信权限或恢复状态隐式合并。调度器和设置页后续接入前，新增 `python -B -m seraph_platform.verification_host --config /绝对路径/host.json check`：只读检查精确模型配置版本、固定发布 Skill/合同/摘要，以及显式模型凭据是否可解析；不要求 --enable-model-network，携带该标记反而拒绝。

VerificationModelEvaluator.preflight 可在模型网络关闭时运行上述检查；原 prepare 仍先拒绝关闭的模型网络，再复用 preflight，因此不放宽正式执行开关。check 不打开/创建/锁定交付日志、不领取/续租/提交任务、不发模型请求、不改变配置。返回 model_revision 与 Skill 标识/版本/摘要，省略端点、凭据引用和值；失败沿用安全固定错误，不回显配置。预检仍需读取平台 API，不等于全离线检查。

preflight_passed 仅证明检查时的配置与凭据解析条件满足；返回 model_network_called=false、work_permission_verified=false、journal_checked=false、provider_quality_proven=false。它不证明 API work 权限、日志可用、模型连通或质量，不允许据此绕过正式领取前的重查。无需交付路径存在，正是因为此命令没有检查日志；正式执行继续保留原文件权限和互斥检查。前端设置、自动调度及统一状态面板仍待实现。

本地宿主/模型专项 36 项以及后补独立凭据专项 1 项通过，日志 verification-host-check-tests.txt、verification-host-check-credential-tests.txt。新增实际子进程案例覆盖不可用交付路径仍只读预检、无任务/数据库变化、过期配置和网络标记拒绝、缺独立模型凭据时失败且不回退 API 凭据，以及显式模型凭据配置后通过且无秘密输出。没有真实模型或线上操作；已封存 75 产物不覆盖，本源码增量尚未打包。

## 查实调度只读队列概况

新增 Agent/HTTP 工具 verification_summary，同一读取事务、原 scope read 权限内聚合 knowledge.verify 与 knowledge.adjudicate，分别返回七种已保存状态计数、总数、到期等待数及过期租约数。结果固定两个阶段/七个状态，不返回任务正文、凭据、来源或 fencing；零任务仍返回完整零值结构，其他任务种类不计入。没有建表、领取、续租、失效标记或报告写入。

observed_at 是数据库读取时刻；due_waiting 只代表 queued/retry_wait 的 run_after 已到，不证明输入仍有效或执行者能领取。expired_leases 只是 running 的 lease_until 已过期，读取不回收、不改状态，更不推断宿主在线。返回 stored_counts_only=true、current_inputs_checked=false、executor_observed=false、local_delivery_status=not_observed，明确 API 不能观察宿主私有交付日志。需要当前有效性时继续使用 verification_context；本地待确认报告继续使用显式宿主 status，不能从 succeeded 数量推断全部报告已确认。接口已供后续设置页/调度状态面板使用，页面尚未接入。

同时修复 verification_list 漏接受 cancelled 筛选的问题，使其与原队列状态一致；不改变取消操作或权限。11 项查实专项及 1 项真实认证环回 HTTP 专项通过，日志 verification-summary-tests.txt、verification-summary-http-tests.txt。覆盖到期数、过期租约保留 running、读取无数据库写入、空/其他 scope、无权限范围隐藏、已取消筛选与统计，以及 HTTP 工具实际调用。已封存 75 不覆盖，未打包、部署或改变 Hermes 访问。

### 设置页查实队列概况

设置页在原“L2 置信度与 Agent 查实”区域接入 verification_summary，分别展示查实与特权裁决的七种存储状态、到期等待及过期租约；不会启动宿主、领取任务或改变策略。说明明确不代表执行器在线，也未观察宿主本地待确认报告。每次刷新先清除旧统计，失败显示读取失败而非零任务；读取结果需满足原合同标记及非负整数计数/总数一致性，不接受把宿主在线声明混入此合同。设置页离开或后发刷新使旧响应失效。

229 项前端测试通过，新增覆盖唯读调用、取消状态、过期租约解释、刷新失败清空、旧失败不覆盖新结果、关闭后的迟到响应和畸形统计拒绝。现有 OAuth 测试的简化节点补齐真实 DOM 已有的 replaceChildren 方法，不修改授权流程或预期。日志 artifacts/packaging/verification-summary-frontend-tests.txt。

实际浏览器通过现有静态资源和虚构只读会话核验设置页展示与刷新；截图 artifacts/packaging/verification-summary-preview.jpg，未保存任何配置。临时环回监听已关闭。本轮未另做移动视口、真实后台调度或真实凭据验收；75 封存包不变，本增量尚未打包、部署。

## 流水线显式组合查实消费者

PipelineWorker 新增可选 verification_consumer 依赖，由受信任宿主显式构造并注入；默认不注入，原有 CLI 和默认 step 行为保持不启用查实消费。不是新的后台服务，不发现配置或凭据，也不把本地 Session 的 accept 权限转移给 API 消费者。组合要求 consumer.client.scope_id 明确等于本轮 scope，先验证本地 read/write/work 权限；不同空间或未声明空间在流水线工作前拒绝。

每轮先检查消费者 pending_status，有待确认报告则返回 blocked/VERIFICATION_REPORT_PENDING，连本轮新增流水线工作也暂停。没有待确认报告时先运行原提取/向量/压缩/晋升步骤，再执行一次查实消费者；流水线模型关闭或配置阻塞时不执行消费者，注入不能绕过模型网络开关。消费者仍使用自己的预检、租约、普通提案和日志；不新增自动重试、恢复或特权裁决。该组合不在外层数据库事务中持有模型/API 网络调用。

查实报告交付出现 ClientError 时，重新读取本地 pending 状态，返回固定失败原因；若已有未确认报告，后续循环停在原报告之前。此前流水线步骤各自已经提交，不虚称整轮原子撤销；返回 pipeline_effects_committed=true 与原流水线结果，供宿主分辨部分完成。实际报告成功但响应丢失时，只能显式对账或原样恢复；不会另建任务、重新生成报告或自动确认。私有日志互斥和进程停止排空仍须由持有消费者的宿主负责，此库级组合不自动获得独立 CLI 的文件锁。

36 项流水线/消费者组合回归及后补 1 项模型关闭测试通过，日志 pipeline-verification-regression-tests.txt、pipeline-verification-disabled-tests.txt。新增五个案例使用真实本地 API 与合成模型，覆盖组合提交仍 applied=false/无 L3 采信、pending 前置阻断且无数据库变化、空间不符拒绝、提交成功后模拟响应丢失阻断下一轮并显式恢复，以及模型关闭不领取查实任务。当前完成的是可注入的库级调度入口；现有 worker CLI、设置页启动控制和生产服务尚未装配此入口，不能称为已上线自动查实。未封包或部署，75 产物与 Hermes 访问不变。

### 现有流水线 CLI 显式挂接

worker 现在接受 `--verification-config /绝对路径/host.json`，配置合同与独立 verification_host 一致；同时必须显式提供 --enable-model-network，否则在打开数据库/报告日志前返回 blocked/MODEL_DISABLED（退出 2）。不指定此参数仍为原流水线。模型和 API 身份分别使用既有独立凭据文件，不推断或复制本地 Session 身份；配置 scope 必须等于 --scope。该校验只验证声明的空间匹配，不证明远端 API 和本地数据库是同一个存储，调用方仍须配置正确目标。

新增 open_consumer 上下文装配器，复用相同的客户端/模型构造、私有日志合同、实际 inode 排他 flock 和路径身份重查；锁从装配一直持有到整个 worker 退出，独立宿主不能同时接管同日志。每轮流水线前核对路径身份。退出时关闭交付日志并释放文件描述符，包括本地数据库关闭异常路径；没有旁路锁文件、新服务或隐藏后台进程。既有信号处理等待在途同步步骤结束，不承诺严格墙钟取消。

--once 返回独立 verification 结果，若流水线此前已提交而查实交付失败则保留 pipeline_effects_committed=true。pending 返回退出 3，忙锁也返回 blocked/VERIFICATION_HOST_BUSY（退出 3）；连续模式遇到 pending 停止，不自动重发、放弃或生成替代报告。查实步骤失败退出 1；已有模型关闭等阻塞继续退出 2。一次执行遇到查实 deferred 返回 3，连续模式仍按既有间隔等待，依赖队列重试计划；没有特殊恢复重试。恢复使用原独立宿主的 status/reconcile-report/retry-report。

43 项宿主/流水线/组合相关测试通过，日志 artifacts/packaging/pipeline-verification-cli-all-tests.txt。四项新增真实子进程测试覆盖无网络显式启用时零数据库/日志变化、同日志竞争及释放后接管、原 pending 阻断流水线并保留精确请求，以及真实本地合成 HTTP 模型完成流水线和普通查实提案、无 L3 采信。设置页进程启动控制、安装服务和真实模型质量仍未完成；75 封存产物保持原样，本增量未封包或部署，Hermes 访问不变。

### 联动连续进程在途停止验收

追加实际连续 worker 子进程验收：本地虚构模型收到查实请求后暂停响应，期间通过原认证 API 排入独立的第二项查实任务，并确认独立宿主 status 因同日志 inode 被占用返回 VERIFICATION_HOST_BUSY。向 worker 发送 SIGTERM，再释放当前模型响应；worker 完成当前提案交付并以 0 退出，没有再次领取。第二项任务仍 queued/attempts=0，模型查实请求恰好一次；原任务 succeeded、交付日志无 pending、独立 status 可重新取得日志锁，无 L3 采信。

五项实际 CLI 集成测试通过，日志 artifacts/packaging/pipeline-verification-drain-tests.txt。新增的是同步在途排空与下一任务边界证据，不承诺即时中断模型或严格墙钟停止，也不等于 SIGKILL/断电场景；后者仍依赖原私有日志与显式恢复。测试子进程和临时监听均已结束；没有真实模型、系统服务或线上变更。75 包未覆盖，本轮仅补源码验收。

### 本地回执类型校验验收（2026-12-02）

报告确认改为比较精确 JSON 值，区分 true/1、整数/浮点表示及 false/0；对象键顺序不影响确认。提交、只读核对和本地放弃入口均拒绝非正整数租约代号。异常回执保留原持久化报告，不重新评估或领取任务。

通过真实认证环回 HTTP、私有 SQLite 交付日志复现七类旧校验错误接受；修复后七类均拒绝，关闭并重开日志后可只读核对成功，模型评估、领取和报告提交均各一次，只有一个裁决任务且没有知识接受记录。新增八项测试通过；包含上述七项的消费器、宿主、模型、核实、流水线及证据代际相关回归共 113 项通过。日志见 artifacts/retrieval-capacity/verification-receipt-types-{reproduction,after,final}.txt。最初 before 日志为测试夹具上下文管理错误，不作为缺陷证据。

本轮仅本地源码与测试，未部署、未调用真实模型、未改变 Hermes 访问。容量与完整原型验收仍未完成。

本地交付日志边界补充：VerificationDelivery.abandon 直接调用同样必须校验正整数租约代号，不能仅依赖消费器。新增回归在真实私有日志中验证 true/1.0 均拒绝且原待交付报告保持；整数 1 可明确放弃，键顺序变化的同一回执可幂等重放。修复前两个子用例失败，修复后报告类型、消费器、宿主及交付日志相关 53 项通过（verification-journal-types-{before,after}.txt）。只收紧无效输入，不改远端任务或访问路径。

## 到期积压与过期租约时长（仅本地源码）

verification_summary每个阶段新增oldest_due_at与
oldest_due_age_seconds：仅统计queued/retry_wait且run_after不晚于
observed_at的任务，取最早run_after，时长为observed_at减该时间。
重试以本次run_after计时，不把任务创建至今的时间冒充当前排队时长。
没有到期等待任务时两字段均为null，刚好到期时为0。

oldest_expired_lease_at及oldest_expired_lease_age_seconds同理，仅观察
running且lease_until不晚于observed_at的已保存任务。已过期租约仍
保持running；统计不回收、不续租、不领取，也不证明执行器在线或
输入仍然有效。两阶段独立统计，其他任务种类和未授权空间不计入，
不返回任务正文、报告、身份或凭据。所有计数与时间来自同一读取
事务及同一个observed_at，没有额外网络或任务写入。

Agent工具描述已明确以上语义；现有网页仍只展示原计数与过期数量，
本轮不声称页面已展示时长。没有变更数据库结构，未重新封包、安装、
推送、部署或修改Hermes访问；容量和整体原型目标仍未完成。

查实、真实认证HTTP及MCP相关44项通过4.747秒，零失败/跳过。
新增时钟推进用例覆盖刚好到期、未来任务、重试重新计时、queued与
retry_wait共同最小值、阶段隔离、不相关任务排除以及读取无写入；
HTTP核对null与12秒积压值及scope隔离。证据摘要绑定
artifacts/retrieval-capacity/verification-queue-ages-receipt.json。
