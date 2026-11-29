# 旧 fact_store 读取、添加与反馈兼容

新增内部 LegacyFactTools.read 和受认证工具 legacy_fact_read，为指定 scope
及已导入 instance 提供 search/list/probe/related/reason。返回旧整数 fact_id、完整
正文、旧分类/标签/标题以及当前原生修订引用；不把 UUID 当作旧整数 ID。
没有创建旧 ID 别名、自动绑定实体或更改旧引擎源码。

读取先经过原生 L2 eligibility：旧 ID 映射不是召回许可，一个分段被隔离、
证据失效或权限撤回时整条事实不返回。内容来自当前原生修订；未改动的
分段按不可变原文恢复完整空白，不能把被核心文本规范化裁掉的边界空白
丢失。分段正文被单独修改后报 LEGACY_CHUNK_EDIT_NEEDS_REVIEW，不猜测
如何拼成原旧事实。未知整数表示、映射断裂或超响应限制也明确拒绝。

category/tags/trust_score 是历史导入元数据，min_trust 只过滤该历史分数，
不设置/提升原生 confidence；无历史分数不发明数值。实体查询使用规范化
后的唯一精确名称，多名歧义拒绝，不依据名称创建身份。reason 当前是同一
事实的全部实体成员条件。search 是明确声明的词法投影，不冒充旧混合
FTS/HRR 排序。结果过大要求降低 limit，不静默截断单条正文。

related 接受与 probe 相同的唯一精确实体名，返回直接关联事实，以及通过
当前可召回的显式关系连到的一跳邻居事实。不递归扩展，不使用原始导入
关系行绕过召回资格，也不通过文本相似性猜边；双向考虑关系的端点，
不改变原关系方向。关系待核实、来源撤回或失效后不能继续提供遍历依据；
邻居事实自身仍需所有分段可召回，分类、历史分数、权限和数量上限照常适用。
返回 method=structural_one_hop_legacy_projection，明确区别于旧 HRR 相似度。
这是新平台上的原名调用支持，不是旧检索算法和排序的完整等价实现。
Hermes 别名与 HTTP/MCP 描述同时公布 related，返回事实版本可用于原有反馈。

6 项图查询专项及 1 项 Hermes→认证 HTTP→反馈版本专项新增覆盖一跳边界、
待核实边、撤回依赖、邻居隔离、过滤、歧义、越权及接口描述；与旧事实/
Hermes 别名共 26 项通过。此能力尚未进入 0.3.0-4 包，线上未启用。

该接口通过实际本机认证 HTTP 验证描述和返回格式，读取不改变操作/事件
计数。还覆盖分段保留、单段隔离、单段编辑歧义、分类和历史分数、实体
歧义与越权。

legacy_fact_feedback 要求读结果中的完整 native_revisions，任一分段改变
全部拒绝，多个分段的反馈/审查/查实任务同一事务。helpful 仅记录，
unhelpful 转 uncertain/待查实；不提高 confidence，不改旧 trust_score。
稳定操作键确保丢响应重试不重复记录，采信版本与反馈仍是不同机制。

Hermes 入口可显式配置 legacy_instance_id，才会注册 fact_store/fact_feedback
原名；默认不注册，且先校验该导入实例可访问，不创建替代实例。旧名字
提供 add、update、remove、四项读取及反馈，描述/枚举没有未实现动作。instance/scope 由宿主
固定，Agent 不能覆盖。别名记录本会话实际返回的 native_revisions，反馈
使用宿主稳定 tool_call_id 或显式 operation_id；没有读缓存或稳定 ID 则
拒绝。重试缓存冻结原请求，重新读到新版本不会悄悄改写旧反馈的含义。
缓存有上限，切会话清空；跨进程/跨会话未保留缓存，不宣称透明恢复。

真实 Hermes MemoryManager 已验证旧名读取、负反馈、隐去待查实事实及
反馈去重；目标 0.23.1 源码离线回归也覆盖该路径。它仍不是完整旧工具
兼容，旧 trust_delta、实体维护、related/contradict/self_heal 尚未
支持，线上切换继续阻断。当前仅工作区实现，已有 0.3.0-2 候选包不包含
此后新增的读取/反馈兼容层。

## 添加与整数身份

Schema 21 用独立 legacy_tool_facts/parts 表绑定新整数 ID、原生断言、
来源和初始分类/标签/标题，不修改离线导入账本。实例必须已存在，按当前
完整文本去重，重复内容沿用既有 ID，且不改旧元数据。分段已被单独修改
而无法完整重组时拒绝添加，不能用猜测的拼接做唯一性判断。

分配器在写事务中保留所有已有 ID，也保留旧关系、映射、笔记里的已知
数字引用（包括失效 factId/不明 syncKey），新 ID 不会重新占用那些号码。
未知/损坏的引用结构明确要求核实；不自动恢复任何失效引用。多个独立
数据库连接并发添加仍分配不同 ID，提交中断回滚来源、别名、分段及操作。

新来源进入 memory.l1/1 流水线，完整文本另有原始来源，分段保留显式
边界；核心规范化裁去的空白可据原始来源恢复。仅创建 L2 候选，不自动
建名实体、调用模型或接受 L3。新事实没有历史 trust_score，返回 null；
min_trust 只过滤旧导入分数，不把这个历史过滤器当新事实的置信度门槛。
是否召回新候选仍由原生 eligibility 决定。来源不能通过泛型 source_record
覆盖；旧导入回滚在发现新写入时拒绝，不能隐藏新事实。

旧名 add 需要稳定 tool_call_id 或 operation_id，返回原有整数 fact_id 与
status=added；另用 already_existed 表示精确重复。跨会话重放仍需原请求
身份；不会按重试次数创建新对象。请求/重试缓存有容量上限，无稳定请求
身份或容量不足时拒绝，不自动生成随机写入 ID。


### 重复添加与审核状态

重复添加不会解除原生审核限制。添加结果中的 retrieval_eligible_at_write
只记录该事务提交时的 L2 召回资格，fresh_read_required 始终为 true；
幂等重放保留原操作结果，不能把它当作当前的审核状态。旧名 fact_store
在该快照不具备召回资格时返回 status=review_required，而不是普通 added。
负面反馈后重复添加沿用整数 ID，不新增来源、不清除审核、不提高置信度。
读取必须重新经过当前原生召回规则。此变更尚未进入现有 0.3.0-2 包。


## 撤回与共享来源（Schema 22）

legacy_fact_remove 要求完整的已读 native_revisions、稳定操作键与非秘密理由。
同一事务插入不可变 legacy_fact_withdrawals、审核限制和事件；不删除或覆盖
原始来源/账本/断言修订/采信记录。withdrawn 的旧 ID 仍可做历史身份解析，
不能召回或反馈；重复撤回返回 removed=false，原操作重放仍返回原收据。
Hermes 原名 remove 必须本会话先读，冻结原始修订与调用身份，丢响应后安全重试。

撤回的是该事实独有的原始来源，不是共享断言 UUID。完整谱系和召回的同一
来源规则用于检查所有受影响修订；仍有有效独立证据的修订保持原状态。
失去全部有效证据的修订（含归档派生及旧的 L3 采信修订）写入 needs_review，
置信度清空。当前不同来源支撑的新修订不受影响。原始来源修订已变化时拒绝
猜测撤回；分段任一版本变化整单拒绝。提取器的入队/调用/提交检查同样读取
撤回标记，不能用归档绕过撤回。

重新添加相同文字使用新整数 ID，并复用原生身份；审核限制保留，返回
review_required，不借新来源自动恢复旧 L3。该限制仍需显式查实/修正。
历史 ID 不复用，新操作不能让对旧 ID 的删除重试误撤回后来添加的事实。
此实现只在本地验证，现有 0.3.0-2 包尚未包含 Schema 22，线上未启用。


旧库 relation.fact_id 是明确的依赖声明。撤回时从不可变导入账本核对关联
关系来源，将其与事实原始来源一起登记到 legacy_fact_withdrawal_sources；
这些关系行不能冒充撤回后剩余的独立证据。关系若另有未撤回事实或其他
有效来源仍保留。映射缺失/来源修订已变化时事务拒绝，不猜测或删除原行。
历史修订的审核更新仍推进全局并发版本，但读取当前修订状态从该修订的
最新审核记录取得，不把旧 L3 的限制错误应用为新 L2 的状态或置信度。


## 版本化修改（Schema 23）

legacy_fact_update 接受正文 content、tags、category；禁止 trust_delta，置信度
仍走显式证据审核/反馈工具。沿用整数 fact_id，用不可变 legacy_fact_edits
及 edit_parts 保存每一版来源、元数据和完整分段。断言 UUID 表示原生断言身份，
正文改变可映射到不同断言；整数事实身份保持不变。不会修改共享断言的正文，
也不把另一个整数事实偷偷合并过来；完整文本冲突要求身份核实。

正文修正使旧来源、旧编辑来源及明确依赖它的 relation.fact_id 来源失效，
归档同样继承失效；没有其他有效证据的旧修订写待核实，然后建立新来源和
L2 候选。旧原文、旧整数映射、元数据、采信版本、实体及历史关联均保留；
新正文不沿用旧历史 trust_score 或按旧文本提取的实体关联，不自动提取新实体
或晋升 L3。重复/未变分段若仍带原有审核限制，整个事实继续要求查实。

只改标签/分类不创建新来源、不重建断言、不清除置信度或历史分数，但仍增加
fact_revision。读结果给出 fact_revision 和 native_revisions；修改、反馈和撤回
同时检查两种版本，以阻止正文未变时的元数据并发覆盖。未提供事实版本的旧
调用只按初始版本 1 处理，不能绕过后续修改。Hermes 适配器只缓存本会话实际
读取的版本；写入后必须重新读。操作键冻结原请求，丢响应后仍重放原结果，
不会拿刷新后的内容改变旧请求。跨连接同时修改同一版只有一个能提交。

全部旧来源失效、审核限制、新来源/别名/分段、事件和命令收据在同一事务中；
任一步失败全部回滚。泛型 source_record 不能覆盖编辑持有的来源。已被原生
工具独立修改、无法与别名原始来源一致核对的正文拒绝猜测，需先显式对账。
当前仅工作区实现，已有 0.3.0-2 包不含 Schema 23，线上未启用。

## contradict 的向量缺失诊断

实际捕获的源库 298 条事实中 hrr_vector 非 NULL 为 0。原旧算法没有向量
时也返回空，但这不是“已分析且没有矛盾”。没有重新生成向量或构造分数。
该证据只代表现有捕获快照，不声称当前线上源未继续发生变化。

legacy_fact_read(action=contradict) 与 Hermes 原名 fact_store.contradict
现提供明确诊断：仅在该导入实例全部已导入事实都没有 HRR 值时返回空
results，method=legacy_hrr_unavailable/1、analysis_performed=false、
reason=NO_ARCHIVED_HRR_VECTORS、absence_proves_consistency=false，且明确
new_or_corrected_facts_examined=false。不查询新平台结构候选、不调用模型、
不改状态。category/limit 只保留旧参数入口，不能使诊断成为类别分析；
archived_fact_rows 始终是整个实例的已导入事实数，不是假称类别结果数。

只要归档出现任何非 NULL hrr_vector（包括空或畸形值），立即
LEGACY_HRR_UNSUPPORTED，不能因解码失败或某个类别没有向量伪装全库缺失。
真正 HRR 相似度实现、数值核对和语义查实仍待完成，不宣称通用旧算法兼容。
查询禁止 min_trust/query/entity/entities 等其他动作参数，授权/实例仍实时检查。

6 项专项覆盖空结果语义、零写入、认证描述/别名、存在或畸形向量拒绝、
参数/权限、原生新事实不被假称已检查，与相关测试共 26 项通过，资源警告
作为错误。目标 Hermes MemoryManager 入口增加了原名诊断调用校验。
真实副本在新临时库完整导入后核实：11,393 输入、11,366 导入、27 待审，
298 条事实/0 向量，查询零写入，原始 source.db/notes.json 摘要未变。
私有证据 artifacts/real-migration/private/legacy-hrr-readiness.json。
此诊断仅工作区实现，既有包及线上未改。
启用本地真实 Trilium Core/编辑器及目标 Hermes 源码的完整 Python 549 项
全部通过，无跳过，见 artifacts/packaging/legacy-contradict-full-regression.log。
