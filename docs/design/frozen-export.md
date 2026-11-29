# 指定冻结修订的私有数据库封存

FrozenExport 提供本地 export-plan / export-create / export-verify。它复制
整个独立平台数据库，不是旧 Hermes 的停写、跨系统快照、部署、恢复或
保留切换后新写入的回滚实现。现有线上服务和权限没有改变。

## 必要条件

调用者必须是数据库的有效管理身份；目前只支持一个且属于该身份的 workspace，
不将其他 workspace 的内容混入导出。整库导出要求每个活动 scope 都已经提交
frozen 状态，并提供完整、准确的 scope → maintenance revision 映射。
已撤回的导入 scope 仍完整保留历史，但不作为可写活动范围。

不能在调用者尚未提交的事务里导出，不能拿旧冻结收据替代当前状态；所有
当前修订与远端排空条件会重新校验。输出必须在已有的私有、规范父目录中，
不接受链接目录。没有服务安装、远端目录或默认导出位置。

## 一致性与密封标记

导出期间持有源库 BEGIN IMMEDIATE，阻止其他数据库写事务。独立的只读
SQLite 连接执行 backup，不复制可能滞后的主文件，也不忽略 WAL 中的数据。
副本关闭连接、切换为单文件 DELETE 日志模式，再 fsync。不会将普通读取
误当成旧源 Hermes 或手工 Trilium 编辑已被停止。

核对所有表（含 sqlite_sequence）的行多重集合摘要和完整 SQL schema 摘要；
逐行哈希保留重复行，不按抽样或表条数判断无损。原文/BLOB 只在私有数据库
中，清单仅含每表条数和摘要，不把正文复制到日志。副本还执行完整性、外键、
workspace/操作者与维护修订检查。复制后再次核对源内容和冻结修订。

platform.db 与 manifest.json 均为 0400，目录 0700。清单先在私有待发布文件
写完 fsync，再用不覆盖的硬链接原子发布 manifest.json，最终 fsync 目录。
数据库和清单缺失、文件/目录链接、未知 sidecar、摘要变化或不完整清单均
不能被当作成功。离线 verify 不开启 PlatformStore，不升级或写回副本。

这是完整性封存，不是数字签名；可信来源仍依赖管理操作、受控捕获、文件
所有权和独立保存的摘要。数据库含完整私人记忆与权限数据，不能公开分享。

## 重放和失败

export_id 标识指定输出目录中的这次封存，不是全数据库通用写操作 ID。
同目录、同导出 ID/操作者/工作区/维护修订且源内容仍完全相同，才允许复用。
不同身份、源状态变化或已存在不完整结果均拒绝覆盖，不盲目新建替代副本。

已原子发布且只剩同 inode 的待发布硬链接时，verify 只报告可清理；create
重试验证后可清理这一已知残留并同步目录。未知或未发布失败结果保留为私有
不完整证据，需要明确检查处理，不能删掉后冒充原操作成功。

离线完整性通过只证明捕获的数据库有效。源后来恢复写入时，旧封存仍可作为
历史副本验证，但不能证明源现在仍被冻结或适合切换。结果始终标明仍需源
复核、ready_for_cutover=false，不会自动恢复、降级或切换线上。

## 命令入口

```sh
python -m seraph_platform export-plan \
  --database /absolute/local-target.db --principal <existing-admin-id>

python -m seraph_platform export-create \
  --database /absolute/local-target.db --principal <existing-admin-id> \
  --expected-revisions /absolute/frozen-revisions.json \
  --output-dir /absolute/private-parent/sealed --export-id <stable-export-id>

python -m seraph_platform export-verify --bundle /absolute/private-parent/sealed
```

frozen-revisions.json 为所有活动 scope ID 到已提交冻结修订的 JSON 对象。
plan 只给出当前清单，create 仍重新验证。verify 无需打开活库，不刷新源状态。
没有对任意服务器安装、目录创建或在线停写的授权隐含在这些命令中。

## 已验证

14 项专项覆盖整库范围/权限、持久冻结与旧修订、独立离线校验、重复复用、
源控制面变更、失败结果保留、链接/篡改/错 workspace、发布中断恢复、并发
恢复和实际 CLI。资源警告作为错误的专项执行通过，SQLite 连接均明确关闭。
完整 Python 489 项通过，启用了本地真实 Trilium Core/编辑器及目标 Hermes 源码。

已有真实快照在新的本地隔离验证库中导入 11,393 条，11,366 导入、27 保留
待核实，随后提交停写并封存：73 表/134,569 行核对通过，重放复用同一封存，
导入历史仍一致，原始 source.db/notes.json 字节未变。详情仅保存在私有
artifacts/real-migration/private/frozen-export-validation/summary.json。
此验证用当前工作区源码，不是既有 0.3.0-3 包；没有调用线上或修改原快照。

恢复到另一个明确目标、切换后新写入保留/对账/回滚、旧源写入方排空和最终
上线确认仍待完成，不能把本封存能力代替这些验收。

## 后续恢复演练

[frozen-restore.md](frozen-restore.md) 已实现明确的新目录恢复，保留身份/权限/冻结，拒绝在后续写入后重放覆盖；真实副本的新写入已通过再次封存保全。它仍不等于旧引擎回退或增量合并完成。
