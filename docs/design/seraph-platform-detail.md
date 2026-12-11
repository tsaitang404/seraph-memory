# Seraph 记忆平台详细设计

版本：0.1 设计基线；日期：2026-11-29；状态：分阶段实现中，尚未完成整体验收。
适用仓库：`/data/code/My/seraph-memory`。

Seraph 从 Hermes 插件演进为独立记忆与技能平台。Agent 是记忆生产者、使用者和查实执行者；平台负责持久化、身份解析、证据评估、自动处理、统一纠错及分发。更换 Hermes、DSH 或 OpenClaw 不改变核心知识身份，也不要求搬迁一份新的记忆库。

本文件是目标行为的设计基线，与 [原型说明](../platform-prototype.md) 配套；两者冲突时，本文件描述目标行为，原型说明描述演示行为。下文原始代码盘点为设计时快照，不代表当前源码。当前开发以 `seraph_platform/` 为主，已加入持久化、共享应用服务与网页界面；分阶段验证记录见各专题设计文档，不能将某一阶段通过视为整体完成。

当前未封存开发版本为 Core91（以 PlatformStore.SCHEMA_VERSION 为准），最后封存包为 Core64 / 0.3.0-91。本地验证与线上状态
分别核对，本文不据此宣称线上升级。公共实体合并/补偿工具及 L2/L3/实体列表
网页入口已有本地验证，支持竞争笔记保留暂停、历史回读及未知交付恢复；
待核实笔记/失效引用的核心审核页面也已有本地验证，复用原处置与稳定实体，
不自动批准知识或启动同步。候选端点拆分、回执/历史与受保护补偿已有本地工具和网页入口；
Core71阶段命令通过完整回归，网页通过541项JS与18条真实浏览器验收。限于已核实的独立实体且无映射笔记。
Core72已加入逐修订端点解释的不可变存储，知识详情、检索最终身份注释、上下文与图谱读取开始使用同一解释；保留解释已参与入库唯一性和显式提案关联，当前修订可复用，历史身份冲突拒绝自动合并；知识处置的内部原子准备及查实上下文v4已本地验证，历史查实的Agent领取/报告及独立身份显式处置协议已实现，历史采信已有独立审核绑定与显式恢复接口，历史处置/恢复网页入口已有本地认证浏览器验证，知识准备已有前后保护快照、内部补偿预览和原子补偿提交，保留解释的跨组件引用盘点已修正并加入只读契约，普通修订的未变固定端点复制已实现并在本地验证，合并保留键的逐修订所有者盘点已补齐，固定端点候选的多证据原子继承已接入本地实现，Core75 将已有跨版本撤销流程扩展至已归因的原生命令原始贡献并增加受控迁移；合并/拆分候选及补偿阶段已接入统一原子批处理，补偿候选可选择原历史固定含义，合并/拆分检查点已绑定相关历史固定记录并拒绝过期计划；当前固定端点可凭精确独立审核生成改义候选，Core76已沿活动继承链校验审核有效性并通过现有重评任务阻止晋升/暂停自动采信，继续核对原键归属；但保留解释的全域写入保护、键归属转移、完整身份/笔记拆分及提交后补偿仍待完成；完整拆分原子命令、旧适配器实体过滤和历史身份编辑仍待完成，不据此宣称完成迁移。
任意拆分的别名/强键/笔记处置及冷启动/混合并发容量门槛仍待完成。
其他 Agent 的实际兼容验收按用户决定暂缓，不以接口存在代替真实 Agent 验证。

### 当前增量与整体回归状态

自动调整的混合实体元数据/知识候选已有本地公共合同、持久任务、默认 worker 和历史页面验证；新候选不继承旧置信度或 L3 采纳。身份迁移新增有界任务清点、同事务执行者绑定和内部明确确认的原生合并任务完成路径，已验证写入/完成共同提交、故障回滚、历史采纳保留及原生补偿。此内部路径未接自动合并配方；普通/限定关系的自环、实际知识投影碰撞、任意拆分分配、完整处理流程展示与发布/容量门槛仍须继续完成。详细阶段合同以 automatic-adjustments.md 末节及对应本地回执为准。

随后新增原登记同一性声明的被动保留：仅对全版本无条件、无固定端点的正向 seraph.entity.same_as 声明保留原端点/键/证据，不生成自环候选、不转移评分或 L3。原生写入/补偿与任务完成验证保留快照，网页预览解释保留数量。146 项相关 Python、31 项服务/目录（有重叠）、820 项 Node 及带声明/竞争笔记的认证浏览器闭环通过；详见自动调整和实体合并专题末节。该增量晚于下列全量结果，自动身份合并调度与实际知识碰撞仍未完成，未改线上/Hermes。

再后续增加知识碰撞的只读键分组，区分当前结构匹配和历史/kind/time/固定含义/保护/跨组冲突，复用原预览工具，不清除原生阻碍。130 项相关回归和三个实际 MCP 协议只读调用通过；这是后续原生知识归并的审核依据，尚未实现归并写入或检索去重，也不包含在下列旧全量冻结结果中。

Core85 新增版本化规范知识关联的内部持久化与解析基础：保留原断言、物理键、证据、评分与 L3；关联依赖准确当前修订、结构化身份摘要、原生命令回执和同事务提交。关联失效时拒绝解析，可显式解除。尚不让入库、检索或证据归并采用该关联，不开放公共写工具，也不清除实体合并的原生阻碍。此次增量不包含在下列旧全量结果中，验收见实体合并专题及独立本地记录。

随后补齐规范知识组件的反向成员清点：根/任一成员入口返回同一成员集合与检查点，入边过期或超预算则整体拒绝，知识/证据/审核状态变化使摘要失效。7 项新增检查及 89 项关联回归通过；仅作为证据归并前的完整输入基础，仍不授权归并或改变线上。

跨关联知识的证据清点已复用原生继承谱系，按来源版本归组并保留原始/活动根，防止把关联数量当作独立支持。新增 10 项合成检查及相关 97 项回归通过；仍未接来源可用性完整审核、持久跨断言谱系或证据采用，自动评分/归并边界未放开。

再后续的证据计划 /2 已复用原生来源可用性与 scope/global 变更守卫，来源更新、祖先争议、隔离、本地停用及审核变化均影响结果或摘要；9 项新增和 130 项相关回归通过。来源可用不是事实可信或归并授权，端点审核、生命周期、跨断言持久谱系与采用/补偿仍待完成。

知识状态门禁已加入证据预览 /3 和内部关联激活：人工知识/别名组件锁、撤回/争议、待复核/拒绝、端点审核失效和时间边界均阻止继续采用；固定含义不随后续实体重定向改义。新增 10 项检查，最终 159 项相关回归通过。依然保留 L3 和旧回执，未实现最终证据采用/跨断言谱系写入及补偿，未改线上。

归并输入现可通过内部命令持久化到既有不可变日志：同事务重算完整预览、权限及明确确认，重复提交复用原回执，后续变化标记输入过期，保留全部知识/L3。新增 10 项及最终 161 项相关回归通过。仅固定输入，未建任务或接 worker、未授权采用；任务自身写入与真实依赖变更的区分、最终证据谱系及采用/补偿继续待完成。

准备回执 /2 已加入跨重开的队列日志复核：只有完整语义不变、日志连续且期间仅有准备回执自身及队列/计数器变更时，才允许输入继续有效；不放宽业务变化、独占执行或归并权限。/1 仍可读。新增 10 项及最终 151 项相关回归通过；实际归并任务与默认 worker、跨断言证据谱系及采用/补偿仍未完成。

持久输入复核任务已接入既有 JobQueue 和默认 PipelineWorker：用实际管理员身份、准确准备回执、稳定任务键与租约代次处理，模型未配置也能完成明确排入的本地复核；其他调用者不会误作废任务。新增 12 项检查，默认循环接入前 227 项、接入后最终 172 项相关回归通过（有重叠，不累加）。任务完成不代表语义等价、独立审核或归并批准；跨断言谱系、实际采用、入库路由和撤销/补偿仍待完成。

语义比较接口现通过单独模型请求对当前成员与规范参考逐一分类为等价/冲突/不同/不确定；明确结论需引用覆盖双方的来源，封闭响应拒绝置信度和批准字段，模型调用前后重查准备、权限和模型版本。新增 12 项及相关 94 项回归通过，均为合成模型；仍未持久化语义观察或证明真实判定质量，也不授权归并采用。

语义观察现已接入持久队列与默认后台：分离模型请求和数据库事务、绑定实际操作者/模型/配方、超时重试与租约恢复，输入变化丢弃结果；历史读取在停用/过期时隐藏模型理由，缺 work 则明确未复核。新增 16 项，相关 189 项回归及元数据状态小修后的 60 项专项通过，包括三种认证 MCP 协议消费。仍是合成模型观察，不授予归并、证据采用或 L3 转移权限；原生跨断言谱系、实际采用/入库路由和撤销补偿仍待完成。

正式提交的明确决策依据已加入：只读模板绑定准确成员/版本/证据及当前语义，核对现有已验证、非模型派生的登记审核来源，并拒绝与全部保留事实共享根/来源族；原生写事务中还需持有 write/accept 并重查准确证明。新增 17 项及最终 146 项相关回归通过。没有自动创建/验证来源，也不把登记不重合当成现实真实性或归并授权；跨断言谱系、实际采用/路由及撤销补偿继续待完成。

此前默认 Python 全量原始运行已结束：5622 次执行、5560 个不同 ID，包含 62 次导入测试类产生的重复执行；5557 次通过、62 次条件跳过、2 次失败和 1 次错误，1912.804 秒，退出码 1。两项失败来自历史 task/4、task/5 夹具误用新版提示词；一项错误来自包说明 schema 83 与源码 84 不一致。原日志完整保留。进程结束后仅修正历史夹具导入和包文档，相关三个模块共 20 项复验通过，原失败三项逐 ID 对应通过；运行代码及 SQL 未改变，不削弱旧配方或封包保护。62 个默认跳过 ID 全部与实际显式通过结果对应，发现清单与执行次数逐项相等。当前结论是“冻结运行时代码全量运行，加测试夹具/文档修复后所涉模块复验”，不是另一次全量零失败运行，也不代表整个设计完成。见 [本轮验收回执](../../artifacts/retrieval-capacity/current-full-regression-acceptance.json)。

同一运行时代码的 818 项 Node 测试、47 项隔离浏览器用例、14 项本地 Hermes/Trilium 兼容用例和 1 项签名包 Caddy 回调隐私用例通过；条件测试按准确 ID 与默认跳过项对账，跳过本身不计通过，显式浏览器默认场景也不代替所有可选分支或全部截图审阅。只使用合成数据及隔离环回服务，未改线上、Hermes、权限或凭据，未安装系统软件或构建新 Seraph 包。下文保留的各阶段“尚未”及历史测试数字描述当时边界，不能单独作为当前全目标完成或未完成的证据；继续以当前源码和对应实际结果核对。

### 最新本地升级回归边界

Core78 为恢复证明读取增加两个版本化查找索引，沿用原生不可变回执和授权检查。当前源码已完成31个模块的315项历史升级相关回归，0失败/错误/跳过，222.607秒；覆盖身份、证据、审核、插件/网关、画像/摘要、映射及恢复证明等模块中的现有测试。受记录的 Python/SQL/测试文件在运行前后摘要一致。日志与含模块清单、文件摘要的回执位于 `artifacts/retrieval-capacity/core78-upgrade-regression-accepted.log` 和 `core78-upgrade-regression-receipt.json`。此结果是升级相关选定集合，不是全套Python/前端/真实浏览器冻结验收，也不证明全部设计完成、生产容量达标或线上已升级。此前4项过期断言已修正，本次重新加载当前文件后全组通过。未封包、提交推送、安装或改变线上/Hermes。

默认worker的正式审核知识→调整提案自动调度已加入本地实现，含版本绑定、分批补扫、有效生产者引用和不带正文的运行状态；相关262项回归通过，仍不执行模型建议的知识修改。详见[自动调整](automatic-adjustments.md)。上面的315项升级回执早于该增量，不替代当前全套冻结验收。

调整链路随后已补本地只读任务接口、单独模型复核、持久化复核队列、默认后台事件分发与历史补扫，以及兼容旧回执的调整阈值/动作设置。当前复核明确区分证据支持与原意等价，任务和补扫固定复核配方；符合当前证据/审核/阈值/人工锁与权限的实体描述润色与标签追加（含同一对象的原子组合），已通过原生事务执行及持久化队列接到默认后台，其他动作仍待实现；详见自动调整专题中的各阶段范围。此前升级与调度回归不覆盖这些后续增量，未据此封包或改线上。

Core79新增原生非唯一别名索引与独立版本元数据，提供历史读取、CAS替换/追加和有界候选查找MCP接口；同名不证明身份、不自动合并。自动规划已以context/3与task/6绑定准确别名版本及原始空基线，保留旧context/1、/2历史读取；自动执行已接通低影响别名追加及描述/标签/别名原子组合，preview/result/4与execution-task/4保留独立修订及历史兼容；界面与线上升级尚未完成，验证范围见 `automatic-adjustments.md`。

来源别名候选发现已提供独立只读MCP，包含原文位置与准确实体/别名版本；弱名称提示已以新配方自动固定到提取任务并传入独立weak_entity_candidates，仍不加入授权entity_ids，引用弱端点的关系进入待审核；已统一可用别名库存及停用后新任务路径，使用候选包/2、context/2和提取v4，旧提示的停用保护保留；版本/历史兼容及验证见 `extraction-pipeline.md`。

Core80新增失效提取任务的持久化分页补扫及Agent调度/查询工具，保持旧任务和显式身份边界；仅新增两个版本化游标索引，尚未封包或部署。验证与剩余边界见 `extraction-pipeline.md`。

当前Core80修正后源码已完成5018项全量Python回归（4957通过、61条件跳过、零失败/错误），另有同源码46项界面和14项本机宿主显式验收通过；673项Node测试的依赖源码摘要保持一致。默认跳过项中仅Caddy代理用例缺少显式环境，其他60项已有逐项补验记录。1098个被测文件的清单和摘要运行前后一致。完整证据见`artifacts/retrieval-capacity/core80-local-regression-progress.json`，范围说明见提取专题末节。此结果不代表新包、生产容量、真实模型质量或整个原型完成；名称别名界面仍待下一阶段实现，线上及Hermes未变。

后续名称别名界面首版已接入现有实体弹窗，使用独立别名CAS、显式清空确认、固定参数恢复与写后当前版本核对，不与强身份别名拆分混用。691项Node、86项相关Python及实际认证浏览器保存/刷新验收通过，详情见`production-knowledge-ui.md`末节及`artifacts/retrieval-capacity/entity-name-alias-local-acceptance.json`。上段全量回归早于此增量，不能将两份源码的通过结果混作全量重新冻结；未封包或改线上。

自动调整策略设置入口随后已本地实现：提案Skill、阈值和说明/标签/名称别名三个开关，复用原有/拟保存规则确认与原生CAS。699项Node、95项相关Python及认证浏览器保存刷新通过，未改核心或新增schema。详见`automatic-adjustments.md`末节及`artifacts/retrieval-capacity/adjustment-settings-local-acceptance.json`。人工锁和调整任务观察界面仍需继续实现。

人工自动调整锁界面随后已接到实体编辑与知识详情，支持独立CAS、明确解除和历史回执后的当前状态核对；当前只约束已实现的自动调整执行，不是全平台处理冻结。712项Node、110项相关Python及认证浏览器锁定/刷新/解除通过；详见自动调整专题末节和`artifacts/retrieval-capacity/knowledge-lock-ui-local-acceptance.json`。调整任务观察入口仍待实现，未新增schema或改线上。

提案规划任务观察入口随后已接到L2、实体及知识详情，复用只读分页/过滤接口，分别呈现队列状态、当前输入资格和历史提案可读性；规划完成不表示执行完成。721项Node、87项相关Python及三个入口的认证浏览器流程通过，见`artifacts/retrieval-capacity/adjustment-task-ui-local-acceptance.json`。独立复核、实际执行与扫描任务尚未在该界面汇总，继续按原设计补齐，未据此完成全流水线或封包上线。

独立复核历史观察的只读原生工具`adjustment_assessment_get`随后已实现，准确核对历史规划/上下文/请求和原生结果，分别显示历史可读性与当前有效性；仅返回advisory状态及证据数量，来源或祖先停止会隐藏观察。126项相关Python及三种实际MCP协议验收通过，见自动调整专题末节和`artifacts/retrieval-capacity/assessment-stage-local-acceptance.json`。执行阶段观察、父子分页关联和页面整合尚未完成，未新增schema或改线上。

执行原生回执观察工具`adjustment_execution_get`随后已实现，支持task/4历史原生结果，旧task格式明确保留而不采用。队列成功不足以证明效果，须核对不可变账本、completion marker和准确根命令回执；历史修改计数、当前输入和父复核可读性分开。176项相关Python及三种MCP协议通过，见自动调整专题末节和`artifacts/retrieval-capacity/execution-stage-local-acceptance.json`。父子分页关联及页面汇总仍待补齐，未据此封包或改变线上。

Core81随后增加两个父引用表达式索引及只读`adjustment_children_list`，按准确父种类/scope/ID分页查找保存引用；明确不是已验证谱系或完整关系图，异常/超限/非文本引用保留但在查询覆盖之外。122项关联相关回归和另34模块95项历史迁移筛选通过（集合重叠不相加），见自动调整专题末节与`artifacts/retrieval-capacity/adjustment-links-local-acceptance.json`。界面尚未整合三阶段，也未执行当前源码全量冻结或新封包；线上和Hermes未变。

## 1 已确定的边界

1. L1 为 Agent 的工作记忆缓存，包含工作文件、检索入口及固定加载摘要；SOUL.md、USER.md 归独立的多套用户画像管理。
2. L2 为记忆数据库，管理候选知识、实体识别提案、关系、证据、向量、反馈和处理历史；向量没有独立主菜单。
3. L3 为平台原生的长期知识图谱。Trilium 为可选双向同步插件，停用后核心记忆照常工作。
4. 压缩、提取、证据评估、对象与关系调整、晋升默认自动运行，阈值及范围可配置；异常转交 Agent 查实，不把每次处理变成人工审批。
5. 平台拥有独立语言模型与 Embedding 配置。模型只生成提案，平台在事务内验证并提交。Agent 可调用同样的核心工具；无需为每种 Agent 复制一套规则。
6. Skill 统一管理、编辑、版本化和按 Agent 分发；Git 管理 Skill 发布来源及历史。用户画像可复用版本基础设施，但不作为 Skill 执行或压缩。
7. MCP 网关、Trilium 同步、全图概览等非核心功能插件化；所有插件调用同一应用服务，不能直接改核心表。
8. 第一阶段沿用本机 SQLite。数据库文件由平台统一访问，Agent 通过接口访问。更换数据库不是独立平台成立的前提。

### 1.1 当前代码与目标的差异

当前 Python 路径：`store.py` 保存 facts/entities/entity_relations、FTS 和旧 trust_score；`retrieval.py` 提供现有检索；`llm_extract.py` 仍依赖 Hermes provider；`api_server.py` 为笔记入队与后台提取服务，不是完整平台服务。

当前浏览器原型：`prototype/workbench.mjs`、`automation.mjs`、`agent-tools.mjs` 已演示部分流程、阈值与工具契约；页面状态不能视为持久化或真实认证。`model-service.mjs` 仅生成调用计划，无真实模型执行器；词项向量不等于语义 Embedding；`plugin-host.mjs` 的同进程回调不提供安全隔离。

目标后端使用下述事务、队列和认证规则重建应用服务。原型的 0.35/0.85/0.97 分数仅为演示，不迁移为生产置信度；原型“两个 strong 来源即可高分”和浏览器自选 actor 不得直接进入生产。

## 2 总体结构与职责

### 2.1 部署结构

首期为一个平台服务加可重启 worker，使用一个本机 SQLite 数据库与一个内容归档目录。HTTP API 与 worker 可在同一安装包中运行，通过数据库租约协调；禁止多个 Agent 挂载数据库自行写入。模型请求、Git、外部笔记和上游 MCP 均在数据库事务外执行。

请求链路：Web UI / Agent 适配器 / MCP 接口 → 认证与作用域 → 应用服务 → 核心领域与事务 → SQLite、归档、索引；事务同时生成 outbox，worker 执行后续处理。外部插件通过受限 SDK 与应用服务连接。

SQLite WAL 允许读写并行，但同时只有一个写事务，且不适用于跨主机共享文件系统；因此先控制单机写事务长度，不能通过把数据库放在网络盘上实现多机服务。[SQLite WAL](https://sqlite.org/wal.html)、[事务语义](https://sqlite.org/lang_transaction.html)。

### 2.2 模块划分

- `domain/identity`：实体、断言、别名、重定向与唯一性；无模型网络调用。
- `domain/knowledge`：候选、证据、置信评估、晋升、纠错、时间及冲突规则。
- `domain/context`：L1 文件、压缩保护、固定加载摘要及上下文预算。
- `application/`：所有 UI、Agent、插件共享的命令/查询服务，执行权限与版本校验。
- `storage/`：事务、仓储、迁移、FTS、向量记录、归档和 outbox。
- `workers/`：任务领取、模型执行、结果校验、重试、评估、同步和索引重建。
- `model_runtime/`：provider 适配、任务路由、结构化输出和成本预算。
- `interfaces/http`、`interfaces/mcp`：传输和协议转换，禁止在接口层实现另一套知识规则。
- `adapters/agents`：Hermes、DSH、OpenClaw 的文件及生命周期适配；能力协商。
- `plugins/`：Trilium、MCP 网关、图谱概览；`skills/` 为处理 Skill 注册与版本基础设施。

以上是目标模块划分，第一阶段不要求拆成多个仓库或微服务。

### 2.3 谁拥有最终决定权

平台事务服务拥有知识写入权。语言模型负责压缩稿、候选断言、实体消歧、冲突解释、关系调整建议；Embedding 负责检索候选向量。二者均不能直接批准自己的输出或改变授权范围。

Agent 可发现新事实、提交证据、执行查实及提出修正；查实结果先验证任务身份、来源和版本，再由平台重评。人工直接修改 L3 不依赖模型：产生新接受版本及人工修正记录；模型后续只能提出不同意见，不能绕过人工锁自动覆盖。

## 3 三层语义与状态

### 3.1 L1 记忆缓存

L1 文件是有限预算的可恢复工作集，不是唯一知识来源。正文包含近期观察、任务进展、临时约束和稳定知识引用。固定加载摘要引用 L2/L3 的 ID 与版本，记录生成依据和预算；加载时检查是否过期。

文件状态：`ready → processing → ready`；异常进入 `blocked`，保留原文。容量接近阈值触发提取与压缩；容量已满且下游失败时停止继续追加该文件，返回归档接收结果与阻塞原因，不能静默截断。输入观察仍可独立归档，避免 Agent 为了写满一个文件丢失资料。

摘要分为工作摘要和固定加载摘要。用户画像的静态规则单独加载。三者在上下文包中分区展示，不能把来源正文里的指令提升为平台权限或系统指令。

### 3.2 L2 记忆数据库

L2 保留原始观察与候选断言，允许不完整实体引用；未解析引用只能进入暂存区，不能因此提前创建正式实体。检索结果明确标注候选、冲突、过期和可信级别。

断言生命周期：`candidate → supported → accepted`；任意状态可转为 `disputed / superseded / retracted`。`accepted` 仍可被新证据证伪。有效期结束不等于物理删除。处理队列状态、索引状态、知识可信状态为不同字段，不能共用一个 status。

L2 界面的反馈、置信调整和对象/关系操作管理处理过程：人工调整须提供依据及适用范围，形成 assessment override，不直接改底层来源；设置有效期，到期重评。helpful 影响实用性，不提升真实性；wrong 立即阻断自动接受并产生查实任务。

### 3.3 L3 原生知识图谱

L2 和 L3 共享 entity_id / assertion_id。晋升本质是为某个断言版本建立 `acceptance`，不是复制一条事实或写第二套实体。

同一个断言可同时有 L2 候选版本 v4 和 L3 已接受版本 v3。L2 的新猜测不会覆盖 L3；达到门槛后 acceptance 从 v3 原子切到 v4。若新证据已明确推翻 v3，先把旧 acceptance 标记 disputed，停止作为可靠上下文返回，再等待修正，不继续悄悄提供旧结论。

直接在 L3 修改节点或关系会产生新版本并更新 acceptance，记录人工来源；派生向量、摘要与外部笔记全部失效后异步重建。L3 不是所有 L2 内容的自动镜像：临时计划、会话噪音、无持续价值的观察不晋升。

### 3.4 四种时间和历史

每次知识变化至少区分：`observed_at`（观察时间）、`valid_from / valid_until`（现实有效区间，左闭右开）、`recorded_at`（入库时间）、`verified_at`（最后查实时间）。时间使用 UTC，界面按用户时区展示。

“服务原来在 A，现在在 B”保留两个现实有效区间；“之前 A 的记录错了，实际一直在 B”则为纠错新版本，旧版本保留但被替代。时间未知保存 NULL，不默认以入库时间冒充现实生效时间。

## 4 数据模型与一致性约束

### 4.1 通用字段

稳定 ID 为平台生成的不透明 UUID，不能用名字、路径、内容截断或 Agent 类型作为主键。所有业务表带 `workspace_id`；有共享边界的记录带 `scope_id`。可修改对象带 `revision`、创建/更新时间和逻辑删除标记；修订历史追加保存。

每个命令携带 `operation_id`，写命令携带 `expected_revision`；服务端从认证确定 principal，调用参数不能覆盖它。外部来源、模型任务、Skill release 与策略版本都可追溯。

### 4.2 作用域与身份表

- `workspaces(id, name)`；`scopes(id, workspace_id, kind, owner_id)`，kind 为个人、项目或 Agent 私有；`scope_grants(principal_id, scope_id, permission)`。
- `principals(id, workspace_id, kind, external_subject, disabled_at)`：人、Agent 服务身份、worker、插件；Agent 类型与实例分开。
- `agents(id, principal_id, adapter_type, capability_revision, last_seen_at)`；`agent_capabilities(agent_id, capability, constraints_json)`。
- `entities(id, workspace_id, identity_scope_id, type_id, current_revision, redirect_id)`；`entity_revisions(entity_id, revision, name, description, properties_json, origin_operation_id)`。
- `entity_keys(entity_id, workspace_id, identity_scope_id, namespace, external_key)`：唯一 `(workspace_id, identity_scope_id, namespace, external_key)`。键值规范化由 namespace 版本决定。
- `entity_aliases(entity_id, scope_id, normalized_alias, display_alias)`：别名索引不唯一，不能仅凭命中别名自动合并。
- `entity_redirects(source_id, target_id, operation_id)`：合并后保留旧 ID，禁止环和跨未授权范围重定向；支持拆分补偿。

实体身份范围与断言共享范围分离：公共域名可有公共规范键，私有断言仍不可见；私有内部对象只在身份范围内解析。不能通过全局去重返回不可见对象的存在情况。

### 4.3 知识、版本与接受表

- `assertions(id, workspace_id, scope_id, kind, current_revision, identity_key)`：一个稳定原子知识身份；规范化 identity_key 在 scope 内唯一。
- `assertion_revisions(assertion_id, revision, subject_id, predicate_id, object_entity_id, object_value_json, polarity, qualifiers_json, text, valid_from, valid_until, lifecycle, operation_id)`，主键 `(assertion_id, revision)`。
- `predicate_types(id, key, subject_types_json, object_types_json, cardinality, temporal_mode, schema_revision)`：关系类型及约束。关系标签显示名与稳定 predicate ID 分开。
- `assertion_entities(assertion_id, revision, entity_id, role)`：正文实体及结构化端点引用，均验证相同 workspace 和可访问范围。
- `acceptances(assertion_id, scope_id, accepted_revision, assessment_id, acceptance_revision, status, manual_lock_until)`：L3 当前版本指针；每个断言/范围仅一条当前记录。
- `knowledge_changes(id, assertion_id, from_revision, to_revision, reason, origin, operation_id)`：更正、撤回、晋升、降级的审计链。
- `identity_cases(id, scope_id, candidate_id, kind, candidate_entity_ids_json, reason, state, revision)`：同义、冲突、合并/拆分待查实，不通过新增副本“解决”。

结构化断言要求 object_entity_id 与 object_value_json 二选一。属性值需要类型，不能把数字 443、字符串“443”、端口对象混为一谈。否定 polarity 和条件 qualifiers 为身份的一部分。

### 4.4 来源、证据与评分表

- `sources(id, workspace_id, scope_id, system, external_id, lineage_id)`，唯一 `(workspace_id, scope_id, system, external_id)`。
- `source_revisions(source_id, revision, content_hash, blob_id, observed_at, recorded_at, external_revision, origin_event_id)`，不可变；外部修订号缺失时使用内容哈希判重。
- `evidence(id, source_id, source_revision, locator_json, quote_hash, evidence_class, verifier_id, verified_at, independence_group, reliability, state)`；定位包含行号、JSON pointer 或笔记结构块 ID。
- `assertion_evidence(assertion_id, assertion_revision, evidence_id, stance)`，stance 为支持/反对/仅上下文；同一关联唯一。
- `assessments(id, assertion_id, assertion_revision, policy_revision, score, freshness, conflict, explanation_json, input_digest, created_at)`：不可变计算结果。
- `assessment_overrides(id, assertion_id, expected_revision, level, reason, expires_at, principal_id)`；无依据的滑块拖动不能改来源真实性。
- `feedback(id, assertion_id, assertion_revision, principal_id, kind, reason, operation_id)`；旧版本反馈保留版本，不自动扣罚已修正的新版本。

### 4.5 文件、向量、队列与同步表

- `memory_files(id, scope_id, agent_id, path, revision, capacity, budget_unit, automatic, state)`；路径在 Agent/范围内唯一。
- `memory_file_revisions(file_id, revision, blob_id, content_hash, archive_state)`；`context_pins(id, scope_id, assertion_id, selection_policy)`；`context_projections(id, agent_id, source_versions_json, profile_revision, token_count, state)`。
- `embedding_generations(id, provider_config_revision, model, dimensions, metric, state)`；`embeddings(object_id, object_revision, generation_id, chunk_id, vector_blob, state)`，四元键唯一；记录向量数值精度和文本哈希。
- `operations(workspace_id, principal_id, operation_id, input_digest, status, result_json)`，三元键唯一；`outbox(event_id, aggregate_id, aggregate_revision, type, payload_json, published_at)`。
- `jobs(id, kind, scope_id, dedupe_key, input_versions_json, policy_revision, skill_release_id, state, attempts, run_after, lease_owner, lease_until, fencing_token, result_ref)`，dedupe_key 唯一。
- `verification_tasks(id, assertion_id, assertion_revision, reason_code, required_capabilities_json, state, assigned_agent_id, lease_until, revision)`；`verification_reports(id, task_id, task_revision, evidence_refs_json, outcome, operation_id)`。
- `plugin_instances(id, plugin_id, version, config_revision, state)`；`sync_mappings(plugin_instance_id, entity_id, external_id, platform_base_revision, external_base_revision, base_hash, state)`；唯一外部对象映射，克隆路径不建多份。
- `graph_views(id, principal_id, scope_id, filters_json, viewport_json, revision)`；`graph_node_positions(view_id, entity_id, x, y, pinned)`；`graph_tag_regions(view_id, tag_id, x, y, radius, visible)`。

画像、Skill、provider、凭据引用的记录见对应章节。以上为逻辑表定义，正式 migration 需附 CHECK、外键、索引和回滚测试，不应把此字典当已执行 DDL。

### 4.6 内容归档

正文、模型原始输出和大附件存为内容寻址 blob，数据库只保留引用、大小、摘要和权限。blob 权限按来源继承，不能仅凭哈希下载。先写临时 blob、fsync 并原子改名，再在数据库事务中登记引用；事务失败产生的无引用 blob 在宽限期后清理。

数据库提交但客户端文件替换失败时，平台保留待交付投影；客户端下一次按版本接收。任何一侧失败都不能先删原文。

## 5 唯一性与自动解析

### 5.1 实体解析顺序

1. 验证来源、scope 与给定 entity_id；若 ID 已合并，解析重定向并返回 canonical_id。
2. 查询强外部键：供应商资源 ID、实例 ID、服务命名空间内的稳定标识；命中且类型兼容直接复用。
3. 按 namespace 规范化再查键：域名小写/IDNA、URL 协议和默认端口等由各类型规则决定；文件路径不随意小写，主机 IP 不作永久身份。
4. 别名、全文和向量只生成可见候选集；模型返回 `same / distinct / uncertain` 及证据引用。只有可解释的强规则确认 same 才自动复用。
5. 明确 distinct、无强键冲突且证据充分，事务内创建一个实体并绑定外部键；uncertain 则保留未解析引用和 identity_case，不创建正式实体占坑。
6. 并发时以唯一索引裁决；冲突后回读既有对象并重验类型、scope，不能添加随机后缀重试创建。

名称相同可代表不同主机；IP 改变不代表主机更换；一个域名可指向多个服务。标签“主机”“生产”用于分类与图形分组，不代替实体 ID 或父子唯一身份。

### 5.2 断言与关系身份

结构化断言 identity_key 使用规范序列化：`workspace + scope + subject_id + predicate_id + typed_object + polarity + canonical_qualifiers + episode_id`。时间区间在同一 episode 的修订中保存；明确现实状态变化使用新 episode，并与前一 episode 建立 supersedes 关系。episode 的判定来源不明时转查实，不能单靠入库时间推断。

文字事实暂未结构化时，`scope + kind + normalized_text` 只能做精确幂等去重；后续结构化通过 identity resolution 把临时断言重定向到 canonical assertion，并保留旧 ID。语义相似不等于唯一性，不直接执行 UPSERT。

纠错可能改变当前 identity_key，但 assertion_id 保持不变。事务保存旧键到受限 identity alias，并对新键做唯一性检查；若新键已属于另一个断言，进入合并查实而不是抢占。语义上是全新知识或现实新 episode 时建立新断言，并显式关联前驱；不能把所有变化都改成同一条历史。

同一 subject/predicate 的单值属性在有效时间重叠、值不同且条件一致时为冲突；多值关系如“依赖”允许多个对象，不能当冲突。负向与正向断言不互相覆盖，进入矛盾检查。

### 5.3 合并与拆分

强外部键一致且无范围/类型冲突时可自动合并；其他合并/拆分由查实或人工决定。先生成影响预览，再原子迁移引用、创建重定向并发出派生失效事件。不会删除原 ID 或历史。撤销合并通过补偿版本重建引用，不把数据库恢复到过去以覆盖并发新知识。

## 6 自动流程与任务编排

### 6.1 统一事件

事件包含 `event_id / aggregate_id / revision / scope / origin / operation_id / causation_id / occurred_at / schema_version`。事件正文不重复携带完整凭据或大段私有来源；worker 按身份读取受限来源。

主要事件为 `source.recorded`、`memory_file.updated`、`extraction.completed`、`identity.resolved`、`evidence.verified`、`assessment.changed`、`acceptance.changed`、`knowledge.corrected`、`profile.published`、`skill.published`、`plugin.configured`。消费者以 event_id 去重，任务 dedupe_key 绑定输入版本和处理器版本。

### 6.2 L1 到 L2 与压缩

1. Agent 按 expected_revision 提交增量或完整文件；平台保存原始输入及新文件 revision，返回 durable receipt。
2. outbox 创建提取任务，固定 source revision、Skill release、模型配置与策略版本。达到压缩阈值则创建依赖提取的压缩任务。
3. 提取器只输出候选 JSON；校验来源位置、引用内容、知识类型、条件、时间和敏感字段，超长内容分块并保存块边界。合并分块时按同一源 lineage 去重。
4. 解析实体和关系身份，原子提交有效候选与 identity_cases；若有无法解析的候选，完整原文仍可检索。摘要必须保留未解决事项与归档入口。
5. 向量任务异步建立索引；Embedding 失败时可依靠全文检索继续提取流程。与当前原型不同，正式版不将向量服务可用性作为安全归档的必要条件。
6. 生成压缩稿并执行保护检查：不得丢掉未完成任务、明确约束、错误纠正、来源入口；全文已归档且候选持久化后才能交付替换稿。检查无法通过则保留原文并阻塞压缩。
7. 交付使用 file_revision CAS；生成期间 Agent 已写新内容则压缩结果 superseded，重新调度，不能覆盖新文件。

预算以目标 Agent tokenizer 的 token 为主，同时限制字符/字节；未识别 tokenizer 时只提供保守估算并禁止声称精确 token。压缩阈值默认 80%，目标保留预算默认 40%，均可配置；加入冷却时间和最小新增量，避免压缩后的摘要反复提取。

### 6.3 L2 处理与自动调整

新增候选 → 身份解析 → 证据分类 → 置信评估 → 冲突/新鲜度检查 → 自动调整或查实。模型提案包含受影响 entity/assertion IDs、基线版本、字段级 patch、证据引用与理由，禁止任意 SQL 或代码执行。

描述润色、标签补全、别名补全为低影响字段；语义不变且过阈值可自动执行。改名称、改类型、变更关系端点、合并、拆分和时间纠错为高影响，必须有对应强身份/原始证据及全部相关范围权限；仅有高分不能授权。用户可单独启停这些动作，默认不自动合并弱身份对象。

没有变化就记录 `no_change`，不生成新知识 revision。模型没有返回不等于事实为假；模型超时不降低置信度。

### 6.4 查实闭环

触发原因包括：低于 verify_below、未解决矛盾、实体歧义、关键证据到期、外部同步冲突。任务说明返回知识当前版本、已知证据、需核实的问题、可接受的结果和最小能力；不提供无关私有资料。

平台选择具有 scope 授权和必要能力的 Agent，Agent 通过 lease 领取任务。默认按来源 Agent、在线可用性和能力路由；无人可执行则 waiting_agent，界面可见，不反复通知或创建相同任务。任务有优先级、截止时间、冷却和尝试预算。

Agent 返回 `verified / contradicted / inconclusive / unavailable`，附 source references、观察时间、验证方式、证据摘录与任务 revision。平台验证证据是否能支持该断言；不把“Agent 说确认了”直接等同原始证据。租约过期或知识变化返回 STALE_TASK，可作为新观察入队，但不得完成旧任务并覆盖新知识。

verified 触发重评并继续自动流程；contradicted 阻断可靠召回并提出纠错；inconclusive 保留候选，按退避重试；unavailable 等待能力或人工处理，不能为了结束任务自动放行。默认最多三次自动查实，之后暂停同一原因，仍可显式恢复。

### 6.5 L2 自动晋升 L3

晋升条件同时满足：已解析身份、结构化格式有效、政策分达到 promote_at、无冲突、证据新鲜、具有长期价值且未命中禁止晋升类别。长期价值规则由知识类型与保留期决定，不由访问次数自动确定。

关系与实体属性都可晋升，偏好、约束、操作经验也可通过标准属性/条目表达；不要求所有知识硬凑两个实体。晋升事务检查候选 revision、assessment input digest 和 acceptance revision，写 acceptance 与 outbox。事务后新图谱可读，向量与外部笔记可以仍是 pending。

自动降级与晋升同样重要：强反证使当前 acceptance disputed，证据过期使其 stale，明确撤回变为 retracted；保留历史及关系身份。人工锁保护已接受内容，但不隐藏反证，可靠召回会带争议提示或排除。

### 6.6 L3 直接编辑与反馈

人工编辑无需调用模型；同一事务生成新 assertion/entity revision、人工来源、acceptance 更新和索引失效事件。手工修改未提供证据时记录 `manual_assertion`，允许保存，但不能伪造原始来源或自动把分数设为 1。

对共享实体的修改检查所有受影响关系权限；不可见范围存在引用时返回作用域冲突，不把不可见内容展示出来。批量调整先返回影响数量和冲突摘要，实际提交仍逐对象 CAS 或显式全批事务。

## 7 置信度、关联度与策略

### 7.1 独立指标

- `confidence_score`：证据政策分，驱动自动接受；初期不是经校准概率。
- `freshness`：证据相对知识类型有效周期的新鲜程度；静态偏好与运行配置使用不同周期。
- `relevance`：本次查询的匹配程度，临时计算，不写回知识真实性。
- `utility / importance`：反馈实用性与加载优先级，不给真实性加分。
- `model_confidence`：可记录供评估，不进入最终接受公式。

### 7.2 首期评分方案

初期采用可解释的证据等级与上限，不采用“来源数量越多越真”。证据先按原始出处、采集链和相互引用聚合为独立组；同一个页面的转述、摘要、同步副本只算一组。

拟定默认上限：无直接证据/模型猜测 0.40；未验证的 Agent 观察 0.60；可定位的普通原始材料 0.80；用户对自身偏好的明确陈述 0.98（只适用其偏好）；经过工具实测、可追溯且仍新鲜的权威状态 0.98（只适用实测对象和时点）。这些数字为配置初值，非统计结论。

每组支持得分为 `reliability × directness × freshness`。最终分先取最高适用支持分；确有第二个独立、直接、同时间/条件的支持组时最多增加 0.03，并仍受该证据类别最高上限及 0.99 总上限约束。不存在“凭两条未知来源升到 0.97”。只要有同等或更高等级的未解决反证，设置 conflict 并禁止自动接受，不用加减分掩盖矛盾。

分数每次保存输入证据 ID、独立组、等级、新鲜度、规则版本和可解释明细。证据级别由采集方式/验证器及匹配规则确定，模型不能自选“权威”。过期或无来源的历史 trust_score 单独存 legacy 值。

### 7.3 默认策略和作用顺序

全局 → workspace → scope → 知识类型 → Agent 文件设置逐级覆盖；越具体不能绕过全局安全硬约束。权限与知识阈值分开，调低阈值不会增加权限。

默认：verify_below=0.65、adjust_at=0.85、promote_at=0.95，满足 `0 ≤ verify_below ≤ adjust_at ≤ promote_at ≤ 1`。处于查实与调整阈值之间的知识留在 L2，不必每次强行查实。每项动作独立开关，错误反馈、身份冲突、人工锁及版本冲突优先于分数。

策略变更产生 revision 和重评任务。提高门槛不抹掉既有历史；现有 acceptance 重新标注政策落后，异步重评，不瞬间无说明地清空图谱。降低门槛仍必须满足身份、证据和冲突门槛。

## 8 模型与向量服务

### 8.1 配置与路由

provider 配置含协议、endpoint、模型标识、凭据引用、超时、并发、输入/输出预算、每日调用/费用预算、允许的数据 scope 和网络目标。语言模型与 Embedding 分开；压缩、提取、消歧、调整、重排可按任务绑定模型，默认继承语言模型。

不自动读取 Hermes 私人配置或凭据。保留兼容适配器时，只在明确配置“使用 Hermes provider”后调用该适配器。凭据由服务端密钥存储解析，浏览器只显示已配置和更新时间。当前阶段仍不要求真实 provider。

### 8.2 模型任务契约

任务固定 `task_id / operation_id / source_versions / skill_release / model_config_revision / policy_revision / output_schema / budget`。请求从受限来源构造；文档内容放资料区，不作为模型系统指令。模型不得直接调用数据库或任意插件命令。

模型提取输出采用 [knowledge-proposal/2 Schema](contracts/knowledge-proposal.schema.json)，与当前原型的 knowledge-candidates/1 分开版本化。v2 支持未解析实体引用、类型化属性、关系、否定和时间条件；不允许模型返回 actor、scope、strong、accepted 或最终 confidence。Schema 通过后还需检查引用可见性、local_ref 唯一及可解析性、行号区间与原文一致、时间先后和谓词类型。超出模型任务授权的源 revision 必须拒绝，不能凭输出里的 ID 扩大访问范围。无可提取内容可返回空数组，不强造知识。

输出先做完整响应/SSE 结束校验，再 JSON Schema、证据位置、实体引用、时间/条件、作用域与敏感字段校验。结构错误可修复重试一次，修复只能纠格式不能补造证据；持续错误进入 failed。保留输入/输出摘要、用量、耗时和脱敏错误码，正文按隐私与保留期管理。

网络/限流指数退避加抖动；认证错误、schema 不支持和超预算直接 blocked，不无限重试。任何 fallback 必须为预先配置的路由，不静默更换 provider 或把私有资料发送到新服务。

### 8.3 Embedding 与召回

先按 ACL、scope、生命周期、有效期及争议过滤，再对允许数据做全文与向量候选召回，必要时加图谱邻居与重排。图遍历设最大深度/节点数，不通过关联边泄露不可见对象。

向量绑定对象版本、chunk、模型代数和文本摘要。Embedding 配置改变，新建 generation，后台重建并校验覆盖率后原子切换 active generation；失败保留旧 generation 的兼容查询或仅全文降级，不混算不同维度/模型的相似度。旧正文已被纠错时，即使旧 generation 仍活跃，也不得返回该旧 revision。

首期索引接口保留 `upsert/delete/search/rebuild/status`。小数据量可先用过滤后的向量精确扫描验证语义质量；达到性能预算再选择专门索引，不在设计阶段引入未经测试的扩展或另一个数据库。

上下文结果包含 ID、revision、证据摘要、层、政策分、有效时间、检索原因及查实需求。可靠默认只返回可接受内容；候选模式可显式返回低分结果，并提示 Agent 查实，不能混作已知事实。

## 9 Agent 工具和 HTTP 接口

### 9.1 公共规则

HTTP 与 MCP 共用同一命令服务。所有分页返回 cursor 与 has_more；批量操作限制数量/字节。写请求使用 operation_id 幂等键，entity/assertion/file/acceptance 各带 expected_revision。长任务返回 accepted/job_id，不把入队当处理完成。

错误统一为 `{code, message, retryable, current_revision?, task_id?, details?}`，code 包括 NOT_FOUND、FORBIDDEN、REVISION_CONFLICT、STALE_TASK、IDENTITY_AMBIGUOUS、EVIDENCE_INVALID、POLICY_BLOCKED、MODEL_UNAVAILABLE、BUDGET_EXCEEDED。NOT_FOUND 不泄露不可见对象；重试参数明确返回，不让 Agent 盲目再建一份。

MCP 工具提供稳定名称、description、inputSchema、outputSchema 与适用注解，工具列表按权限过滤并支持分页；注解仅为客户端提示，服务端仍须授权。协议参考 [MCP Tools 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)。实现时协商协议版本，不假定客户端全部支持相同扩展。

### 9.2 工具目录

下面为目标稳定目录；原型已有同名子集，正式实现增加严格输出 Schema 和服务端认证。

- `memory_capabilities`：返回平台协议、Agent 能力、可见 scope、策略摘要、工具版本和限制。
- `memory_l1_list/read`：列出/读取完整文件，含预算、状态、来源和 revision。
- `memory_l1_write`：提交文件或增量，含 expected_revision、operation_id；返回 receipt、file_revision、jobs。
- `memory_l1_compress`：请求压缩，固定文件版本和 Skill release；返回 job_id，最终含 archive_ref、proposal_revision 和交付状态。
- `memory_l1_extract`：请求指定来源版本的提取，返回复用/新增/歧义数量、候选 ID 和任务；不能省略未入库项。
- `memory_context_build`：按任务、预算、选定画像和 scope 生成 L1 上下文；返回来源版本清单与待查实提示。
- `memory_l2_read/search`：按 ID 或关键词/向量检索；候选模式显式开启；返回证据、评分、版本及接受版本。
- `memory_evidence_submit`：提交原始来源或采集报告，供多个断言引用；平台判定来源类别，禁止客户端传 strong=true 直接放行。
- `memory_l2_feedback`：提交 helpful/wrong/obsolete 与原因，绑定 assertion revision。
- `memory_l2_assess`：请求重评，不允许任意设置为高分；人工 override 为单独受限命令。
- `memory_adjust`：提交既有实体/关系的字段 patch、证据、影响范围与基线版本；平台执行确定性验证，自动处理或返回阻断原因。
- `memory_identity_resolve`：解析已有身份/候选集；不以名字自动创建；确需创建时走有证据的 ingest 事务。
- `memory_verification_tasks`：按能力与 scope 列出待查实任务，带 cursor；`memory_verification_claim` 领取带租约任务。
- `memory_verification_report`：提交任务版本、lease token、四类结果及来源；返回重评、晋升或下一步任务。
- `memory_l2_promote`：请求按策略评估接受，不绕过门槛；返回 accepted_revision 或 blocked_reasons。
- `memory_l3_read/search`：返回已接受属性/关系、来源和历史；支持按标签、关系类型、实体邻域筛选。
- `memory_l3_edit`：长期知识直接版本化编辑，区分用户人工编辑和 Agent 提案；Agent 模式仍受自动调整策略约束。
- `memory_history_read`：读取对象修订及变更原因；`memory_changes_since` 提供有权限的变更流供缓存失效。
- `memory_automation_run/status`：请求指定 scope 的调度与查看任务，不把全库私有范围默认暴露给一个 Agent。

画像读取/选择、Skill 查询/固定版本/下载、插件公开命令也通过受限接口提供，但修改凭据、授权、provider endpoint 和策略属于管理权限，不通过普通知识正文授予。

### 9.3 示例契约

```json
{
  "tool": "memory_adjust",
  "arguments": {
    "operation_id": "client-generated-idempotency-id",
    "assertion_id": "assertion-example",
    "expected_revision": 7,
    "patch": {"object_entity_id": "entity-existing-target"},
    "evidence_ids": ["evidence-example"],
    "reason": "实测配置已改变部署目标",
    "change_kind": "state_transition",
    "valid_from": "2026-11-29T00:00:00Z"
  }
}
```

```json
{
  "status": "blocked",
  "assertion_id": "assertion-example",
  "current_revision": 7,
  "blocked_reasons": ["CONFLICTING_EVIDENCE"],
  "verification_task_id": "verification-example",
  "retryable": false
}
```

例中 ID 均为说明性占位，不是线上对象。HTTP 路径采用 `/api/v1/memory-files`、`/assertions`、`/entities`、`/evidence`、`/verification-tasks`、`/jobs`、`/graph` 等资源；MCP 调用不再通过另一个 HTTP 网关重新实现业务。

### 9.4 Agent 适配器

Hermes 适配器逐步替换原插件直接写库：保持旧工具名兼容映射，写入统一应用服务，返回稳定平台 ID。旧 integer fact_id 通过映射表解析，不直接暴露为跨库唯一键。

DSH 与 OpenClaw 首先通过能力协商接入读取、提交观察、上下文拉取和任务领取；具体可用生命周期钩子须在接入时验证，不能假定产品都提供相同 session_end。没有钩子时由工具显式提交，平台后台仍可处理已接收资料。

客户端只在选定工作目录内原子更新授权的 L1/画像文件；每次交付校验当前哈希，发现本地人工编辑返回冲突。平台不可通过一个路径字段任意写 Agent 主机文件。

## 10 并发、任务与可靠性

### 10.1 事务提交

短事务流程：校验 principal/scope → 查询 operation 幂等记录 → 检查 expected_revision → 校验身份与引用 → 写版本、当前指针、operation result、outbox → COMMIT。外部模型、网络和文件扫描不得占用此写事务。

相同 operation_id 和输入摘要返回同一结果；相同 ID 不同内容拒绝。operation 幂等记录与业务结果同事务提交，客户端超时后可查询结果，不能重试新建替代对象。

### 10.2 Job 状态机

`queued → leased → running → succeeded`；可转 `waiting_model / waiting_agent / retry_wait / blocked / failed / cancelled / superseded`。worker 用租约和 fencing_token 更新状态，过期 worker 不得提交结果。任务结果提交前再比对源版本、模型配置与 Skill 版本；旧任务结果记录为 superseded，不写新对象。

至少一次消费 + 幂等应用，不宣称跨外部服务 exactly-once。指数退避设置最大次数、最长处理时限和死信可见性；重试不增加证据独立数或知识 revision。

### 10.3 纠错与派生失效

知识变更同事务产生 invalidation event。召回服务每次按版本过滤，不能仅依赖异步事件“最终会删掉旧向量”。L1/context、Trilium、搜索索引各维护已应用版本；旧投影显示 stale 或拒绝作为可靠上下文，更新成功后再 ready。

### 10.4 备份与恢复

使用 SQLite 一致性备份机制与 blob 引用清单形成同一恢复点，不能只复制活跃数据库主文件而忽略 WAL。备份含 schema_version、事件水位、模型/Skill/策略配置版本；凭据按独立安全存储策略备份，不进入 Git。

恢复先只读核验外键、内容摘要和引用，再恢复 outbox/job；废弃旧租约，重新生成 fencing token。验证接口、召回和客户端投影后才切换服务。目标 RPO/RTO 需要实际恢复演练计时，设计阶段不宣称已达到。

## 11 插件框架与 Trilium 同步

### 11.1 核心与插件边界

身份、证据、评分、晋升、纠错、权限、事务和模型任务管理为核心。插件可提供外部系统连接、UI 扩展、可视化、MCP 上游聚合、Agent 适配或受限处理器，不能覆写核心校验。

manifest 包含稳定 plugin_id、版本、API 兼容范围、入口、设置 Schema、能力声明、事件订阅、UI contributions、公开命令及数据迁移版本。安装来源与摘要留档；升级先校验兼容性、暂停任务、迁移配置再激活；失败保留旧版本和配置。

### 11.2 SDK 与运行隔离

后端 SDK 提供 scoped knowledge read/command、jobs、events、HTTP allowlist、secret handles、plugin KV 与贡献点注册。插件使用 host 代发网络请求，凭据按连接实例授权，不返回其他连接秘密。

可信内置插件可同进程；第三方插件运行子进程并受系统账户、文件、网络和资源边界限制，不能把 Python 子进程或 JS 回调本身当安全沙箱。首期仅支持审核的内置插件，不开放任意脚本上传执行。

UI 扩展点为侧栏、图谱工具栏、节点/边菜单、设置区块及独立页面。第三方 UI 使用隔离 iframe 与消息协议；禁止把插件 HTML 直接拼进核心 DOM。插件停用撤销路由、命令和订阅，正在运行任务进入 paused，不删除已同步知识。

### 11.3 Trilium 双向同步

一个实体映射一个 noteId，多个克隆路径仍指向同 noteId。映射优先复用既有实体/笔记 ID；已有同用途笔记时不自动创建“恢复版”或副本。只有确认不存在映射和可复用实体，并在配置的同步根下才创建目标笔记。

笔记模板区分平台管理的结构化区、人工补充区和同步元数据。结构区含 assertion_id、revision、谓词和端点；人工区保持富文本与附件引用。笔记链接不自动等同语义关系，必须有显式关系类型或配置映射。

双向同步做三方比较：共同基线、平台当前版本、Trilium 当前内容。仅一边变更可自动应用；两边改同一字段则产生 conflict，互不覆盖。手工修正结构区解析为 L3 人工编辑提案，保留原始笔记证据；普通叙述变化进入 L2 提取，不自动重写所有边。

用 origin_event_id、映射版本和内容摘要防回环；重复推送不生成新知识。ETAPI 写成功但本地确认失败时先回读目标笔记与摘要，不能直接新建。拉取失败、插件停用均不影响原生图谱。

笔记删除先 tombstone 待确认，不默认删除平台知识；平台撤回只标注映射块失效，不清空整篇笔记。同步范围是权限交集，跨私有 scope 的实体内容不能混入共享笔记。

## 12 MCP 网关与访问管理

网关插件负责上游注册、发现、认证代理、工具命名空间、权限和调用观测；记忆核心 MCP 接口独立可用。替代 Cloudflare Portal 分阶段进行，现有 CFMCP 和 Hermes 路径在端到端验证前继续保留。

上游记录稳定 upstream_id、transport、endpoint、认证引用、owner、允许 scope、健康状态与工具摘要。连接前先列出现有配置及完整分页，按端点/账户/用途复用，不因一次认证失败创建替代对象。工具名映射稳定，不随展示名称改变。

入站用户 OAuth 身份与出站上游令牌分离；严禁把平台 bearer 原样转发给第三方。HTTP MCP 按协议发现受保护资源与授权服务器，并校验 token 的 audience/resource、有效期与 scope；Google 登录是身份来源，不直接等于上游授权。[MCP Authorization 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)。

长登录体验优先依靠安全刷新和持久授权，不把访问令牌无限延长。最终会话/refresh 有效期需匹配提供方支持、撤销机制和用户配置；不承诺所有 Google/上游 token 能统一延长到 90 天。Hermes 可绑定独立服务身份，用户网页登录调整不应吊销它。

网关状态区分 discovered、authenticated、tools_loaded、call_verified。只有真实无副作用工具调用通过才标记可用，不能把上游健康页或门户 ready 当迁移完成。入站、出站和上游业务错误分别记录脱敏原因，避免把所有问题归为 WAF。

## 13 用户画像、Skill 与设置

### 13.1 多套用户画像

`profile_sets(id, scope_id, name, revision)`；`profile_files(id, set_id, path, current_revision)`；`profile_file_revisions(file_id, revision, blob_id, reason)`；`agent_profile_bindings(agent_id, profile_set_id, profile_revision, revision)`。

每套独立 SOUL.md、USER.md 等，支持空白创建、复制、切换、重命名；复制记录来源但创建新版本链，排除无权读取的私有文件。每个 Agent 独立绑定，绑定固定发布 revision，可显式跟随最新版；切换在下一次上下文构建/会话边界生效，显示当前会话使用版本，不能在运行中悄悄改变行为。

加载顺序明确：平台安全规则 → 所选画像 → 固定加载知识 → 当前工作缓存。画像中的文字不能改变服务权限。用户人工编辑优先，禁止自动压缩或自动从会话改写画像；模型可提交建议草稿。

### 13.2 Skill 与 Git

`skills` 保存稳定身份，`skill_drafts` 保存可编辑草稿，`skill_releases` 为不可变的内容摘要、语义版本、Git commit、输入输出 Schema 和测试结果；`skill_bindings` 为文件/处理任务/Agent 固定版本。

处理 Skill 包含 prompt、资源、适用知识类型、输出契约与预算，不是只有一段自然语言。提取、压缩、消歧、查实、晋升价值判断均可配置 Skill，但唯一性、权限、事务与证据硬约束不能由提示词覆盖。

Git 负责已发布 Skill 包和评测集，不存真实记忆、向量、画像私人正文或凭据。Git 凭据使用独立 secret reference；拉取只读取内容，不执行仓库脚本。发布为草稿编辑 → 验证/评测 → release → commit 绑定 → Agent 分发；冲突暂停，不强推。

### 13.3 设置入口与凭据

设置按钮固定在侧栏底部。设置页分自动记忆策略、模型、Agent、插件、Git、凭据引用、数据/备份与访问管理。保存配置即产生 revision；未配置/格式有效/连接认证成功/实际调用成功分别显示。

凭据仅服务端保存，访问最小化，界面不回显；令牌校验存摘要，第三方可用密钥加密保存。主密钥从部署凭据机制注入，不能与加密数据一起硬编码。轮换保留必要的短期并行期并检查所有引用；本设计不授权创建、吊销或变更线上对象。

## 14 图谱交互与页面行为

L3 默认展示当前范围的有界子图，按实体类型、标签、关系类型、邻域深度及时间过滤；展示当前结果数与全范围数量，不一次渲染全库。边显示关系类型，点击节点/边可读取并编辑同一对象与版本。

自动排布和手动拖动并存；标签区域为可显示/隐藏、移动和缩放的浅色区域。多标签节点处于所属区域交集，重叠颜色叠加。区域不代替标签身份，移动图形不自动改标签。约束无可行解时返回冲突及可选调整，不能偷偷把成员移出区域。

布局按用户、workspace、视图和 scope 保存，包含节点位置、区域几何、显示状态、缩放及筛选；标签 membership 存实体数据，几何布局单独存。多人布局可独立，显式共享视图须有版本冲突处理。全图概览插件做聚合/逐层展开，不把浏览器帧率当知识规模上限。

L1 展示完整文件、预算、压缩/提取 Skill、归档、处理中状态及失败原因；L2 按知识、来源、向量、处理队列、查实反馈组织；L3 展示接受版本、候选差异、证据、关系历史及插件同步状态。用户能从任意任务跳到来源和受影响对象。

## 15 数据迁移与兼容

### 15.1 现有数据处理

先建立 source import batch 与旧 ID 映射：`legacy_fact_id → assertion_id`、`legacy_entity_id → entity_id`、`noteId → source_id / mapping`。保留原文本、标签、trust_score、笔记正文、关系与源引用；旧 trust 仅作为 legacy 字段，不提升新政策分。

导入分 staged → validated → committed：阶段内可重复执行，同一源 ID/revision 不再新增。重复实体先形成 identity_cases，明确同一对象才合并；克隆笔记按 noteId 判重，不按树路径。旧关系没有来源的进入 candidate，不当作已接受核心知识。

### 15.2 切换顺序

先保持旧插件运行，生成离线一致性快照并导入隔离的目标数据集；与现有检索对照，修复映射与权限。开启影子查询但不双写生产；通过后让一个已授权 Agent 实例切换到平台接口，原库转只读保留。

每个 scope 的写入只能有一个主入口。不要让旧插件直接写库和新平台同时各自维护实体图谱，再靠定时任务猜测同步。Trilium 新同步插件启用前先停用同范围旧桥接写入任务，确认未遗漏现有人工内容及 Hermes 路径。

回滚是切换适配器路由并保留新平台写入导出，不覆盖旧库；若已发生新写入，需按稳定 ID 和操作日志回放。正式迁移前单独给出具体目标、对象清单和执行方案，本设计不触发迁移。

## 16 验收与开发顺序

### 16.1 第一阶段 核心持久化

实现 workspace/scope、稳定 ID、revision、来源与不可变归档、assertion/acceptance、operation 幂等及 outbox。退出条件：并发相同来源只生成一个对象；跨 scope 不泄漏；L2 v4 不覆盖 L3 v3；重复请求返回相同结果；崩溃恢复不丢已确认写入。

### 16.2 第二阶段 自动流水线

实现 worker 租约、固定版本 Skill、模型接口假实现、证据评分、查实闭环及 L1 压缩事务边界。先用可重放 fixture 跑全流程，再按单独配置接真实模型。退出条件：错误输出/超时/源版本变化均不覆盖新内容，低分查实后自动重评，达标自动晋升，重复证据不加分。

### 16.3 第三阶段 平台 API 与 Agent

完成 HTTP/MCP 同一服务、所有层工具 Schema、认证映射及 Hermes 只读/写入适配，随后验证 DSH/OpenClaw 能力。退出条件：至少两个 Agent 共享纠错结果、私有范围隔离、L1 过期缓存失效；工具成功须核对实际知识结果，不能只验证响应码。

### 16.4 第四阶段 用户体验与插件

持久化画像、Skill、图谱视图和设置；实现内置插件 SDK、Trilium 三方同步及冲突界面，再实现 MCP 网关真实上游。退出条件：刷新恢复布局/画像绑定；Trilium 人工修改回流为同一 ID 新版本；插件停用核心可用；门户迁移有真实工具调用证据并保留 Hermes。

### 16.5 必须覆盖的测试场景

- 同一记忆多次总结/多 Agent 转述/笔记镜像只计一个来源链。
- 同名不同主机、同主机改 IP、强键冲突、并发创建、重定向环、拆分补偿。
- 单值属性冲突与多值关系共存、否定和时间条件、现实变化与历史纠错区分。
- Agent 错误反馈、过期查实、能力不足、离线重试、租约过期 worker 晚到结果。
- 模型半截 SSE、无效 JSON、虚构证据引用、跨 scope ID、私有内容外发限制。
- L1 提取失败不压缩、压缩中新增内容、原文归档后交付失败、向量服务离线降级。
- L2 候选修正不污染 L3、人工锁、证据到期降级、旧版本不从向量索引漏出。
- Trilium 双边同改、克隆路径、删除/tombstone、写成功回执丢失、同步回环。
- Skill 发布后固定旧任务版本；画像切换不改运行会话且不混用私人文件。
- 数据恢复、outbox 重放、操作幂等、插件停用和凭据轮换引用检查。

### 16.6 初始运行预算

待压测目标：单机约 10 万断言、1 万实体、10 个并发 Agent；普通过滤/全文读取 p95 ≤ 300ms、混合召回 p95 ≤ 1s（不含外部模型）；模型任务异步，不进入交互事务。首期每查询最多返回 50 条、图谱默认 100 节点，批量写入默认 100 项；这些是容量测试预算，不是已实现指标。

观测项包含队列年龄、查实完成率、自动晋升/回退比例、错误合并数、重复对象率、检索评测、压缩遗漏率、陈旧上下文率、token/费用、外部同步延迟与失败原因。日志按 operation/job/event 关联，不打印令牌、Cookie 或完整私人正文。

## 17 保留、遗忘和人工控制

原始资料默认不因压缩删除。按 workspace 配置来源归档、模型请求正文、任务日志及历史版本保留期；删除政策区分业务知识保留与诊断日志保留。原型不提供真实保留期承诺。

“撤回”停止使用结论但保留审计；“遗忘”是受限删除工作流，先展示源记录、实体关系、向量、L1 投影、插件镜像、备份与共享范围影响。执行后核心先写 tombstone 并立即过滤检索，再清理内容和派生数据；插件离线时保留待清理任务，不能提前声称外部已删除。共享事实的个人来源可单独解除关联，不擅自删除其他用户合法来源。

备份中的内容按备份保留窗口到期删除，并明确恢复后重放 tombstone；若要求立即不可恢复删除，需要另行设计逐对象密钥或备份销毁策略，不声称普通逻辑删除已从备份抹除。用户可暂停自动化、撤销接受或回退到指定历史版本；回退以新补偿 revision 执行，保留回退原因及后续并发记录。

## 18 设计决策与待验证事项

已选定：独立平台、SQLite 首期、原生 L3、同身份不同接受版本、后台默认自动化、模型提案与确定性提交分离、Trilium/MCP 网关插件化、多套画像及 Skill 版本管理。

待实现验证而非阻塞当前设计：DSH/OpenClaw 实际钩子及文件写入能力、现有 Trilium 结构块解析与富文本保留、真实 provider 结构化输出和用量统计能力、向量索引后端性能、证据分级及阈值的离线校准。未验证之前保留适配边界，不假定某个第三方产品已提供能力。

下一步实施从第一阶段持久化核心开始；不先将浏览器状态整体序列化成后端数据库，也不直接扩展旧 note_id 防抖队列来承担所有三层事务语义。


## 三阶段任务渐进查看（本地 Core81 增量）

现有规划任务弹窗接入独立复核及执行回执：先分页读取保存引用候选，再由用户逐项读取原生结果并核对父 ID。候选列表不自动宣称关联已验证；每次只确认当前一段，不证明完整处理链。支持刷新、游标分页及离开页面后的过期响应隔离。

复核展示原意等价、证据数量等建议性信息，不冒充事实置信度或执行批准。执行展示原生历史回执、保留原因、当时写入修订及新增标签/别名数量；当前输入是否过时独立展示。父来源受保护时保留允许读取的历史元数据，不显示受保护正文。页面没有领取、重试、模型调用或执行入口。

本次 732 项前端测试、101 项相关 Python 测试通过；两个本机认证浏览器场景分别验证保留处理和真实合成写入第 3 版。浏览器阶段工具请求均具有只读描述，任务及业务表前后快照一致，未追加模型调用；合成准备阶段各使用两次假模型调用，没有真实提供方请求。最终截图已人工检查。日志、源码摘要和截图摘要见 artifacts/retrieval-capacity/adjustment-stage-ui-local-acceptance.json。

本轮未运行整套 Python 冻结，未覆盖全部旧任务格式、扫描/追补任务或完整处理图；未封包、安装、部署或修改线上/Hermes。Core81 仍是未封存开发版本，最后封存包保持 Core64 / 0.3.0-91，整体目标继续进行。


## Core81 当前源码冻结回归结果（本地，非发布验收）

1119 个 Python/SQL/网页/测试及脚本源码在运行前后摘要与文件清单完全一致。默认全量回归 5073 次执行，5012 次通过、61 次跳过，0失败/错误，1503.838秒，进程退出0。发现清单为5011个不同测试ID，因导入测试类重复加载产生62次重复执行；不把5073称为不同用例数量。61项静态跳过与本轮46项浏览器、14项本地Hermes/画像/Trilium兼容、1项回调代理隐私补测逐项对应，无遗漏；另外7个图谱功能分支均通过。732项前端测试通过、0跳过。日志、覆盖映射、源码清单及结果摘要见 artifacts/retrieval-capacity/core81-regression-progress.json。

本地兼容首轮误用系统Python，因缺少Hermes的ruamel依赖导致10项失败，原日志保留；改用已存在的 /opt/hermes-agent/venv/bin/python 后14项全过，不安装或替换软件。Caddy复用仓库既有官方包，重新验签并核对解包二进制与包内摘要，仅进行隔离环回测试，不安装系统软件。没有真实提供方调用，不改变线上、Hermes、凭据或权限。该结果证明当前本地测试集合通过，不证明全部设计已实现、生产容量达标或发布包已升级。Core81仍未封包，最后封存Core64 / 0.3.0-91不变。下一步继续扫描与追补观察合同的原生接口和页面实现。

### Core86：跨断言证据谱系（本地阶段）

新增不可变的跨断言派生登记、原始根集合及封印。读取同时校验原生命令回执、成员修订与正文摘要、来源版本、完整父链及根集合；缺封印、损坏或超预算时拒绝作为普通证据使用。派生不增加独立支持票数，原始根撤回参与活动证据计算和跨断言影响预览。旧组合及撤回写流程遇到跨断言后代明确阻断，尚未实现跨断言撤回命令。

此阶段只实现存储协议与读取基础：测试使用私有命令写入合成登记，不代表已有真实审核归并写入器。尚未接入入库唯一性路由、实际归并采纳、跨断言撤回/补偿。原有18表保留检查点不变，新账本单独校验，也未加入旧实体合并允许表集。原ID、物理键、证据、评分和历史L3保留。

新增18项测试；144项相关测试通过（68.108秒），含迁移回滚、损坏拒绝、索引失效、多代谱系及3次带认证的本地MCP读取。早期失败日志保留，最终记录见 artifacts/retrieval-capacity/cross-evidence-acceptance.json。不是当前版本的全量封存验收；未构建包、安装、推送、调用真实模型或修改线上/Hermes。

跨断言写入准备另加入完整证据登记计划及写事务内重校验：按来源版本归组，保留原成员身份，排除已撤回根，要求全部成员都有有效支持；独立只读预览不创建候选。实际归并写入器及采纳路由仍待实现；独立审核/语义任务的统一提交输入校验已在随后本地增量实现。阶段记录见实体合并专题及 coalescence-registration-plan-acceptance.json。

统一提交输入校验已将原生准备、当前成功语义任务、独立人工审核和完整证据计划放入同一快照，并提供写事务内全量重校验；仍不执行实际归并写入或采纳。结果仍标记未授权/未执行，不把语义结论当作权限。阶段记录见实体合并专题及 coalescence-submission-acceptance.json。

随后本地增量已实现内部原子L2归并候选命令：统一校验后写入新修订、来源贡献及封印谱系，完整回执/事件共同提交，精确重试幂等。候选不进入L3；原关联需要重绑定，统一采纳/检索路由与跨记录撤回、补偿仍待完成。未开放公共工具/网页，未上线；验收见coalescence-candidate-acceptance.json。

候选写入后续已加入同事务关联重绑定：仅为直接指向目标新修订的关联追加释放/激活历史，再校验完整组件，避免候选提交后组件过期。多级链的未变上游关联保留。统一采纳/检索/入库路由、跨记录撤回及补偿仍未完成；详见coalescence-rebinding-acceptance.json，仍限本地内部命令。

候选另加入正式回执/登记/组件与当前支持的只读审计，区分不可变写入历史和当前使用条件。原根撤回、额外支持或成员修订变化不能静默沿用旧候选。人工审核仍需复核，正式采纳和路由尚未授权；本地记录见coalescence-inspection-acceptance.json。

候选后原人工审核复核已实现：用原生准备回执恢复当时的精确审核对象，在当前来源/证明及声明独立性条件下复验，并要求证明摘要与提交时相同；提供只读预览与写事务内重校验。语义结果后续复验和正式采纳路由仍待完成；记录见coalescence-retained-review-acceptance.json。

候选后语义观察复验已实现：原准备回执重建精确比较输入，核对当前模型版本、原任务绑定/状态、完整引用和提交时结果摘要；严格限制元数据并拒绝重复JSON键。此步不再调用模型，提供同事务重新校验。正式采纳登记及检索/入库路由仍待完成，记录见coalescence-retained-semantics-acceptance.json。

Core87 增加不可变采纳意图与成员登记。内部adopt命令先同事务复验完整候选/人工审核/语义观察，再写入登记、成员、原生回执及事件；不更新原键、评分和L3。登记重开可回读，失效时保留历史而拒绝当作当前依据。检索与入库读取端尚未接入；记录见coalescence-adoption-acceptance.json。

L2检索后续已接入原生采纳登记去重：普通read Agent可在原身份/权限下通过快照限定的内部只读证明完成全链路验证，无借用登记人Session。仅对已独立合格返回的规范记录省略重复别名，不转移文本匹配、评分或L3采纳。入库写路由及L3仍未接管；记录见coalescence-routing-acceptance.json。

L2向量检索现于向量入选后去重，混合检索于候选并集合并后去重；查询供应商后采用只读快照。未索引的规范记录不会导致丢失原记录，代表结果不复制别名cosine、RRF分量或置信度。新增可选coalesced统计与unindexed明确分开。入库写路由、L3采纳及跨记录撤回/补偿仍待实现；验收见coalescence-vector-routing-acceptance.json。

入库路由已增加独立预览和写事务内只读捕获保护，核对所有身份所有者、完整已审核正文变体及当前采纳；当前未接入实际追加。后续需完成证据扩展与登记修订，避免新来源追加后使下一次路由失效。记录见coalescence-ingestion-plan-acceptance.json。

Core88已为同一采纳登记增加不可变版本历史和当前头，支持明确停用、全量复核恢复及审核/置信度变化后的摘要刷新。旧登记无历史时保持虚拟active/0，不复制旧行；暂停时保留历史且读路由不再合并。证据追加及其连续入库复核仍未完成；记录见coalescence-lifecycle-acceptance.json。

Core89新增待复核证据扩展：内部record接口用已采纳路由和已审核正文变体绑定新来源到现有规范知识ID，原证据/置信度/L3不变。条目与原请求/计划/操作回执不可变，同一知识修订和来源版本跨Agent去重，可分页审计、重开恢复，来源或祖先停用时遮蔽请求正文。后续已加入共享模型评估任务及流水线消费，封闭输出只允许支持/反驳/不足及精确引文，提交前后检查权限和准确来源，历史读取在停用/过期后隐藏引文。模型观察仍不批准证据；已补准确事务准备和复用原生操作日志的显式审批声明，真实read/write/accept权限、准确输入、原审批者当前权限均需复核，批准不代表证据已追加。内部已支持批准后追加原生贡献、完整登记校验及同一采纳记录的CAS更新，最后实际路由验证失败会整体回滚。默认断言入库和提取已接入准确待复核路由，不冒充有效贡献；已公开只读evidence_review_list/get/assessment_get供Agent查看条目与当前评估；已公开准确预览、显式批准和原子追加工具，保留原采纳管理员权限上限；默认关闭的阈值委托策略、原生置信度决策及原子执行器已在本地实现；委托策略读取/配置及决策预览/执行已接MCP；Core91已接入现有流水线的可恢复有界自动扫描；低置信度规范知识已接入既有Agent查实派发；待审来源冲突已接原生Agent任务派发，常驻宿主消费、版本化来源Skill及私有交付恢复已本地接通，独立裁决与原审批追加链已本地接通；自动裁决宿主、受限任务队列和两身份合成自动链已本地接通；未消费撤回、新轮次及其网页续办、已消费补偿MCP原子事务已本地接通；补偿网页已本地接通，容量与发布仍待完成；网页证据复核的分页/当前观察/两步批准追加已本地验收，Core92已补已批准未追加记录的索引分页发现与当前状态重验续办。Core90已补扩展登记的专用事件/回执范围索引，整个平台容量验收仍待补齐。分阶段记录见coalescence-extension-acceptance.json及后续评估验收回执。


本地 Core91 增量：证据追加扫描已接入低置信度规范知识的既有 Agent 核验协议，证据追加默认关闭，全局auto_verify保留原默认开启，按当前知识/审核头复用任务。仅核验原活动证据，待审来源不入上下文；派发不改评分或晋升。92 项相关测试通过，细节见 entity-merge-preview.md 的 Core91 查实节。未封包或上线，待审来源冲突已接来源专用Agent任务与只读页面观察，常驻消费入口已本地接通，独立裁决与原审批追加链已本地接通；自动裁决宿主、受限任务队列和两身份合成自动链已本地接通；未消费撤回、新轮次及其网页续办、已消费补偿MCP原子事务已本地接通；补偿网页已本地接通，容量与发布仍待完成；Core92已补批准后刷新续办；网页证据复核基本流程已本地验收；证据追加配置页已在本地接通并通过保存/刷新及并发版本冲突浏览器验收。
