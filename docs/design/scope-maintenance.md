# 持久化的范围停写边界

ScopeMaintenance 只控制独立平台某个 scope 的普通 API 写入和任务提交，不是
线上停机命令。没有停止 Hermes、Trilium、Agent 文件写入或任何服务器进程。
原始 legacy SQLite 不受此新平台开关控制；正式迁移仍需协调所有旧写入方。

Schema 24 以不可变 scope_maintenance_revisions 和 CAS 头保存状态、理由、
中断任务元数据、操作者和 outbox 水位。默认 active，仅管理身份可显式冻结或
恢复。恢复要求当前维护修订，不更改原有 grants、凭据或任何外部权限。

## 事务边界

普通 write/accept/work/admin 等 scope 操作在当前授权检查后查询停写状态。
冻结时返回 SCOPE_FROZEN，连已成功写操作的幂等重放也拒绝；读取仍按原有
权限可用。维护控制使用独立管理权限通道，不允许普通 Agent 绕过停写。

维护变更与普通写入都通过同一 SQLite BEGIN IMMEDIATE 序列化：先前事务
提交后才能建立边界，后续普通事务看到 frozen。冻结记录和 outbox 水位在
同一事务中，插入失败不会留下任务围栏或半个维护状态。数据库锁超时不代表
已建立边界；应重新读取当前状态，仍复用原操作 ID，不凭超时声明成功。

configure 收据是该操作提交时的快照，带 fresh_read_required。旧冻结操作
在恢复后重放仍返回旧收据，不能据此判断当前已经冻结；要用 get 读取当前
修订，后续导出/切换还需校验该修订。此处尚未实现最终迁移的导出封印。

## 运行中的任务

冻结在同一事务中增加运行任务的 fencing_token，并令其租约到期，保存
原 token、attempts 和 max_attempts 的审核信息。即使冻结后又立即恢复，
旧模型回调也不能拿旧 token 提交。已发出的模型请求无法由数据库取消。

恢复后，尚有预算的任务按新一代租约重领；不回退尝试次数、不增加重试
上限。原本已用尽预算的中断任务会在下一次领取检查中明确失败，需单独
处理，不能无期限重试或悄悄增加额度。排队任务、来源原文和历史均保留。
超过 1000 个运行任务要求先排空，避免建立无界维护事务。

Worker 进程、监督器及 Agent 的启停仍由最终切换流程负责；本开关不会
自动重启服务，不能把可重领任务解释为线上进程已经恢复。

## 外部写入必须先排空

尚无 target_present 观察的 Trilium 发送尝试，以及仍有效的 trilium.push/1
租约，会使冻结失败 SCOPE_REMOTE_NOT_QUIET。expected_present 只能证明
观察时旧内容在，不能证明一个网络请求已经结束，因此同样阻断。

这里选择拒绝宣告外部安静，不自动重试、放弃发送或吊销连接。没有提供
强行忽略的开关；未决/no-op 尝试仍需后续明确的排空/作废协议。已确认目标
存在的历史发送可继续保留。新发送和远端写入的本地确认在冻结后均被拦截。

此边界不冻结用户在 Trilium 的手工编辑、不取消已发出的网络请求，也不
阻止拥有文件系统权限者直接写库。账户/权限管理和数据库版本升级属于
管理控制面，不在普通知识写入边界之内。整个数据库备份/切换仍需额外的
管理静默及实际写入方排空，不能拿本开关代替跨系统一致性保证。

## 本地与 Agent 接口

HTTP/MCP 暴露 scope_maintenance_get / scope_maintenance_configure，描述包含
权限、修订、读取边界和外部排空条件。Bearer 作用范围上限和数据库管理权限
仍独立校验；普通 Agent 可读取已授权范围的状态，不能配置维护模式。

```sh
python -m seraph_platform maintenance-get \
  --database /absolute/local-target.db --principal <existing-id> --scope <scope-id>

python -m seraph_platform maintenance-set \
  --database /absolute/local-target.db --principal <existing-admin-id> --scope <scope-id> \
  --state frozen --expected-revision 0 --reason 'Approved local maintenance' \
  --operation-id <stable-freeze-id>
```

恢复用 state=active 和刚读取的修订。命令要求已有目标文件，不初始化新库。
不要把示例当成对线上停写或修改服务器的授权。

普通离线导入/回滚不能绕过冻结。纯维护事件不纳入导入的领域数据摘要，
所以未改变知识的冻结/恢复不会误报原文变化；原始维护事件仍完整保留。
任务已经运行、知识变化等原有回滚保护不变，冻结时不允许直接执行回滚。

## 本地验证

16 项专项覆盖读取/写拒绝、持久化/修订/幂等收据、跨连接事务序列化、冻结
失败整体回滚、任务 token 和有限预算、管理员/HTTP 范围校验、CLI、导入
回滚保护、合成模型调用期间的冻结/恢复语义、
未决远端尝试/活跃推送租约和已确认发送。这里的合成模型直接 transport hook
模拟跨连接控制，未使用真实外部大模型。

启用本地真实 Trilium Core/编辑器及目标 Hermes 源码的完整 Python 回归
475 项通过。没有线上停写、重启、部署或权限修改。新 Schema/模块尚未进入
原有 0.3.0-3 候选包，源服务的停写/增量与新写入回滚方案仍需继续完成。

## 后续封存能力

已补充 [frozen-export.md](frozen-export.md) 的本地整库封存：重新验证所有活动范围的当前冻结修订、持有写事务排除并发、逐表及副本完整性核对，原子发布清单并拒绝覆盖。旧冻结收据和离线校验仍不代表源当前状态或线上切换成功。
