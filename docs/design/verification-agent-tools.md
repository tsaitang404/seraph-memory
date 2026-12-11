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

### 网页等待与租约过期时长

概况组件现在展示最长等待与最久租约过期时长，使用该次observed_at
的快照值，刷新才更新。零计数和null显示无对应任务；旧接口完全
不提供四个时间字段时明确显示未提供时长，不冒充零积压。部分字段
缺失、负数/非有限值、未来时间或与计数/读取时刻不一致时，整份
概况拒绝展示，保留既有失败提示和异步失效保护。小于1秒显示
“不足1秒”，不将分数秒误写成没有积压。没有新增领取/续租/回收按钮。

前端与Trilium JavaScript全量422项通过、无失败/跳过，其中概况专项
6项覆盖新旧接口、空队列、亚秒边界、异常值和旧异步响应。浏览器
加载真实组件与合成概况，在独立预览容器样式下核对125秒等待、
42秒过期及空阶段文案；截图queue-age-ui-preview.jpg，不冒充完整
已登录设置页或线上验收。预览服务和临时浏览器标签已关闭。源码、
日志、截图及预览脚本摘要绑定
artifacts/retrieval-capacity/queue-age-ui-receipt.json。
未重新打包、安装或部署，线上与Hermes不变，整体目标仍未完成。


### Core76：端点审核变化后的宿主报告恢复（本地验证中）

新增VerificationConsumer.reconcile_input_change，保留reconcile_evidence_change作为同一恢复路径的兼容入口。两者只调用既有verification_evidence_status，不自动重试verification_report或重新领取/评估任务。原证据epoch严格递增的证明继续有效；新增独立端点审核证明：同一任务ID、knowledge.verify、superseded终态、显式result=null与lease_until=null、整数租约代次不小于本地待提交代次且小于2^63、正确绑定schema、64位小写十六进制旧/当前摘要、旧摘要匹配存储任务payload且新旧不同，全部满足才允许退休本地待提交报告。只读快照外壳同样严格校验schema/read_only=true/job字典。不存在审核绑定的旧任务不补绑，不把失败、取消、运行中、不同任务、未知/相同摘要或不完整证明视为成功。

恢复只复用原VerificationDelivery的四字段superseded回执和原有私有日志事务；不引入第二份日志或新载荷格式，不向已确认未应用的提案赋予评分/采信权限。确认后原有报告payload按既有日志规则清空，远端任务/评估/来源历史保留；下一次显式执行可领取新任务。跨进程日志重开及本地ack已提交但响应丢失的精确重放均已验证，不重复发送报告或模型调用。

既有PipelineWorker待报告门禁自动复用扩展后的兼容恢复入口。独立宿主run/run-once在碰到待提交状态时，可仅做一次相同的只读输入变更核验；只有可靠superseded结果才解除待提交，否则仍停止/退出3，不自动重发、放弃或猜测写入。新增显式命令：

```sh
python -m seraph_platform.verification_host --config /absolute/private/host.json reconcile-input-change
```

该命令不需要且拒绝--enable-model-network；遵守既有私有配置/日志锁和目标绑定校验。reconcile-report继续核对精确原报告终态，retry-report仍仅显式重发原请求，abandon-report仍需明确本地放弃确认；不把审核输入变化冒充报告已保存。无证明统一返回NO_INPUT_SUPERSESSION_PROOF，本地待提交数据保留。新增11项合成测试走真实认证loopback HTTP、原生审核失效及任务围栏、持久日志和真实CLI进程；覆盖重开/重复收尾/新代次、PipelineWorker无其他写入、宿主循环无模型重跑、运行中拒绝、摘要/外壳/租约/任务身份等负例及本地确认响应丢失。73项相关检查通过，完整回归执行中；无真实模型、外部服务或线上/Hermes变更。


最终验收：73项相关检查通过；完整3712项，3678通过、34按原条件跳过，零失败/错误；四组退出0，新增11项全部纳入，分配/启动ID多重集合一致，837份冻结源码未变。前端未变，未重复JS/浏览器。回执：artifacts/retrieval-capacity/core76-endpoint-review-consumer-recovery-full/acceptance-receipt.json。仍为未封存Core76/schema76，未打包、推送、部署或改动线上/Hermes。待继续：真实隔离解除流程额外集成验收、同步失效传播及完整身份写入；不将本次只读待报告恢复视为整体目标完成。

## 保留已有知识解释的别名分区工具

entity_split_alias_preview 省略 targets 时仅盘点原对象完整别名组件，返回 normalized_targets 和成员版本。逐一提交 decisions，使用 release_alias 或 retain_redirect_edge；对子别名随父对象的规范身份变化逐项核对。随后为每个 canonical_interpretation_changes=true 的知识版本提交 preserve_current_interpretation，按返回 body_fingerprint 和 acceptance_head_revision 填写精确 guard。身份审核使用 identity_review.review_template 匹配的现有、独立核实来源；复制模板本身不是审核。含笔记、未知引用、可恢复任务和暂未实现的其他意图继续阻塞。

entity_split_alias_apply 接收完整公开 plan_digest、normalized_targets、decisions、knowledge_dispositions、decision_source_id/revision、reason、稳定 operation_id 及 confirm_release=true。它只解除审核的身份边，已有知识含义、评分、证据、键归属及 L3 接受版保持。知识分发另用既有 entity_split_preview/apply，并补独立端点和目标支持，不能凭新身份继承知识。

未知交付先调用 entity_split_alias_get；entity_split_alias_list 按 next_after 完整分页。两者提供经过完整原生核验的历史投影，不授予当前撤销资格。撤销先用 entity_split_alias_compensation_preview，执行仅传同一新鲜公开 plan_digest、原操作者/操作 ID、原因及 confirm_compensation=true 给 entity_split_alias_compensate。后续工作、来源或身份变化会阻止旧撤销；当前全库原生变更围栏也会保守阻止其他范围变更后的旧计划。get/list 不写第二份回执，不影响原生检查点。所有工具可见性不替代实时管理员 read/write/accept 权限，没有真实模型或远端同步副作用。

完整分区的受影响版本为零时，显式提交 knowledge_dispositions=[]，继续完成独立身份审核；省略或 null 不授予空范围执行资格。允许没有知识、仅有不受影响事实或已经固定解释的历史；不得创建占位知识来绕过这个条件。preserved_versions=0 仅说明没有新增解释锚，既有知识、证据、评分和 L3 继续保留。私有 identity-only 子准备不是新的知识批准或补偿授权，Agent 仍只使用公开别名分区的预览、执行、历史及撤销工具。


## 首次提取查实的真实消费者与同代终态恢复

新增test_initial_verification_consumer.py，以原生L1事件/分发/成功提取建立unassessed候选及首次查实任务，使用实际认证环回HTTP、现有PlatformClient、VerificationConsumer及可注入VerificationModelEvaluator。合成模型引用准确归档原文与来源版本，保存模型配置和上下文元数据；报告仍applied=false、原知识仍unassessed且无L3接受，不用模型自评分冒充正式审核。策略在评估期间暂停时，原生报告返回superseded且不创建裁决/审核。

消费者reconcile_evidence_change补识别initial_extraction_review/v1的同代原生终态：准确job ID、knowledge.verify、superseded、result=null、lease_until=null、与本地报告准确相同且为正整数的fencing_token，并核对初审payload的版本字段及准确断言input_versions。这个证明只表示该租约代数报告未被应用，不推断具体失效原因、不授予事实可信度。别的任务种类、其他租约代数、未结束状态、非空结果、缺少/不符版本绑定均不能靠此分支清理；原有证据epoch/端点审核证明仍按原规则独立判断。

实际HTTP交付测试先模拟报告发送前失败，关闭并重开同一VerificationDelivery日志，确认准确原报告恢复。策略关闭但租约尚未过期时worker继续blocked且日志不清；到期后原生领取检查把同代任务变成superseded，再由worker只读查询终态并确认本地4字段superseded回执。该恢复步骤远端数据库导出前后相同、不启动流水线/模型、不重新发送报告，合成评估总计1次；交付日志receipt按既有规则保留。

首轮initial-consumer-reproduction.log与initial-consumer-final.log的夹具没有推进租约时间，实际观察到仍running，不能用该失败冒充“远端已终态”的证据。补齐准确到期与原生领取步骤后验证同代终态；原失败日志保留。新增5项消费者专项及初审/普通消费者/组合调度/证据代数61项通过（initial-consumer-guarded-final.log）；重开与未到期等待断言补强后，扩大至模型/宿主/CLI/MCP任务合同共110项通过，0跳过/失败/错误、29.210秒，日志artifacts/retrieval-capacity/initial-consumer-reopen-final.log。集合有重叠，不相加。

无新工具、数据库表、凭据或权限对象；schema保持77，未连接真实模型或外部服务。此前4544项完整冻结回执只覆盖更早源码，本增量未重跑全套、封包、提交/推送、安装或部署；线上与Hermes访问不变。整体原型目标继续进行。


## 显式特权裁决消费者及宿主模式（本地增量）

补齐提案之后的可执行裁决环节。VerificationConsumer默认STAGE=verify/APPLY_ASSESSMENT=false不变；新增AdjudicationConsumer显式领取knowledge.adjudicate，API在领取前要求现有scope的accept+work权限。它重新读取原生当前上下文和准确来源，经现有可注入模型/Skill适配器重新提案，不能直接复制首轮结论。模型仍只返回候选结构；显式裁决宿主负责请求apply_assessment=true，最终由KnowledgeReview及既有策略、来源/身份/独立性/冲突闸门决定审核和晋升，不新增权限或给来源加核实标记。

宿主配置增加可选stage，省略或verify保持原模式；明确adjudicate才选用裁决消费者。两种模式使用不同、显式配置的私有delivery_path；没有自动发现或创建新凭据。原有--enable-model-network、固定模型/Skill修订、私有文件和真实journal inode锁仍生效。check输出stage与accept_permission_verified=false，元数据预检不冒充工作或采信权限验证；实际claim才核验权限，缺accept时不发送模型请求。该模式也可通过既有--verification-config显式接入PipelineWorker，按同scope检查，默认不会启动额外裁决宿主。

新增AdjudicationDelivery，使用adjudication-report/v1；原VerificationDelivery保持verification-report/v1。两种journal不能混用，payload分别强制apply_assessment=true/false，普通消费者不接收特权journal；裁决journal拒绝uncertain载荷。沿用原有FULL事务、准确原请求、摘要和回执清除规则，不复制第二套账本实现。特权成功回执除准确submission外，还核对kind、目标知识/版本、增长的审核head、合法审核状态/置信度；畸形回执保留待交付报告，明确原样重试，不重跑模型或重复审核。

为了避免不确定提案反复生成新审核/新任务，自动裁决的uncertain返回ADJUDICATION_UNCERTAIN，确定结果低于当前verify_below则返回ADJUDICATION_CONFIDENCE_LOW；均在原裁决任务的既有退避/3次尝试预算内重试，耗尽后failed等待处理，不应用知识审核、不创建新循环。读取后的策略仍可能并发变化，原生提交按既有实时策略处理，不能把宿主读到的阈值冒充提交时锁定的规则；人工显式工具仍保留原本能力。

证据epoch/端点审核变化的原生终态证明按消费者自己的stage检查，裁决不会借用verify任务。初审链的同代终态还要求原report_job_id；不接受其他租约代数的同代证明。裁决发送前失败后，实质证据变化可由已有只读status查询和原生代数证明确认未应用，再清理本地意图；不发送旧报告、不继续模型或改远端知识。响应丢失及journal重开则原样重试原任务，已应用审核不生成第二版。

新增15项（consumer11、host4）覆盖默认不领取裁决、权限先于模型、显式审核且不凭单源晋升、响应丢失/重开、模式隔离、三次不确定预算、低置信度保留、畸形回执、材料证据变化恢复、确定否定不改来源/实体、真实CLI+本地模型HTTP、未授权零模型请求、非法stage和只读预检。99项裁决/宿主/消费者/CLI/MCP/策略/证据代数相关回归通过，日志adjudication-recovery-final.log；之后加强uncertainjournal约束的43项通过（adjudication-journal-final.log），再补预检和否定结果断言后39项通过（adjudication-preflight-final.log），均0跳过/失败/错误。集合有重叠不相加。初次基类回归发现旧注入journal无新模式属性，已用默认False兼容并保留原adjudication-base-regression.log；未掩盖失败。

全部日志在artifacts/retrieval-capacity。真实模型/生产质量、完整独立Agent业务和容量目标仍未证明。schema仍77、无新工具/外部凭据或权限对象；此前4544项冻结回执不覆盖本增量，未另跑全套、封包、提交/推送、安装、部署或修改线上/Hermes。整体原型目标继续进行。


## 查实/裁决页面的原因、预算与历史报告边界

verification-ui按原verification_list的trigger区分新提取候选首次查实、首次链路后续裁决、结构冲突和普通反馈请求；入队说明明确“不生成评分”。cancelled完整本地化为已取消。查看保存报告显示当前保存状态和attempts/max_attempts，ADJUDICATION_UNCERTAIN、ADJUDICATION_CONFIDENCE_LOW、评估失败和输入变化使用固定中文说明，不回显未知错误字符串；failed且准确达到max_attempts才标记预算耗尽，不把最后一次尝试或成功任务泛称耗尽。

报告展示核对准确job ID、kind、目标知识ID/版本、列表可用的审核版本及合法次数/状态、显式result字段。缺失、标量或数组结果不能伪装成“没有报告”。已保存结果还须是succeeded、applied布尔、合法outcome/有限0..1评分和理由，存在apply_assessment时必须与applied相同；存在引用时校验准确source_id/正版本。applied=true还核对相同目标/版本、增长的审核head及合法审核状态/置信度，畸形结果不展示为确认审核。展示说明标为“保存记录”，明确不代表当前知识仍核实，也不等于L3采信。已有详情请求代数与关闭/筛选后的晚到丢弃保持，仍只有读取工具，没有新增领取、重试或应用按钮。

新增5项Node检查覆盖初审/后续裁决标签、预算3/3与原因、取消和未知私密错误、历史已应用说明、错误任务/版本/状态/计数/报告/引用拒绝；相关16项通过后，全部58个前端测试文件共649项通过，0跳过/失败/取消，日志artifacts/retrieval-capacity/verification-status-node-full.log。

新增显式test_verification_status_renderer.py：用真实原生提取/查实/三次不确定裁决形成failed任务，通过实际WebAccounts、环回HTTPS和生产页面资源登录查看。原生知识数据库导出前后一致，页面实际显示首次查实链路、尝试3/3、不确定未应用及预算耗尽。浏览器验收1项通过（verification-status-renderer-complete.log，3.138秒），verification-status-verified-final.png已实际打开核对。初轮夹具误用不存在的admin字段，修为既有owner身份后才完成浏览器验收，verification-status-renderer.log保留；不是生产授权故障。初次成功截图/日志亦保留，不覆盖成最终证据。

本轮只改本地页面及测试，没有新API、写权限或配置对象；没有调用真实模型、真实账号或线上服务。此前4544项Python完整冻结回执不覆盖本轮，未另跑Python全套、封包、提交/推送、安装或部署；线上及Hermes访问未变，整体原型继续实现。


## 失败查实/裁决任务的显式预算恢复

新增verification_resume，绑定VerificationResume.apply。仅现有read/write/work/accept身份可调用，要求confirm_resume=true、准确job_id、expected_fencing_token、原始expected_input_digest、非秘密理由及稳定operation_id。默认追加3次预算，可明确追加1～10次，原生累计max_attempts上限100；保留原本未使用的预算，不把additional_attempts误当成新的总剩余次数。普通工作Agent没有此工具，默认消费者/自动扫描不调用它。

只允许knowledge.verify/knowledge.adjudicate的failed任务；拒绝活跃、已成功、取消或失效任务，以及任何非空result/completion_digest或仍有lease_until的状态。原知识、审核head、来源/evidence epoch、端点审核及已固定策略必须仍有效；发生变化须核对当前知识，不能用预算恢复绕过输入闸门。不能重置source/model版本，也不为失败另建替代任务。

同事务把原任务改为queued、设置run_after为当前时刻、max_attempts追加明确额度，attempts不变，fencing_token加1并清空lease owner/lease与旧retry指纹。原payload/input_versions/input_digest和task ID保持；input_digest仍代表最初入队请求，批准后的预算变化单独保存在不可变operation回执，而不篡改原始入队身份。该回执记录原错误码、retry digest、updated_at、旧/新预算和租约代数，后续任务运行不会覆盖这次失败的审计依据。旧执行者不能沿用原fence重试。

写verification.resumed事件和verification.resume原生操作回执。相同准确操作请求重放历史预算回执，不再次加额；同operation_id改预算被拒。新操作仍需当前failed状态及准确fence，两个并发确认仅一个成功。回执state=queued是该次操作的历史结果，后来任务可能已运行或完成，必须另读verification_get，不能从旧回执推断当前状态。恢复本身不调用模型、不应用审核、不改变知识或权限。

工具提供闭合输出合同与request一致性检查，加入原生普通写前提交闸门和准确native receipt校验；正常形状但错误预算结果也导致任务/回执/事件一起回滚。现静态目录305项、输出合同89份、普通事务写闸门41项，scheduler独立1项，schema仍77。新增权限是新工具的声明要求，不修改任何既有身份/令牌/线上授权。

新增16项（test_verification_resume.py 12、test_mcp_verification_resume.py 4），覆盖同ID/计数/原始指纹、恢复后同任务执行、历史回执重放、成功/活跃拒绝、原租约围栏、完整四项权限、确认/秘密理由/非法额度、政策/材料证据/审核变化、100上限、不同操作预算、并发只加一次、合同错误原子回滚、真实MCP两协议一致与闭合结果拒绝。16项加裁决/宿主/初审/组合调度/目录/能力相关105项通过（artifacts/retrieval-capacity/verification-resume-boundaries.log，56.998秒），随后审计字段/成功任务边界补强最终16项通过（verification-resume-terminal-final.log，10.667秒），均无跳过/失败/错误，集合不相加。其余初轮62、79及审计16日志保留。

本轮只提供核心与Agent/MCP接口，网页恢复按钮尚未接入；不能声称已在浏览器可操作。没有新的数据库表、云对象、凭据或外部调用；此前4544项完整冻结回执不覆盖本增量，本轮未重跑全套、封包、提交/推送、安装、部署或修改线上/Hermes。整体原型目标继续推进。


## 网页失败任务恢复：只读核对、明确确认与原样重试

verification-ui对失败且无完成报告的原任务提供“核对恢复条件”。它重新读取verification_get，并独立读取memory_capabilities和verification_context；只有read/write/work/accept全部为true、实际授权工具描述列表含verification_resume、准确任务/知识/审核版本仍有效、状态仍failed、无结果/完成摘要/租约且累计预算未达100时才出现确认表单。能力列表按实际描述对象的name识别，不把对象数组当名称字符串；权限不完整、过期或有未知条件时只说明未修改，不显示确认按钮。

表单要求非空恢复理由和1～min(10,100-当前上限)的追加预算，默认至多3次；显示已用次数、旧/新上限，说明保留原任务、不重置次数、不启动模型、不应用审核。按下确认才生成唯一operation_id，固定准确fence/input digest/预算/理由/confirm_resume=true并发送。期间禁止重复发送，输入冻结；未知网络结果或畸形回执只允许原样重试相同请求，不修改操作标识或新追加额度。明确原生冲突/权限/非法输入则停止该请求，要求重新核对；服务端仍在提交事务中重验全部条件。

成功回执逐字段绑定原任务、类型、原始输入摘要、旧/新预算、原已用次数、旧/新fence、旧失败审计字段、理由和无知识/模型效果标志。仅提示历史回执确认，不根据它推断当前执行状态；“刷新任务状态”另读verification_get，再把匹配结果同步到同一任务卡的状态/次数和详情。关闭、筛选、切换读取使旧请求失效，晚到核对/写回执不能插入新视图。没有后台自动恢复、扩大权限、创建替代任务或保存凭据。

新增6项Node检查（核对不写入、明确理由/额度、权限/描述/上下文/状态拒绝、含糊结果原样重试与单飞、明确原生拒绝、关闭晚到丢弃及刷新同步同一卡；部分情形合并在同一用例），相关22项通过；完整58个前端测试文件655项通过、0跳过/失败/取消，日志artifacts/retrieval-capacity/verification-resume-ui-accepted-node.log。

新增显式test_verification_resume_renderer.py，用原生三次不确定裁决形成failed任务，经真实WebAccounts、环回HTTPS、生产页面资源和实际CSRF写接口确认恢复。服务调用钩子在唯一verification_resume前逐项核对知识数据库导出仍完全相同，证明预览只读；确认后实际原job ID为queued、attempts=3、max_attempts=6，只有一条对应native operation回执、没有知识审核修订。浏览器点击刷新后同步卡片标题/详情为待领取和3/6。验收1项通过（verification-resume-ui-accepted-renderer.log，3.509秒），确认表单verification-resume-ui-accepted-preview.png与刷新结果verification-resume-ui-accepted.png均已实际打开核对。

保留中间证据：首轮Node晚到夹具未等待其回调实际进入，已改显式Promise到达信号；浏览器发现能力对象数组/字符串夹具不一致造成错误权限提示，按真实合同修正而非改权限；一次浏览器操作已成功但后置SQL夹具误用operations不存在的kind列，改为准确principal+operation_id读取原生回执；截图还发现列表保留旧失败标题，已改为经匹配的实时get结果更新，未根据写回执乐观改状态。初轮/诊断/中间成功日志和截图均保留，不替代最终通过证据。

本节完成本地网页入口，取代上节“网页按钮尚未接入”的阶段性状态；不等于宿主已在线或模型已执行。前端不观察宿主私有待交付日志、不自动丢弃未确认报告。无新API/权限/配置对象，schema仍77；此前4544项Python冻结回执不覆盖本增量，本轮未另跑Python全套/封包/提交推送/安装部署；线上和Hermes访问不变，整体原型目标继续实现。


## 恢复后旧交付代数的原生证明与宿主收尾

新增test_verification_resume_consumer.py的真实HTTP复现：前两次原任务重试，第三次评估后报告发送前连接失败，本地VerificationDelivery保存准确旧fence报告；租约到期由原生领取扫成failed，管理员用verification_resume明确恢复同一任务。旧实现reconcile_input_change只识别superseded，任务已queued且fence前进时仍保持report_retry_required，阻挡后续流水线。原失败复现resumed-generation-reproduction.log保留，没有把观察超时当终态。

verification_evidence_status在存在恢复历史时额外返回可选resumption_proofs；旧任务/无恢复历史的返回形状不变，调用参数不变。新verification_resume_proof模块在同一已授权只读快照读取至多100条恢复事件；逐项要求唯一原生operation回执、不可变operations/outbox原保护触发器完整、16KiB回执预算、原verification.resume请求摘要匹配、准确scope/job/kind/input digest及单调租约/累计预算/已用次数。重复、缺失、预算超限、回执摘要错误或不完整时拒绝，不返回似是而非的部分证明。API只输出必要身份/代数/计数、回执摘要及previous_generation_applied=false，不转发操作人理由或完整回执；这是Core报告效果证明，不声明旧提供方调用被取消或无其他外部效果。

为避免采用不明旧输入，恢复命令进一步要求准确断言/审核输入版本、原生证据epoch和端点审核digest；零审核head必须有既有initial/structural负存在保护，裁决任务还须有原报告job引用。无版本/证据绑定的legacy失败任务不能被采用为现代恢复；没有恢复历史的legacy状态读取保持不变。

消费者按自己STAGE匹配本地旧fence与准确历史恢复证明，确认旧代数曾failed且未应用后，只收尾原本地报告；不发送原报告、不重评、不修改远端任务。结果state=retired/job_state=resumed/assessment_applied=false表示旧交付意图已被恢复操作取代，不是当前job的状态，也不是任务删除。沿用原四字段journal回执，增加这一合法配对，确认后payload按既有规则清理。新代数即使已succeeded，也不拿其submission当作旧报告的完成回执；多次恢复按准确旧fence选历史证明，不假定最新事件就是本地待交付代数。

PipelineWorker及独立host的run/run-once/reconcile-input-change接受该只读收尾结果；收尾这一轮不做其他pipeline/model工作，下轮才可领取原任务新代数。真实CLI命令在固定model_revision故意过期时仍能完成只读收尾，不要求模型预检或--enable-model-network；没有自动重发、代理采信或扩大权限。没有证明、伪造/重复证明、改变的输入/预算身份或原生账本保护缺失时仍保留本地报告，要求核对。

新增12项证明/消费者专项及1项legacy恢复拒绝，覆盖普通/特权报告重开收尾、新代数执行、另一个执行者已完成新代数、多次恢复选择旧证明、读操作数据库不变/理由不泄漏、畸形/重复包不清日志、原生回执读响应损坏、保护观察缺失、记录预算与歧义、闭合合同、MCP两协议一致和真实宿主子进程。腐坏/预算负例仅注入读取响应，不改或禁用真实不可变表。最终与原恢复/裁决/消费者/CLI/任务合同相关100项全部通过、0跳过/失败/错误，60.501秒，日志artifacts/retrieval-capacity/resumed-generation-legacy-final.log；此前31/62/97/92集合日志保留，不相加。没有重新运行前端：本轮未改页面资源。

resumption_proofs为现有89份输出合同之一的可选扩展，工具目录仍305、普通写闸门41/scheduler独立1，schema77，无新表或外部对象。读取记录预算不代表大型数据库吞吐已达标。此前4544项完整冻结回执不覆盖近期源码；本轮未重跑全套/封包/提交推送/安装部署，没有真实模型调用、线上或Hermes变更，整体原型仍在推进。


## 恢复证明查询索引（本地 Core78）

migration_v78 仅增加两个派生查找索引：verification_resumption_events 按 scope/job/fence 查询恢复事件；verification_resumption_receipts 按 workspace/operation/job/fence 查询指定 schema 的原始回执。查询显式指定索引，启动按版本化 SQL 核验定义；索引不替代不可变回执、摘要、权限和绑定检查。没有新增表、工具或外部资源，现有记录上限保持不变。

新增实际状态调用的 EXPLAIN QUERY PLAN 检查，要求 SEARCH 指定索引且没有 SCAN/临时排序；另验证合成 Core77 升级保留 operations、只读 reader 不改库、缺索引拒绝打开。该证据验证查找路径，不等于生产容量或延迟承诺；完整冻结回归和生产迁移仍未执行。

本轮验收：resumption-index-final-accepted.log 记录83项通过、0跳过/失败/错误（46.225秒），包括恢复流程、真实查询计划、Core77升级/只读重开/失败回滚及旧版对象/审计计数断言。另一个先启动的31模块回归记录314项、4项失败（resumption-schema-upgrade-regression.log）；其加载的是修正前的对象清单和审计计数断言，4项均已在上述83项中修正并复验通过。未重跑整组314项，不将两组简单相加，也不宣称全套冻结验收完成。没有提交、推送、封包、安装或线上变更。


后续干净重跑：31模块的历史升级相关回归已重新加载当前文件执行，共315项全部通过、0跳过/失败/错误（222.607秒）。日志core78-upgrade-regression-accepted.log；core78-upgrade-regression-receipt.json保存模块清单与受检源码摘要，source_unchanged=true。该集合已包含修正前整组中的4项失败及新增迁移回滚检查；它更新前述“未重跑整组”的历史状态，不与83项重叠集合相加，也不替代全套冻结/界面/生产验收。整体实现目标保持进行中。


### Core91：低置信度知识复用 Agent 查实队列（本地开发）

证据追加扫描在追加策略和全局 auto_verify 均开启时，将原生置信度未知或低于查实阈值的规范知识送入既有 knowledge.verify / knowledge.adjudicate 协议。同一知识修订和审核头复用当前任务，不为每个待审来源创建一份任务。关闭任一策略不会继续执行旧绑定任务；证据追加默认关闭；全局 auto_verify 保留原默认开启，未调整既有默认值。

查实上下文只包含规范知识已有且当前可用的活动证据，不把待审来源当作已接纳证据。高置信度知识的新来源冲突仍需来源复核，不能声称 Agent 已检查该来源。派发和普通报告均不改变置信度、不追加证据、不晋升 L3；后续修改继续走既有特权裁决与原生门禁。

pending_evidence_confirmation/v1 绑定两份策略修订、知识修订、审核头及活动支持摘要；来源、祖先状态或策略变化使任务失效。高级租约被接管后的旧报告仅能依据完整、准确的原生失效证明退休，不能凭任务状态丢弃。扫描进度、入队、审计同事务回滚；历史请求回放不计作新工作。

最终相关回归 92 项通过（84.885 秒），包括真实认证 MCP 流水线派发、read/work Agent 领取和提交普通报告、特权写入拒绝、两来源复用、策略关闭、历史重放和租约恢复。早期扩展回归仅有一项测试错误地要求两个来源只返回一个扫描条目，已改为核对它们共享同一个任务 ID；未放宽运行时门禁。日志 evidence-confirmation-acceptance-final.log；回执 evidence-confirmation-acceptance.json。未接真实模型、打包、部署或变更线上/Hermes；配置网页和待审来源冲突专用派发仍未完成。


### Core92 增量：未采纳来源的 Agent 复核协议（本地开发）

复用既有 jobs 的持久化、去重键、租约/fencing、三次预算和原子完成机制，新增 knowledge.evidence-source-review 任务种类；不另建队列数据库。只有追加策略和 auto_verify 都开启、来源/路由仍可用且存在当前反驳或不足观察时才派发。该任务复核准确待审来源，区别于只检查原有效证据的规范知识置信度查实。扫描优先派发来源任务；同一完整绑定只建一个任务，已完成/失败任务不按周期重置。

绑定准确来源与请求、原采纳/路由、主评估任务和结果摘要、模型配置、知识修订/审核头及两份策略修订；当前性检查在真实只读区间执行。变更、停用或关闭策略会阻止旧上下文与提交。新任务仍依赖原主评估的完整来源预算，超预算不截断、不猜测。source-review 读接口隐藏失效结果正文，通用队列读取/取消/重新入队不能绕过来源历史接口取出旧引文。

Agent 工具覆盖 request/current/get/claim/context/heartbeat/retry/report。读取上下文只需 read；领取、续租、重试和报告需真实 read/work；请求需 read/write，不能经只读凭据升级。报告仅含 supports/contradicts/insufficient、最多10条准确来源引文及原因；确定判断必须引用，伪造引文和凭据内容拒绝。平台不调用模型，不接受评分、来源证明、采信或追加命令。报告与审计同事务，含糊报告可按原 fenced 提交重试；迟到失效任务不保留本次正文，已保存报告在停用后只返回遮蔽元数据。

这些队列操作没有命令 operation_id，以原生任务指纹和完成指纹为回执；ToolService 为这组封闭协议单独保留输出校验前的外层事务，没有放宽其他命令的原生回执校验。页面只读显示原模型观察及单独保存的 Agent 观察；即使 Agent 判断支持，也不会覆盖原模型反驳或解锁现有批准流程。

实际 MCP read/work Agent 已能领取、取上下文、续租和提交，后台知识/证据/贡献/审核/采信表保持不变。实际认证生产页面资源在隔离 HTTPS 中展示两份观察及引文，并核对知识库导出前后一致；已查看 artifacts/agent-source-review-verified.png。常驻宿主的自动消费、来源复核专用 Skill/模型适配、独立裁决以及把获准的新结论连接到后续流程仍未完成，不能称为来源矛盾自动修复。未打包、上线、推送或改变 Hermes，没有真实模型调用。

来源Agent协议最终验收：新增11项原生专项和1项前端检查；最终94项原生/MCP/实际浏览器相关回归通过（137.240秒），前端全套820项通过。包括实际pipeline_run_once派发来源任务、read/work领取续租报告、报告输出校验失败完整回滚及停用后原样成功报告重放的遮蔽。初轮完整只读区间不足、MCP误用operation_id回执分支及输出拒绝夹具缺work权限均留有日志并已修复复验。最终回执 evidence-source-agent-acceptance.json。


### Core92 增量：来源复核消费器、私有交付日志及显式宿主（本地开发）

新增 SourceReviewConsumer，在真实 read/work 客户端上领取准确来源任务、读取当前完整上下文、续租、调用宿主提供的评估器，并在提交前再次读取绑定。报告仍仅为来源观察，完全不调用规范知识审核、来源证明、证据批准/追加或 L3 接受。评估器失败、引文不准确及超预算经原任务有限重试；不重置次数、不制造替代任务。

SourceReviewDelivery 复用既有 SessionDelivery/VerificationDelivery 的私有目录0700、文件0600、scope/客户端绑定、FULL事务、单份待确认报告和实际文件锁。专用报告种类隔离规范知识查实日志；只保存原 job/fence/绑定摘要及有界引文与原因，不额外保存完整上下文、整份来源快照或凭据；有界引文本身仍属于私有报告内容。发送前落盘；响应丢失后阻止再次评估和流水线副作用，可原样重试或只读对账。新增原生完成指纹供来源停用后的精确历史成功对账，不返回旧引文。精确同一绑定/租约/完成指纹才能确认成功；输入失效终止且无保存结果才能安全退休。含糊或错配回执不清除本地报告。

来源模型适配器复用既有配置/秘密引用解析和 ModelTransport 的显式网络开关。SkillRegistry 新增 memory.source-review 内置模板及 source-review 用途，合同固定为来源上下文/准确来源观察，不复用规范知识评分提案。处理Skill页面可从该模板创建版本化草稿；宿主显式固定已发布修订，后续草稿不改变运行提示词。网络关闭、配置或用途不匹配在领取前阻断；模型后再次核对配置、固定Skill和当前来源绑定。旧查实模型适配器的默认用途和合同不变。

既有 verification_host 的 stage 新增 source-review，复用 check/run/run-once/status/retry/reconcile/明确abandon、真实日志锁、作用域核对和模型网络选择；不创建或启动任何系统服务。现有 worker --verification-config 可以显式挂接该阶段。已有来源任务在无关模型阶段之前消费；待确认报告的前置阻断仍优先于任何流水线效果。一个挂接配置只消费所选阶段，同时运行其他阶段仍需既有独立宿主配置。

本地专项已验证：报告响应丢失、重启且策略关闭后仍依据完成指纹确认；发送前失败阻断流水线，关闭策略后原样提交会安全终止；伪造回执保留报告；实际read/work MCP消费不改知识/证据/评分；Skill发布固定、独占日志锁和宿主显式网络开关。真实ModelTransport连接仅为本地合成HTTP提供方，无真实上游模型调用。

常驻消费代码和显式配置入口已接通，但未上线启动；Agent观察后的独立裁决与后续采纳仍未完成，不称为来源冲突自动修复。最终日志/回执在 source-review-host-acceptance 系列。

来源宿主验收补记：消费器6项、模型/宿主7项新增专项；首轮相关23项通过，前端全套821项通过。扩大149项中148项通过，唯一失败为旧内置Skill清单缺少新增模板；补齐准确清单后，含该MCP分页合同、全部来源模型/宿主/消费者和原生协议的31项复验通过（90.580秒），未将有一项清单失败的149项记录改写为全通过。真实ModelTransport合成本地HTTP提供方验收1项通过（6.496秒）；模型地址在采纳前配置，保留更换旧语义模型后拒绝路由的原保护，假提供方补齐finish_reason字段。回执 source-review-host-acceptance.json。没有系统服务、线上/Hermes或真实上游变更。


### Core92 增量：独立来源裁决连接准备、批准与自动追加（本地开发）

来源报告原生结果新增 /2 版本，由服务端记录实际 reported_by；调用者不能指定报告者。/1 历史结果继续可读，报告者保持未知，不能根据当前读取者补身份或通过独立裁决。来源报告完成指纹与原语义不变，既有私有交付恢复仍可确认历史报告。

SourceAdjudication 复用原生不可变 operations 日志，不新增裁决数据库或任意命名对象。准确 source-review job、报告完成/绑定摘要、原模型观察、Agent观察、源上下文、原采纳身份及实际裁决者共同构成预览摘要。真正裁决需原采纳管理员的 admin/read/write/accept/work，并与已知报告者不同；不借用身份。明确确认、准确原文引文和原因后保存 supports/contradicts/insufficient，两个旧观察不变。确定结论必须引用；来源真实/独立、知识评分和 L3 均不由该命令证明或修改。

同一准确报告只对应一份不可变有效裁决，内层操作 ID 由作用域、父任务及其原生绑定派生；调用者外层 operation_id 原样重试返回同一声明，不覆写旧结论。发现和重开按已知父任务及原采纳者的日志主键查找，无整表扫描。读取会重查输入和裁决者当前管理员状态，停用/改变策略/失效时隐藏裁决引文并禁止准备。裁决命令输出校验前的外层事务保留，晚失败会连同内外回执及事件整体回滚。

当前有效 supports 裁决可用同一个来源任务 ID 进入既有 evidence_review_prepare、显式approve及原子apply；新的准备摘要包含裁决原生摘要。反驳、不足、自裁决、未知旧报告者均不能进入追加路径。原模型 observation 保留，不用改写它来假装模型支持。自动追加决策可读取该有效裁决，但依然要求原生 verified 知识及阈值、原生已验证来源、来源/祖先可用、当前准备和实际原采纳管理员全部满足；决定自己不批准、不追加、不转移分数。裁决事件唤醒既有有界扫描，满足全部旧条件后才追加。

页面新增“查看独立裁决”，显示准确来源、知识和两份观察；提供依据不足/支持/反驳、准确引文、原因和默认未勾选的独立检查确认。记录后重读原生状态，支持结论仅开放单独的准备批准入口，后续批准及追加仍需各自确认；未知结果保留首次参数原样重试，重新读取能找回已保存裁决。来源失效或无实际资格时不提供写控件，旧内容作为文本处理。

本地已通过原生11项（含真实MCP、旧身份未知、输出/审计回滚、原批准追加链和原生评分/来源门禁）及实际认证浏览器完整裁决→准备→批准→追加→当前支持回读；评分和采信表不变。自动追加验收夹具先因缺少原生置信度被正确持有，补齐实际原生评估与准确采纳刷新后才验证成功，未放宽门禁。首轮浏览器选择器返回DOM节点无法跨进程序列化，改为布尔观察后流程通过；运行时代码未为此绕过流程。已查看 source-adjudication-form-verified.png。

自动独立裁决的专用模型/宿主仍待接，当前由真实管理员或具备既有权限的 Agent 明确调用。旧 /1 报告者不明的重查生成与裁决撤回/重评流程尚未提供专用入口。整体模型质量、容量、封包与上线仍待验收；没有真实模型、线上/Hermes、权限或外部资源变更。

独立裁决最终分组验收：原生11项通过（73.866秒）；实际认证浏览器1项通过（10.229秒），另一次截图流程亦通过；前端全套824项通过。扩大综合进程在29个进度点后退出143，没有汇总，已确认没有目标测试/渲染进程后才以独立分组继续；追加37项（95.230秒）、消费器/来源报告24项（103.105秒）、权限/原批准接口53项（32.142秒）均退出0。五组唯一测试合计126项通过，不把中断日志计为成功，不据此声称全平台冻结发布通过。最终回执 source-adjudication-acceptance.json。


### Core92 增量：自动独立来源裁决宿主（本地开发）

来源报告完成后，在同一原生事务中按准确父报告/完成摘要排入 knowledge.evidence-source-adjudicate。复用 jobs、租约/fencing和三次预算，不创建新队列数据库。父报告与后续排队任一意外失败一并回滚；未知旧报告者或自裁决等明确持有仅保留合法来源观察，不伪造独立资格。历史已完成报告可由原采纳管理员通过现有有界扫描追补，去重按完整原生输入，不重置旧任务。创建待办时原采纳者ID只是约束数据，没有创建或借用该身份的 Session。

任务实际领取/续租/重试/提交都要求 admin/read/write/accept/work，并且领取只匹配原采纳管理员。报告者的 read/work 不能领取裁决任务。任务绑定两份观察、来源及原采纳、策略/模型/审核版本与已知报告者；若先出现人工裁决或输入变化，旧任务失效并终止，不覆盖已保存结论。完成回调同时保存独立原生裁决、队列请求指纹和完整原生回执，输出失败会整体回滚。通用任务读取、取消或入队重放不能绕过引用来源的遮蔽接口。

新增 evidence_source_adjudication_task_* Agent接口，覆盖request/get/claim/context/heartbeat/retry/report；准确父任务和原生裁决回执保留。Root任务结果按完整期望原生回执验证，不把匹配部分字段当作足够证明。来源或策略停用后引文隐藏，保留完成指纹和不含引文的历史回执，私有交付日志可以准确确认既有成功而不重新调用模型。

SourceAdjudicationConsumer/Delivery复用来源消费器和私有日志机制，独立报告种类阻止日志串用；不确定发送阻止后续工作，原样重试、重启对账和明确abandon沿用已有宿主操作。SourceAdjudicationModelEvaluator使用新增 memory.source-adjudicate、固定 source-adjudicate 用途和发布修订；两份观察只是意见，不作为独立票数。提示词不允许置信度、权限或执行字段，返回依然必须有准确来源引文。处理Skill页面提供该专用模板，不替换原来源复核模板。

既有 verification_host 新增 source-adjudicate 阶段，继续要求明确配置和模型网络开关；worker --verification-config 可挂接并优先消费现有裁决任务，待确认报告先于所有流水线效果阻断。一个配置只消费自己的阶段，来源观察与特权裁决需各自现有身份/凭据；不自动创建账户、权限、凭据或系统服务。管理员或 Agent 的明确人工裁决仍使用原同一原生命令。

合成端到端已经跑通：原生verified置信度及准确采纳刷新、原生已验证来源→来源Agent观察→自动排队→不同实际身份的管理员宿主独立裁决→原有策略扫描追加。知识身份、评分和L3采信保持不变；不是以模型自评分升档。宿主默认不启用网络；停用后的历史成功对账不重新暴露引文。模型真实质量、超大规模性能、裁决撤回/重评、旧未知报告者重查入口及正式封包/上线仍待完成。本轮无真实上游请求或线上/Hermes/权限变更。

自动裁决宿主分组验收：新增任务5项、消费器/模型/宿主7项及完整流水线1项，已在对应分组中通过；首轮任务与消费8项通过（147.539秒），宿主/挂接/全链3项通过（72.123秒），停用后对账与全链2项通过（42.092秒）。最终原子性及公开输出6项通过（71.045秒），最终特权消费/恢复/模型3项通过（59.693秒）。原来源报告11项、原消费器/模型13项、权限及Skill76项、追加流程27项分别通过；前端全套825项通过。各日志与SHA-256见 source-owner-host-acceptance.json；未将这些分组结果称为全平台冻结发布验收。

### 未消费裁决撤回接口（Core92 本地开发）

- evidence_source_adjudication_withdrawal_preview：read，仅 scope_id/source_review_job_id；返回原生裁决摘要、实际所有者匹配、withdrawn、compensation_required、executable 和 preview_digest，不返回来源引文。
- evidence_source_adjudication_withdraw：原采纳者实际 admin/read/write/accept/work，source_review_job_id、expected_digest、reason、operation_id、confirm_withdraw=true；原子写不可变撤回及审计，返回不含引文的撤回摘要。现有工具权限目录、封闭输出合同和公开输出事务均已接入。
- 撤回后原裁决 get.inputs_current=false、observation=null、eligible_for_preparation=false；原生历史回执和任务完成摘要保留供恢复对账。旧批准不能继续执行。贡献已存在时明确要求后续补偿协议，当前不执行部分撤回、不改变分数或 L3。

未消费裁决撤回本地验收：新增7项；与原裁决、任务及权限目录共71项通过（349.500秒），宿主消费及完整自动链8项通过（236.705秒），合计79项唯一测试。初轮5项为重复覆盖，不另计总数。日志SHA-256及边界见 artifacts/retrieval-capacity/source-decision-withdrawal-acceptance.json。未进行真实模型、线上或Hermes变更、打包安装、提交或推送；已消费补偿与重新评估仍待完成。

### 撤回后的来源重新评估接口（Core92 本地开发）

- evidence_source_review_reevaluation_preview：read，scope_id/source_review_job_id；读取已撤回前代、当前准确来源输入与线性链头，返回不含引文的摘要、当前轮次与最多16轮的上限。预览不赋权。
- evidence_source_review_reevaluate：原采纳者实际 admin/read/write/accept/work，source_review_job_id、expected_digest、reason、operation_id、confirm_request=true；原子记录唯一后继及现有来源队列任务。输出 generation_digest 为完整任务binding摘要；没有模型执行、批准、评分或L3效果。
- 后续普通 evidence_source_review_current/request 及扫描器复用现轮；来源消费者继续走 claim/context/heartbeat/report/retry，完成后自动请求独立裁决。原已撤回裁决永久保留、不能恢复；新裁决必须重新通过现有完整准备和策略门禁。

重新评估返回的是不可变请求回执，queued/created 描述最初提交，current_recheck_required=true 提醒重试后仍须读取 evidence_source_review_get 判断实际任务状态；不能把原样重放的旧回执当成当前仍在排队。发布时必须让核心支持新轮次协议，不能以本地验收推断仍运行旧核心的服务已兼容。

来源重新评估本地验收：新增6项核心与1项实际双身份MCP完整合成链，共7项通过（106.615秒）；原来源/裁决/撤回29项（269.755秒）、消费器/任务/流水线26项（332.919秒）、权限及自动追加75项（103.413秒）分别通过，合计137项唯一测试。首轮基础4项为重复覆盖；首次完整链因测试误读无新增工作周期的返回字段而失败，改为核验原生扫描结果及准确现轮后重跑通过，失败日志保留且不计通过。SHA-256、最终源码摘要和边界见 artifacts/retrieval-capacity/source-review-reevaluation-acceptance.json。

### 来源复核历史只读工具与网页续办

evidence_source_review_history(scope_id, extension_id, after_sequence=0, through_sequence=null, limit=100) 要求 read，返回无来源内容的任务请求历史。scanned 是此次作用域事件扫描量，不是匹配任务数量；items 为空但 has_more=true 必须继续。后续分页固定首个 through_sequence 并使用 next_after；完成仅覆盖该固定事件范围。任务状态是读取时的历史登记，不等于裁决或证据当前有效。已停用策略时仍可读；准确裁决及撤回另行通过原 get/preview 核对。公开输出与权限目录已接入，无写入或模型效果。

网页入口保留原裁决→人工批准→证据追加流程，额外提供原生撤回与独立新轮次确认。所有写入在服务端复验原采纳者、权限、输入及原生命令；页面可见控件不赋予权限。

网页撤回/新轮次验收：来源历史4项和真实登录页面2项共6项通过（64.911秒），权限与网站83项通过（57.835秒），前端全套833项通过且无跳过。截图发现已完成读取仍保留加载提示，修正后同一真实登录刷新链再次通过（15.315秒），前端全套833项重跑通过；该重复浏览器用例不另计唯一项。最终请求/已有后继页面截图已目视核对。记录、日志和源码SHA-256见 artifacts/retrieval-capacity/source-lifecycle-ui-acceptance.json；范围仅本地，不代表已封包、上线或真实模型质量验收。

### 已消费来源裁决补偿影响（Core92 只读）

evidence_source_adjudication_compensation_preview(scope_id, source_review_job_id) 要求 read。根据准确原生裁决、来源任务、批准及注册回执确认唯一消费贡献，返回注册/批准/准备/assessment/cohort 摘要、原采纳生命周期、完整有界根撤回影响与准确版本审核/接受状态。无来源引文、自由文本观察或凭据。读取失败不能解释为不存在消费或零影响。公开合同始终 executable=false、withdrawal_authorized=false，数量字段 contributions_withdrawn/physical_edges_deleted 均为0；权限目录明确此读接口不赋予撤回权限。

此预览不替代通用 evidence_propagation_preview/apply，也不放松后者的 native-original、生产者、跨知识或新鲜摘要要求。原裁决的已消费保护继续保留，直到完整复合事务与原生后代场景验证完成。

补偿准确归因只读验收：新增7项通过（72.238秒），已接受版本识别1项通过（8.109秒），权限/既有继承与传播88项通过（32.999秒），合计96项唯一测试。先前测试误把普通重复入库当作新独立贡献、假定canonical第1版，并尝试普通identity继承跨知识父lineage，均由真实原生边界拒绝；失败日志保留但不计通过。最终用例验证正确去重与原生协议守卫；不据此宣称本裁决的跨知识后代及独立剩余根端到端已经完成。只读归因/计划、原子执行的未完边界及SHA-256见 artifacts/retrieval-capacity/source-compensation-attribution-acceptance.json。

### 已消费裁决补偿执行接口（Core92 本地）

- evidence_source_compensation_preview：实际原采纳者 admin/read/write/accept/work，source_review_job_id；返回新的准确执行 preview_digest、root counterfactual、目标版本、完整 native adoption 与阻断项。不同于只读归因摘要；不授予写权限。
- evidence_source_compensate：同一真实身份和权限，source_review_job_id、expected_digest、reason、operation_id、confirm_compensate=true；原子 root 撤回、准确版本任务 fencing/审核 hold、必要的 L3 dispute、相关 owned adoption 暂停及原裁决撤回。全事务及公开输出失败回滚。不删除物理历史、不调用模型、不自动重新接受。
- evidence_source_compensation_get：read，source_review_job_id；核验原生完整补偿记录及原裁决 /2 marker，返回历史完成回执，current_state_checked=false。用于丢失响应、重启后的准确对账；原样重试写入须再次通过当前权限，读取历史不借用写入权限。返回 null 不证明来源从未被其他方式采用。

相关权限目录、封闭输出合同和公开操作回执校验已接入。原 evidence_source_adjudication_withdraw 继续只处理未消费裁决，不能绕过补偿。独立后续版本、非影响 accepted_revision 与其他原始根仍保留。

原子补偿本地验收：新增10项执行测试通过（114.589秒），实际双身份MCP旧报告丢失响应/补偿后私有日志恢复1项通过（22.162秒）；旧裁决/撤回/新轮次/归因32项通过（337.356秒），权限/既有继承/传播88项通过（37.632秒），合计131项唯一测试。最后加强实际活动证据回读的2项重跑通过（15.844秒），确认原版本及原生coalescence后代移除准确来源的活动支持但保留物理边，不重复计入唯一数。后续独立人工版本的来源、.83评分和L3接受版本保持有效；原生.95评分在受影响版本上清除，运行中旧租约不能提交。SHA-256、最终源码、旧格式/恢复及未完发布边界见 artifacts/retrieval-capacity/source-compensation-execution-acceptance.json。未接网页补偿控件或线上，不把本地原子写入称为发布完成。

### Core92 增量：补偿撤回网页及历史恢复（本地）

已消费来源的“撤回或重新评估”提供单独补偿入口，先读原补偿记录，再读完整执行预览。展示准确目标版本、来源剩余支持、L3影响与采纳数量，并可打开对应知识版本；填写原因、勾选完整影响后才能提交。只读归因摘要不充当执行摘要。写回执必须匹配确认的准确贡献、全部版本hold、当前/历史任务语义、接受版本dispute及采纳暂停集合。失败或不一致保持结果待核实；首次请求冻结，重复点击单飞，重新读取仍无回执时只允许原样重试，不生成替代请求。切换知识/作用域使旧控件失效。

补偿完成后仅声明原回执已保存，需另读当前知识；刷新从历史恢复回执，明确执行当时结果和current_state_checked=false，不复用原请求当作当前评分真值。原模型裁决、未消费撤回/新轮次和明确批准追加流程保留。知识变化通知使用中性文案，不把补偿误报为追加。

新增11项前端验收，最终前端全套844项通过且无跳过；原始真实登录页面3条通过（39.847秒），加入准确知识版本查看控件后补偿/刷新链再跑1项通过（14.057秒），该重复用例不另计唯一数；网站认证35项通过（27.552秒），后端/浏览器共38项唯一测试。最终预览及恢复页截图已目视核对，实际数据库确认活动来源移除、原裁决关闭而物理边和正文保留。日志、源码和图片摘要见 artifacts/retrieval-capacity/source-compensation-web-acceptance.json；全部本地合成，无线上/Hermes、模型、凭据、权限或封包变更。容量与发布仍未完成。
