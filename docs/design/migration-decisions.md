# 迁移决策契约

`seraph_platform/migration_decisions.py` 提供纯函数 `template(report)` 和 `validate(report, document, resolve_entity)`。它不连接网络、不打开数据库、不执行绑定或创建，也不修改原核查文件。校验通过只产生计划，不能作为已经迁移的证据。

文档版本为 `seraph.migration-decisions/1`。整体绑定核查报告的规范 JSON SHA-256 和来源实例；每项绑定 review_id 及该项全部证据的摘要。必须完整覆盖核查项，拒绝未知项、重复项、遗漏项、证据漂移和未声明字段。非 pending 项必须填写审核者、理由和非空证据引用；这些字段记录审核意见，不证明引用真实性，执行器仍须核实。

支持的处置：

- pending：保留未决，不批准身份。
- bind_entity：将笔记绑定到经核实的既有实体。
- supplement：保留为既有实体的补充来源。
- independent_entity：明确提出独立实体；计划标记仍需创建，不自动创建。
- historical：仅保留历史来源，不恢复为有效知识。
- retract：提出撤回采信；不删除原始来源或历史。

绑定和补充只能提交同源旧实体 ID。调用方必须提供正式目标范围的解析器，验证实例、实体存在性、权限和范围，然后返回当前目标 UUID；契约拒绝直接提交试验库 UUID。本地执行器已按同一实例、批次及 scope 解析，并要求管理身份；尚无面向网络客户端的认证入口。

失效引用只允许 pending、historical 或 retract，不能通过此文档恢复或重定向。需要修正时应以新的有效证据，经核心 API 创建可追溯修订，而不是伪造旧身份连续性。

验证结果带完整决策摘要、逐项摘要、解析后的目标、待核实数量和 applied=false。本地执行器已在同一事务中核对逐条来源账本摘要、笔记来源修订、目标身份与权限，记录幂等收据、处置版本及补偿事件。不同数组顺序产生不同整份决策摘要，故提交后不得重排后冒充同一收据。

本地验收：8 项契约专项测试、全仓 Python 126 项通过；现有真实核查报告 249+27=276 项模板完整校验，全部保持 pending，报告文件摘要未变。未生成已批准决定，未调用线上，也未更新 pacman 包。

## 本地事务执行器

`DecisionExecutor.apply` 接收整份报告、决策、每个非 pending 项的 expected_heads 和 operation_id。只支持已有身份绑定、补充来源、历史保留和撤回处置；独立实体提案明确阻塞，须另经核心创建接口核实后接入。一个批次失败会回滚全部事件、头指针、操作收据和 outbox。重复 operation_id 同输入返回原收据，异输入拒绝；授权在收据重放之前重新核查。

schema v3 追加不可变 migration_decision_events 和可比较更新的 heads；v1/v2 升级与原数据保留在一个迁移事务中完成。原始 import_items、legacy_refs 和 trilium_bindings 不覆盖，处置作为来源解释的覆盖层。`note_bindings` 提供有效实体关联视图；现有离线审计接口仍返回原始快照，并非同步运行时 API。historical/retract 只改变该来源的迁移处置，不伪装成全平台事实撤回；后续检索与同步入口必须显式接入此覆盖层并验证效果。

`compensate` 要求指定当前事件 ID 和理由，追加恢复前一个处置语义的新修订；没有前一处置则恢复原始导入解释。旧事件仍保留，过期 expected_head 不可覆盖后续修改。补偿只处理决策覆盖层，不撤销之后由其他工具产生的实体或事实修订，不是线上完整回滚机制。

本轮 12 项执行器测试通过，包括整批原子回滚、并发竞争、权限撤销后重放、来源修订漂移、操作 ID 冲突、不可变历史、v2 升级、撤回 scope 拦截及补偿后重启读取。全仓 Python 138 项通过。真实的 276 项仍全部 pending，未将任何真实决定入库；pacman 0.2.0-2 历史产物未重建，不包含本轮功能。

## 独立笔记登记的后续入口

原 apply 对 independent_entity 的拒绝保持不变。经明确独立实体审核后，可使用单独、默认关闭的 NoteIdentityRegistration/register-note，在额外创建授权下登记稳定来源键并记录有效绑定；见 [note-registration.md](note-registration.md)。不把 pending 或提案本身变成创建权限，真实清单仍全部 pending。
