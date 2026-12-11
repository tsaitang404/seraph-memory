# 原生工具目录权限声明与覆盖审计

状态：现有 300/300 项原生工具声明覆盖完整，0 缺失/不匹配；本地代码已接入原生目录过滤与 MCP 分页，相关回归及完整 4100 项回归验证通过（4048 通过、52 既有条件跳过，零失败/错误）。未部署或修改线上。该完整回归仅对应目录阶段冻结版本，之后的能力说明改动按末节专项结果记录，不挪用旧全量结论。以下按批次保留历史数量和验证证据。

详细设计 9.1 要求工具目录按权限过滤。当前 `ToolService.tools` 有 300 项原生工具，现有网关目录已有过滤/分页路径；不能用名称前缀、description、一次调用错误或实际执行工具来推断原生工具所需权限，也不能为了启用过滤而静默隐藏未审核工具。

`seraph_platform/tool_authority.py` 提供明确的 Requirement 声明、inventory、仅供本地开发审计的 preview 和 require_complete 门禁。首批核对 9 项：两项 L1 读取、实体详情/规范身份、词法/语义/混合检索、模型配置读取和模型配置修改。前八项要求 read；模型配置修改还要求管理员身份和 write，依据 `ModelConfiguration.configure` 的 `_admin` 与 `_command(...,'write',...)`，不把“读取模型配置”误当管理员操作。

每条声明绑定实际 module + qualname，方法被替换则标为 mismatch，不按工具名继承审批。绑定核对不等于实现代码完整性证明，后续源码改动仍需正常审查。inventory 不执行工具、不生成工具描述、不读取凭据值或业务正文，给出源码路径及起始行供逐项追踪。完整性门禁必须同时满足全部现有工具已声明、方法一致、无失效声明，当前明确拒绝激活。

preview 在原生只读事务内检查既有凭据仍有效、未过期、非 legacy transport 专用身份；使用 request_authority 保留外层委托权限交集，在同一 scope 内同时验证每条声明的所有权限及管理员要求。普通身份无权限/冻结等预期门禁记为隐藏，账号失效、认证失效及非预期内部异常不能伪装成“空目录”。不执行命令正文，不调用模型，不写数据库。结果只说明粗粒度目录可见性，资源版本、对象归属、输入分支、模型可用性等具体调用前置条件仍由实际方法执行；目录可见性不授予调用权。

本地合成清单：`artifacts/retrieval-capacity/native-tool-authority-inventory.json`：300 项，9 项核对、291 项待审、0 方法不符，complete=false、runtime_filter_enabled=false。不能据此宣称原生目录已按权限过滤；现阶段框架没有接入公开 tools/list。后续逐项核对剩余声明，再接入完整授权快照、原生目录分页/变更游标与真实 HTTP/OAuth 验证。

新增 7 项测试：完整覆盖门禁、只读凭据即使绑定所有者也不能获得管理写权限、实时撤权、管理员与委托上限同时生效、方法替换不执行正文、不存在/过期凭据拒绝、禁用身份显式认证失败。相关 67 项 MCP/服务/L1/L2/L3/向量输出回归通过，日志 `artifacts/retrieval-capacity/tool-authority-regression.log`。初次测试因合成凭据摘要不是合法 64 位十六进制导致 5 个 fixture 错误，修正测试后通过，保留 `tool-authority-initial.log`，未放宽原凭据格式校验。

未运行本轮完整回归，不挪用之前完整结果；未改数据库结构、公开接口、权限、凭据、线上或 Hermes；未打包、推送、部署。

## L1、处理任务与画像声明扩展

当前增加 34 项实际方法声明，累计 43/300 项已核对，257 项待审，0 方法不符；未启用公开目录过滤。清单 `artifacts/retrieval-capacity/native-tool-authority-l1-profile-inventory.json` 保留首批清单不覆盖。

核对不只看入口 `_command`：缓存创建/修改/恢复及处理绑定会经 `_head`、source 或 Skill 读取，因此正常新动作要求 read/write；压缩 worker 经 queue.claim 再要求 work，手动总结也显式要求 work。普通压缩入队、手动提取入队不要求 work。画像列表/文件/选择/上下文读取要求 read，修改已有画像/文件和切换选择要求 read/write；新建空画像仅要求 write。`copy_from` 分支额外读取原画像，目录粗粒度声明仍允许无 read 的空画像创建，复制时由实际方法要求 read，不能用目录声明替代参数分支校验。既有幂等 receipt 读取路径也不由目录预览重新定义。

常驻摘要入队与策略修改、固定上下文选择为 read/write；摘要/策略/固定引用/当前有效内容检查/工作上下文读取要求 read。Skill 历史经 SkillRegistry.get 检查 read。没有以队列名或工具前缀概括授权，也没有把所有带模型的动作误当 work。

新增测试证明：read 和 write 分散在两个 scope 时，不能拼成同一 scope 的修改权限；同一 scope 获得完整权限后才可见；外层只读委托不能被内部更宽凭据扩大；无 work 时入队可见但 worker/手动总结隐藏。额外调用真实命令确认：仅 write 可新建空画像，复制已有画像因无 read 拒绝；worker 即使队列为空也仍要求 work。新测试使本模块共 12 项通过；相关回归（新增最后两项前）243 项通过，最后两项与完整 12 项另行通过。日志 `tool-authority-l1-profile-regression.log`、`tool-authority-l1-profile-native.log`。没有运行本轮全套回归。

首轮声明将 context_pins_get 误写成 inspect 方法，完整性测试检测到了 mismatch；已按实际服务绑定区分 get 与 inspect，保留首轮失败日志 `tool-authority-l1-profile-initial.log`，没有绕过门禁或修改实际工具。公开目录、既有命令、线上/Hermes、权限和凭据均未改动。

## L2 审核、查实租约与自动晋升声明

新增 24 项实际绑定，累计 67/300 核对，233 项待审，0 mismatch，完整性门禁仍拒绝启用。清单：`artifacts/retrieval-capacity/native-tool-authority-l2-inventory.json`。覆盖 knowledge_review_get/feedback/assess、verification 的读取/领取/续租/重试/报告、automation_policy 与 evaluate、promotion_policy/check/dispatch/run_one、pipeline_dispatch/run_once、vector_build、resident_summary_refresh。

逐方法及内部委托核对结果：人工评估要求 read/accept，不要求一般 write；反馈要求 read/write。普通查实领取、续租、重试和报告要求 read/work；adjudicate 阶段、裁决任务及 apply_assessment=true 另需 accept，仍由原生方法按任务和参数检查。目录声明不能把整个 verification 工具都限制为 accept，也不能让普通查实工作者因为看得到工具就能执行裁决。

promotion dispatch/run_one 要求同 scope 的 read/accept/work，不用 write 代替 accept。pipeline 调度/执行及 resident refresh 要求 read/write/work；直接 vector_build 要求 read/write，没有凭空添加 work。策略修改要求管理员身份与 write；策略和晋升就绪检查读取要求 read。声明仅为正常动作的粗粒度目录门槛，所有输入、任务所有权、租约/CAS、模型配置/出站、证据及幂等重放条件继续由实际命令校验。

新增 5 项实际边界测试：read/accept 且无 write 可按证据追加 needs_review 评估；普通 read/work 工作者只能领取 verify、不能领取 adjudicate；数据库已有 accept grant 也不能越过只含 read/work 的凭据上限；accept 分散在其他 scope 不能拼出 promotion 权限；read/work 且无 write/accept 可提交查实建议，但 apply_assessment=true 被拒绝，随后原租约仍可正常提交提案，报告 applied=false 且原审核仍为 needs_review。没有提高评分或自动采信的测试假象。

本模块 17 项通过（`tool-authority-l2-native.log`）；相关 190 项回归通过（`tool-authority-l2-regression.log`，包含最后报告案例加入前的 16 项），涉及审核、查实消费者/模型、自动化、晋升结构冲突、流水线及 HTTP/MCP。没有运行本轮完整套件。公开目录过滤、原命令授权、数据库结构、线上/Hermes、权限、凭据不变，未打包或部署。

## Skill、插件与 Git 声明

新增 29 项，累计 96/300 核对、204 待审、0 mismatch；仍不启用全目录过滤。清单：`artifacts/retrieval-capacity/native-tool-authority-skills-plugin-inventory.json`。

核对 SkillRegistry、PluginRegistry、SkillGit、GitRepository、GitPublication 的入口和内部委托：Skill 读取/导出/预览/历史来源要求 read，编辑/恢复/导入草稿要求 read/write；发布或绑定既有发布记录另需管理员身份。插件清单、配置历史和审查预览要求 read；配置/审查应用走 `_command(...,'admin',...)`，要求同 scope 的 read/admin 及管理员身份，不能错误地额外要求一般 write。Git 配置复用 PluginRegistry，因此也是 read/admin 加管理员身份。

Git 仓库读取请求需要管理员身份及 read/write，显式重试还要求 work。Git 发布请求、审批、观察和准备重试需要管理员身份及 read/write；准备重试通过专用原生入队，不等于修改仓库读取任务租约的 retry，不凭“retry”后缀猜测需要 work。列表、状态和发布预览要求 read；请求所有权、插件能力、既有仓库身份、远端观察、CAS 及显式审批仍由实际方法检查。以上只声明已有工具权限，未访问仓库、创建凭据或授予插件能力。

本轮新增 5 项边界测试：普通作者可保存草稿但不能发布/批准插件；管理员的 read/admin 且无一般 write 凭据可保存禁用状态的合成插件配置，但不能发布 Skill；所有者 read/write 且无 admin 凭据也不能改插件；Git 只读清单与请求/重试权限分开；发布准备重试与仓库读取任务重试不混淆。权限模块现共 22 项。相关 127 项全部通过，涵盖 Skill、插件 SDK/升级/worker、Git 包含证明/读取/发布/写入以及 MCP/服务，日志 `tool-authority-skills-plugin-regression.log`。首轮 21 项也通过，日志保留。

未运行本轮全套测试；没有改变公开目录、实际命令权限、数据库结构、线上、Hermes、凭据或外部资源，未打包/推送/部署。

## 来源、实体、断言与图谱基础声明

新增 30 项，累计 126/300 已核对，174 待审，0 mismatch；完整性门禁与公开目录状态不变。清单：`artifacts/retrieval-capacity/native-tool-authority-knowledge-inventory.json`。

来源录入、实体登记、候选断言创建的基础权限为 write，未因返回 ID 或内部查重而虚构 read；读取来源/断言、知识列表/详情/图谱/冲突、身份键/认证记录、证据贡献与 capabilities 要求 read。已有实体/断言修改、标签及布局保存、知识编辑要求 read/write；影响已采信版本的实体字段/类型修改和 L3 知识编辑另需 accept，由实际命令按对象引用和 layer 参数检查。目录可见不是编辑任意 L3 的许可。

断言采信、身份/来源认证、晋升及撤回预览/应用要求 read/accept，不以 write 代替 accept。撤回通过原生 acceptance 状态追加处理，保留正文/来源/历史；声明没有增加删除权限。source_descendants 是 maintenance 元数据工具，使用 maintenance 凭据上限并由底层检查管理员身份，不误加普通 read 或独立 admin 委托权限；未将其他待核对的来源清理工具笼统归入该规则。

新增 4 项边界测试：只 write 可录入合成来源和候选断言，随后读取明确拒绝；read/accept 可采信但看不到普通修订；仅 read/write 修改已被 L3 引用实体被拒绝且修订不变，增加 accept 后同一原生命令成功；所有者仅 maintenance 凭据可读取来源派生元数据，未获得来源正文读取权。权限模块现共 26 项，相关 142 项全部通过，覆盖知识读取/编辑/撤回/冲突、来源派生、类型历史、规范身份和已采信端点编辑、MCP/服务。日志 `tool-authority-knowledge-regression.log`；首轮 25 项通过日志保留。

未运行本轮全套回归；未启用公开目录过滤，未改数据库结构、原生命令权限、线上、Hermes 或凭据，未打包/推送/部署。

## 提取决策、证据撤回与历史审核声明

新增 26 项，累计 152/300 已核对、148 待审、0 mismatch；门禁仍拒绝不完整覆盖，公开目录过滤未启用。清单：`artifacts/retrieval-capacity/native-tool-authority-extraction-inventory.json`。

Extraction 的入队要求 read/write、执行还需 work；任务/提案/决策历史/重新审核与错误关联预览要求 read，正式 resolve/reopen/link_correction 则要求 read/write/accept。只读不等于低权限：EvidenceWithdrawals.preview 与 apply 都明确要求 read/write/accept；EvidencePropagation 的跨版本预览和应用除此之外还检查管理员身份，不能因方法名包含 preview 就削去真实权限要求。

HistoricalReconciliation 的任务、上下文、解决/恢复预览要求 read；领取、续租与报告要求 read/work；请求人工历史审核、应用解决、恢复历史采信要求 read/write/accept。报告为建议，不能替代正式解决或恢复；租约所有权、任务输入、引用原文与来源版本条件仍由实际命令检查。

本轮新增 3 项测试，权限模块现共 29 项：提取入队可见而无 work 的执行被拒，增加 work 后空队列正常 idle；单版本撤回预览缺 accept 被拒，具备权限的普通身份可预览且零写入，仍不能跨版本传播预览；即使普通身份凭据含 admin 上限也因非管理员而拒绝跨版本预览，所有者完整权限可预览且零写入；历史工作者可领取/提交报告但看不到正式解决与采信恢复。前述多个分支在同一单版本撤回案例内验证。

相关 178 项全部通过，包含权限模块 29 项，覆盖提取/决策/重开/关联纠错、证据撤回/传播及 HTTP、历史审核、MCP/服务。日志 `tool-authority-extraction-regression.log`，首轮 29 项通过日志保留。没有重新跑全套测试，没有修改公开目录、原生实际授权、数据库结构、线上、Hermes、凭据；未打包/推送/部署。

## 实体身份工作流与迁移记录读取声明

新增 27 项，累计 179/300 已核对、121 待审、0 mismatch；清单 `artifacts/retrieval-capacity/native-tool-authority-identity-inventory.json`。公开目录过滤依然未启用。

逐一核对 EntityMergeCommands、EntitySplitCommands、EntitySplitAliasCommands 的每个入口调用：preview/get/list/compensation_preview 走 `_authority(...,write=False)`，要求管理员身份与 read；apply/compensate 走 write=True，要求管理员身份及同 scope read/write/accept，实际 `_command(...,'admin',...)` 和写入冻结门禁继续有效。SplitIdentityPreview 同样从管理员只读预览和 identity_inventory 取得身份盘点。没有将历史回执读取误当重新执行权或当前可补偿证明。

entity_source_domain_candidates 经已有来源读取，要求 read；LegacyAccess.resolve、LegacyEntityTools.get、LegacyFactTools.read 仍要求原 scope 的 read，不因历史 ID 或诊断动作授予审核、修改、模型或跨 scope 权限。迁移隔离区 inventory/targets 显式要求管理员身份和 read，而 get/list 通过现有批次绑定与 read 检查，不误把全部指定记录读取改成管理员专属。migration_quarantine_resolve 和旧版修改路径仍待单独核对，未套用读取规则。

新增 3 项边界测试：所有者仅 read/admin 可读取合并/拆分/别名历史并实际生成合并预览，零写入且 authorization_granted=false；同一身份尝试正式合并因缺 write/accept 被拒绝，仍零写入；普通身份即使委托权限包含 admin/read/write/accept 也不能越过管理员角色检查；普通 read 可见指定迁移/旧 ID 读取，不能看管理员隔离区全量盘点，所有者 read/admin 可实际盘点空 scope。多个入口和分支组合在同一案例中验证，权限模块现共 32 项。

相关 153 项全部通过，包含上述 32 项以及合并、拆分、带原笔记保护的别名释放执行、隔离区、旧整数 ID 读取、规范身份和 MCP/服务。日志 `tool-authority-identity-regression.log`；首轮 32 项通过日志保留。没有本轮全套测试，没有修改实际授权、公开目录、数据库结构、线上/Hermes、凭据，未打包/推送/部署。

## 配置交付与同步观察声明

新增 29 项，累计 208/300 已核对、92 待审、0 mismatch。清单：`artifacts/retrieval-capacity/native-tool-authority-sync-inventory.json`。公开目录过滤仍未启用，尚未核对的实际远端发送路径没有套用状态读取规则。

配置文档 get/list 要求 read，write 要求 read/write，显式冲突 resolve 还需管理员身份；画像冲突预览和交付 preview/list/status 要求 read，冲突解决需管理员身份及 read/write，交付 stage/retry 还要求 work。Trilium 连接 get 要求 read，configure 经迁移批次读取需 read、修改需 write 且管理员身份；实体同步快照、映射与身份状态、推送 intent 归档读取要求 read，push_stage 需管理员身份及 read/write。

注意同样的 get/status 后缀不是权限依据：Trilium adoption get 的实际实现为普通 read，status 显式检查管理员身份；身份审查 sources/preview/get/list、笔记 inventory、主笔记选择 get 与同步 pause get 都要求管理员身份及 read。pause set 还需 read/write/accept，不因 paused=false 或只改同步状态就免除采信权限。以后目录可见仍不表示连接已启用、宿主允许网络、远端凭据有效或拥有发送许可。

新增 3 项测试，权限模块现共 35 项：普通身份可实际读取空配置文档/映射列表和画像交付预览，host_files_changed=false、persistent_intent_created=false 且零数据库写入；所有者无 work 的画像 stage 实际拒绝，增加 work 后目录门槛通过但同步恢复仍因无 accept 拒绝；所有者 read/admin 可实际盘点空笔记集合，普通身份即使带 admin 委托上限仍因角色非管理员而拒绝。没有执行任何真实端点读取或发送。

相关 212 项全部通过，覆盖配置同步、画像交付/应用、Trilium 连接/同步身份/暂停/笔记盘点/身份审查暂存与 MCP/服务。日志 `tool-authority-sync-regression.log`，首轮 35 项通过日志保留。没有运行本轮全套回归；未修改实际命令授权、公开目录、数据库结构、线上/Hermes、权限或凭据，未打包/推送/部署。

## Trilium 实际执行通道声明

新增最后 17 项 Trilium 原生工具声明，累计 225/300 已核对、75 待审、0 mismatch。清单 `artifacts/retrieval-capacity/native-tool-authority-sync-execution-inventory.json`。全目录过滤仍未启用；“已核对”仅指现有授权路径，不是新批准远端操作。

逐层检查 TriliumTools、TriliumPushQueue、TriliumPushDelivery、TriliumAdoption、TriliumIdentityIntents/Delivery、NoteSelections：adoption stage/send/confirm/cancel、观察/绑定既有笔记、push enqueue/confirm/reconcile 要求管理员身份及 read/write；push_run_one 还经 queue.claim 要求 work。身份审查 stage/send/confirm/cancel、主笔记 select/cancel、pull_apply 则额外要求 accept。取消并非统一权限：adoption cancel 不要求 accept，身份回写取消和主笔记选择取消仍要求 accept。

宿主允许读/写、插件能力、连接配置版本、现有 mapping/intent、原生入队凭据、执行身份、租约、条件写、独立身份审核及未知远端尝试等检查仍在原方法和回调中；目录声明不读取秘密、不开启网络、不把对账当发送，也不授权创建笔记或直接恢复同步。

新增 3 项测试，权限模块现共 38 项：所有者 read/write/admin 可见普通同步操作但不能取消身份回写，实际拒绝且零写入；adoption cancel 在同样凭据下可通过授权后返回精确 NOT_FOUND，无 write 则先拒绝，均无数据库写入；push 入队与 worker 的 work 要求分开，增加 work 仍不能冒充 accept。相关 160 项全部通过，包含完整身份审查发送/确认、接管、主笔记选择、推送条件写/队列及 HTTP 工具的合成测试，日志 `tool-authority-sync-execution-regression.log`。首轮 38 项通过日志保留。

没有本轮全套回归，没有真实远端发送或业务笔记写入，没有修改公开目录、实际授权、数据库结构、线上/Hermes、凭据；未打包/推送/部署。

## 维护、遗忘恢复和会话快照声明

新增 29 项，累计 254/300 已核对、46 待审、0 mismatch；清单 `artifacts/retrieval-capacity/native-tool-authority-maintenance-inventory.json`。公开目录过滤仍未启用。

Forgetting 的元数据影响/签名计划/请求记录与取消/本地停用/日志导出与重放/恢复目录导出核对和屏障管理，都沿原生 maintenance 权限运行；该权限在底层要求管理员身份，不能用一般 write 或只带 admin 字符串的普通身份替代。维护 configure 另显式检查 `_admin`。这些工具即使会更新停用/恢复记录，也不误要求普通 write，从而能在冻结 scope 正常工作；声明不授予内容删除或外部清理能力。

扩展 Requirement.recovery_metadata，明确仅 scope_maintenance_get 对 read 使用原生 `_authorize(...,recovery_metadata=True)`。权限预览将该标志传给原授权函数，普通 read 仍使用 false，不把 metadata 例外推广到所有读取。恢复屏障已 armed 时，维护状态和 maintenance 恢复目录仍可见，正文/知识检索继续隐藏。所有者身份不能绕过委托 read 权限本身。

本批也核对 accepted_get、note_targets、谓词策略 get/history/configure、resident worker/来源影响，以及 session stage/finalize/get/part：会话 stage 仅需 write，finalize 通过调用者的已有快照读取需 read/write；谓词策略配置要求管理员身份及 write；resident worker 要求 read/write/work，来源影响为 maintenance。没有按“读取/修改”名称给维护类工具套错误权限。

新增 3 项实际边界测试，权限模块现共 41 项：冻结合成 scope 后用真实空恢复目录建立 armed 屏障，验证维护状态和恢复状态可读且零写入，memory_search 继续报 SCOPE_RECOVERY_REQUIRED；普通 read 只能查看维护状态，不能记录遗忘请求或管理恢复；只 write 可暂存会话片段，不能完成需读取的 finalize。相关 201 项全部通过，覆盖维护/遗忘影响/计划/请求/停用/重放/恢复目录、会话、谓词、常驻摘要及 MCP/服务；日志 `tool-authority-maintenance-regression.log`，首轮 41 项通过日志保留。

没有本轮全套回归，没有修改原生命令权限、公开目录、数据库结构、线上/Hermes 或凭据，未打包/推送/部署。

## 全局索引授权守卫与旧兼容写入声明

新增 13 项，累计 267/300 已核对、33 待审、0 mismatch；清单 `artifacts/retrieval-capacity/native-tool-authority-global-inventory.json`。剩余目录为网关相关路径，尚未启用全原生目录过滤。

7 项 lexical 工具均复用现有 LexicalMaintenanceJobs._authorize：管理员身份、专用工作区数据库、选定队列为所有者私有 scope、对数据库全部 scope 有 read/write/work/maintenance、以及已绑定 queue anchor 不变。为此 Requirement 新增有限 guard='lexical_global'，本地权限预览仅调用原生只读授权守卫，不执行工具正文，不复制一套容易漂移的全局规则。LEXICAL_INDEX_SCOPE/WORKSPACE/ANCHOR 的预期准入阻断记为隐藏；未知元数据/配置错误仍上抛，不能伪装成空目录。

旧式 credential.permissions=None 的 lexical 调用在现有 ToolService.call 中仍会建立全部显式权限和 credential.scope_ids 上限。预览为守卫建立同样的嵌套上限；不能因为 permissions=None 就忽略该凭据只覆盖部分数据库 scope。显式权限及外层 request_authority 均保留交集。

本批也核对旧整数实体 retype、fact add/update/remove/feedback 为 read/write，修改已采信实体仍由下层追加 accept 检查；migration_quarantine_resolve 要求管理员身份及 read/write，精确决策证据、可选实体创建确认、endpoint/来源状态等继续在原流程检查，未将读取权限当成隔离区解封许可。

新增 4 项测试，权限模块现共 45 项：部分 scope 凭据不能看全局维护，完整覆盖可实际只读 inspect 且零写入；某队列变共享时直接调用该队列被拒绝，另有合规私有队列时目录仍可见，全部候选队列均共享后才隐藏；外层部分 scope 不能被更宽凭据扩大；permissions=None 仍受原生全局 scope 上限限制；旧兼容写入与管理员隔离区解决分开。多个分支组合在同一案例中。

首轮测试因漏计 fixture 的另一个 scope 而失败；第一次相关回归又因误把一个队列不可用等同于整个工具不可见而失败。均保留原始日志和单项诊断，按实际“至少存在一个可用调用 scope”规则修正测试，未放宽原生命令授权。修正后相关 180 项全部通过，包含权限模块 45 项及 lexical 工具/调度/队列、旧事实写入、隔离区解决、MCP/服务；日志 `tool-authority-global-verified.log`。

没有运行本轮全套回归，未改公开目录、实际授权、数据库结构、线上/Hermes、凭据，未打包/推送/部署。

## 网关声明覆盖完成：300/300

新增 33 项网关声明，现有 300 项全部有方法绑定，0 unreviewed/mismatch/失效声明；`require_complete` 通过。清单 `artifacts/retrieval-capacity/native-tool-authority-complete-inventory.json`。complete=true 仅代表声明覆盖，不代表工具已按权限隐藏、全部输入条件满足或线上迁移完成；runtime_filter_enabled=false。

网关状态/本人调用清单/lookup/批准回执/对账历史等为 read，跨本人调用清单仍由参数分支要求管理员；管理员路由读取为 read/admin 身份，管理预览/审批/对账/本地恢复按原路径需要 write，不能以 preview 后缀断言只读权限。route_preview 的禁用分支只需 write/admin，启用分支经插件读取再要求 read，实际 apply 返回策略还需 read；声明保留其最低正常分支门槛，原命令继续检查具体参数。未发送调用的取消走原生 `_command(...,'read',...)`，仍受调用归属、是否已发送与终态条件约束，不虚构一般 write 权限。

上游发现和验证请求需要管理员身份及 read/write/work；不把 queued 或工具描述当作成功调用。OAuth activation/suspension 需要原凭据库所有者及 read/write，recovery_check 需 read/maintenance。新增有限 guard='upstream_owner'，无既有宿主时隐藏，已有宿主时仅调用原生 vault._owner 验证身份，不打开凭据记录、租约或 provider 请求。共享引用范围、绑定、现有 grant、配置/CAS、准备的具体 provider 与恢复锁校验仍在实际方法，目录预览不检查或授予它们。

本轮新增 3 项边界测试，权限模块现共 48 项：普通调用者可读自己的空调用清单，指定他人身份拒绝；发现/验证要求 work，本地恢复预览也需 write；真实本地空凭据库只允许原所有者看 OAuth 管理工具，第二名管理员仍隐藏，未读取 token 或准备真实 provider。完整性测试调整为现有全覆盖通过后注入一个合成未知工具，仍必须拒绝激活，防止今后新增工具未审核时静默遗漏。

相关 168 项全部通过，含上述 48 项与网关管理/路由/对账/本地 executor 恢复、既有 OAuth 激活、MCP/服务；日志 `tool-authority-gateway-regression.log`。首轮 48 项通过日志保留。没有本轮全套回归。下一步接入原生目录过滤、完整分页和授权变化游标，并验证实际 HTTP/OAuth 列表；这部分仍未实现。未改变现有公开目录、实际授权、数据库结构、线上/Hermes 或凭据，未打包/推送/部署。

## 接入实际原生工具目录（本地，完整回归进行中）

ToolService.native_descriptors 在原生只读快照与请求权限交集内重新检查凭据有效性、身份及现有 scope 权限，只返回声明可见的原生工具；声明覆盖不完整或方法绑定变化时整个目录报 TOOL_AUTHORITY_INCOMPLETE，不悄悄遗漏未知工具。运行路径跳过源码文件/行号读取，仅开发审计保留这些定位信息。该过滤没有替代实际命令授权，不会按工具可见性放行资源、参数、CAS、租约或 provider 请求。

MCP tools/list 现在无论网关是否启用都执行统一分页，每页至多 50 项、描述预算 786432 字节。原生和现有路由目录在一个 Core 读取快照中生成。游标绑定凭据摘要/身份/范围/有效期、有效外层权限交集、实际可见描述和网关错误状态；可见目录变化、凭据替换、撤权或冻结影响权限后旧游标要求重新列表。普通内容变化没有改变目录时不虚构失效。网关目录失败时原生回退也走同一分页预算；带旧游标时失败明确要求重启，不返回半份未分界目录。

POST /v1/tools/list 保留现有无参数的一次完整列表形状，但内容使用同一授权过滤，供现有 PlatformClient.tools 消费。MCP 测试调用者已改为跟随 nextCursor；不能把首屏当作完整目录。两个服务共用现有静态凭据/OAuth 身份和授权检查；旧协议的 outputSchema 处理沿用原规则，现有上游结果透传不变。

新增 8 项真实认证环回 HTTP 目录测试：只读列表隐藏写入/管理、普通 HTTP 与完整 MCP 分页一致、所有者完整分页可重复/无重复、撤权失效旧游标且新目录为空、凭据绑定、未知工具闭合失败、禁用账号认证失败、冻结仍保留读取而隐藏写入、网关失败回退也分界（部分在一个案例中组合）。另新增真实本地 OAuth 同意/换 token/只读分页/撤销后拒绝测试。初次 OAuth 新案例误放在 ConcurrentShutdownTests，保留失败记录；已移回 OAuthHTTPTests，单项及最终回归通过，服务逻辑未为此放宽。

相关 195 项全部通过，日志 `artifacts/retrieval-capacity/native-catalog-final-verified.log`，覆盖普通 HTTP/OAuth、既有客户端、MCP L1/L2/L3 输出、向量/混合检索、只读池和网关。原生目录开启后的完整回归已另行启动：`artifacts/retrieval-capacity/core77-native-catalog-full/`，900 份源码/页面资源固定；不得引用此前完整结果当作本次全量验收。完整结果待回读。没有网页变化，无 Node/浏览器新验证主张；未打包、推送、部署、安装依赖或修改线上/Hermes、权限、凭据。

仍需继续：全量回归收尾、capabilities 工具组元数据与目录的一致性评估、剩余工具的严格输出契约及整体原型的未完成设计，不把此目录功能当整体目标完成。

## 完整回归发现的目录消费者更新

首轮完整 4100 项已实际结束：4046 通过、52 跳过、1 失败、1 错误；四组均完成，900 份冻结源码未变。结果保留 `core77-native-catalog-full/result.json`，没有生成通过回执。两处分别为 `test_entity_redirect_service...test_mcp_descriptor_and_actual_call` 只从第一页找工具导致 StopIteration，以及 `test_hermes_adapter...test_verification_tools_over_http_preserve_proposal_and_permission_boundary` 在无 work 权限时仍期待查实工作提示。

已只修改这两份测试，运行代码与权限声明相对首轮冻结版本完全未变，摘要比对确认无其他源码变化：实体描述发现跟随 nextCursor；Hermes 测试改为无 work 时工作工具不注册（CLIENT_UNKNOWN_TOOL），新增 work 后显式 initialize 刷新目录并实际完成原查实报告流程；随后撤销 work，旧缓存工具调用先被实际服务器拒绝（CLIENT_REMOTE_ERROR），刷新后工具与提示均消失。没有让适配器重新暴露无权工具或放宽执行权限。

修正后相关 218 项全部通过（原 195 项加实体 HTTP/MCP 与 Hermes 两模块 23 项），日志 `native-catalog-compatible-verified.log`。该结果证明本地实际兼容路径，不是线上 Hermes 验收。

已重新固定同样 900 份当前源码运行完整复验，路径 `artifacts/retrieval-capacity/core77-native-catalog-verified/`，原失败目录不覆盖。复验仍在运行；仅在最终结果成功、分配/启动覆盖一致、新增案例无跳过及源码摘要不变时执行其 finalize.py 生成回执。整体目标仍未完成；未打包、推送、部署或修改线上/Hermes、权限及凭据。

## 后续一致性问题的只读观察

在完整复验保持源码冻结期间，使用另一份隔离合成数据库验证只 read 身份：native_descriptors 返回 110 项授权工具，memory_capabilities 当前精选组共列 111 个不同工具，其中 75 项不在该身份授权目录，数据库写入为 0。证据 `artifacts/retrieval-capacity/native-capabilities-catalog-observation.json`，只存权限布尔值/工具名与数量，无凭据或业务正文。该差异不放行调用（权限仍在服务端），但会误导 Agent 工作说明。

待完整复验收尾后，复用目录权限计算，按 capabilities 的显式 scope 在同一读取快照过滤其组描述，保留 catalog_complete=false（精选组不是全目录）及逐次调用重验语义。需要验证 scope 间不同授权不能串用、撤权及刷新后说明一致；不能从用户传入 principal_id/权限或按名称猜测身份，也不以另一凭据代替当前调用者。当前尚未修改运行代码。

## 原生目录过滤阶段最终本地验收

修正消费者测试后的完整复验已经结束：4100 实际运行，4048 通过、52 按既有条件跳过，零失败/错误；四组退出码均 0，分配/启动用例 ID 多重集合完全一致，新增 65 项（权限声明/目录/OAuth 与本阶段前向量输出案例）均实际运行且无跳过，900 份冻结源码/页面资源摘要不变。原生单独相关 218 项全部通过，其日志摘要也绑定在回执中。

回执：`artifacts/retrieval-capacity/core77-native-catalog-verified/acceptance-receipt.json`，由同目录 finalize.py 在最终结果成功后生成；原失败全量目录及独立诊断日志保留，未用修正后结论覆盖原记录。该验收覆盖原生 HTTP/MCP、OAuth、既有网关、Hermes 本地兼容消费、分页/撤权/冻结及全部当前自动化测试的实际适用范围，不声称独立 SDK、真实 Agent 线上加载或未执行的可选浏览器条件已验证。

该阶段已完成 300 项声明与原生目录过滤/分页接入；整体原型目标未完成。下一步是已观察到的 memory_capabilities 工具组说明与当前 scope 授权目录一致性，另有其余输出契约及原型设计项待继续。没有新界面改动、依赖安装、新正式包、推送、部署或线上/Hermes、权限、凭据、真实模型变更。

## 能力工具组与具体作用域目录一致

ToolService.call 在 memory_capabilities 分支建立一个只读 Core 快照，生成权限布尔值和原精选说明，再以同一有效凭据/同一 scope 的 native_descriptors 过滤组内容。新增 `groups_filtered_by_scope_permissions=true` 明确过滤语义；保留 schema seraph.memory-capabilities/1、catalog_complete=false（精选子集）及 tool_visibility_grants_permission=false，不把可见工具等同于任意参数/对象准入。

权限预览与 native_descriptors 新增仅内部使用的 scope_id 投影参数：必须是凭据既有 scope，不能修改凭据身份、范围或权限；默认原生目录仍取所有授权 scope 的可见并集，能力说明只取本次显式 scope。全局索引守卫仍使用原始全部凭据范围，不能因为投影而放宽全数据库要求。普通 HTTP、MCP、OAuth 都经共用调用分支。目录校验继续要求有效已注册/可解析凭据，直接构造的合成凭据测试已明确注册；未提供绕过检查的开关。

新增 9 项真实环回 HTTP/MCP/原生事务测试：只读说明为授权目录子集；同一凭据在另一 scope 有 write 不会泄入当前 scope；撤回 write 后权限标志和工具组同时变化；所有者的 read-only 委托不暴露管理员动作，read/admin 可见管理员预览但无写执行；嵌套上限与不可用 scope；普通 HTTP/MCP 一致；未知工具拒绝整份说明；两次描述构造来自同一 query_only 事务身份且零写入；未注册凭据明确拒绝。既有 OAuth 测试追加只读工具组为其完整目录子集，保留撤销后 401 验证。实体规范身份测试改为普通身份不能从说明看到合并管理预览。

首轮相关 119 项通过；扩展相关 177 项全部通过（含新增 9 项），覆盖目录、授权、平台/MCP、实体身份、Hermes、真实 OAuth、客户端、上下文/预取与只读池。日志 `artifacts/retrieval-capacity/capability-catalog-regression.log`。相同合成只读条件的前后观察：授权原生目录仍 110 项，精选组由 111 个不同工具减为 36 个，组内不在目录的工具由 75 个降至 0，写入为 0；修正后证据 `native-capabilities-catalog-verified.json`，原观察保留。

本轮未重跑完整套件；之前 4100 项回执只证明目录阶段冻结版本，不能当成本轮全量验证。没有修改数据库结构、网页、真实授权数据、线上/Hermes、权限或凭据，没有安装依赖、正式打包、推送或部署。剩余工具输出契约与整体原型设计仍待继续。
