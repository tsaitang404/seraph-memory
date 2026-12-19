# 多 Hermes 实例共享 Seraph 记忆设计

## 0x00 序

多个 Hermes 实例需要共享用户长期记忆、知识和实体关系，同时保留各自的角色、工具权限、技能集合和本地运行状态。直接让两个实例共用一个 `HERMES_HOME`，或让它们同时改同一份 `SOUL.md`、`MEMORY.md` 和 `SKILL.md`，会把“共享记忆”变成文件竞争。

本设计采用一个共享 Seraph scope，接入多个有独立身份的 Hermes instance。Seraph 保存共享记忆的规范版本；每个 Hermes 保留独立 profile/home，并通过带版本和来源的协议读写共享内容。实例配置文件只做 profile 配置和受控投影，不作为多个实例之间的无锁共享写入口。

本文是代码设计，不代表当前版本已经支持多实例运行。当前实现的 `hermes` 插件配置仍只接受一个 `profile_id` 和一个 `home`，`NativePluginWorker` 每轮只创建一个文件适配器；需要完成本文的实现阶段后，第二个 Hermes 才能接入同一 scope。

## 0x01 目标与边界

### 1.1 目标

1. 多个 Hermes 使用同一个 Seraph scope 查询共享 L2/L3 记忆、实体、关系和来源。
2. 每个 Hermes 有稳定的 `instance_id`、`profile_id`、home、principal 和权限集合。
3. 每次写入保留实例来源、操作 ID、来源 revision、时间和结果。
4. 并发修改使用 CAS；冲突保留双方完整内容，不能按时间戳自动覆盖。
5. 每个实例拥有独立的文件同步游标、Trilium 文档绑定和失败重试状态。
6. 一个实例离线或崩溃时，其他实例仍可查询和处理共享记忆。
7. 可以逐个加入、暂停、撤销实例，不需要迁移或复制共享知识。
8. 能用合成 fixture 验证幂等、冲突、重启恢复、权限隔离和回滚。

### 1.2 不在目标内

- 合并两个 Hermes 的会话数据库、消息历史或本地锁。
- 自动合并不同实例的 `SOUL.md`。
- 自动把所有技能复制给所有实例。
- 用模型判断解决配置冲突。
- 把 Trilium note 标题或文件名当作实例身份。
- 让共享记忆绕过 Seraph 的来源、审核、晋升和敏感内容保护。
- 通过复制 SQLite 文件实现多主写入。

## 0x02 设计结论

### 2.1 “二合一”的准确含义

应当合二为一的是记忆后端：

- 一个共享 scope；
- 一个共享实体和关系空间；
- 一个共享来源和审核链；
- 一个共享 L1/L2/L3 查询入口；
- 一个共享事件和派生处理队列。

不应合二为一的是运行实例：

- Hermes 进程独立；
- `profile_id` 独立；
- `HERMES_HOME` 独立；
- 本地 session、锁、工具配置和技能选择独立；
- Trilium 的 profile 配置笔记独立。

这形成 hub-and-spoke 结构：Seraph 是共享记忆中心，每个 Hermes 是带身份的客户端。

### 2.2 三类内容的归属

| 内容 | 规范来源 | 默认可见范围 | 是否允许多实例直接共写 |
| --- | --- | --- | --- |
| 已审核知识、实体、关系、来源 | Seraph L2/L3 | scope 或授权 namespace | 不直接写文件，走 Seraph CAS |
| 用户长期偏好 | Seraph L1 cache + 派生知识 | scope | 走 cache revision/CAS |
| `MEMORY.md` | Seraph L1 cache 的实例投影 | shared 或 instance-private | 不允许多个 home 无锁共写 |
| `SOUL.md` | Hermes profile 配置 | instance-private，必要时由管理员复制模板 | 否 |
| `SKILL.md` | Hermes profile 技能配置 | instance-private 或显式共享 skill bundle | 否 |
| 会话、游标、锁、工具授权 | Hermes instance | instance-private | 否 |
| 共享 Trilium 知识笔记 | Seraph/Trilium 映射 | scope 授权范围 | 通过 Trilium CAS |
| Hermes 配置 Trilium 笔记 | instance profile | instance-private | 否 |

Trilium note 在一个 Seraph scope 内只能有一个角色。知识映射和 Hermes profile 文档使用同一 note ID 命名空间：绑定 profile 文档时拒绝已存在的知识映射，绑定知识映射时拒绝已存在的 profile 文档。这样两个实例可以各自绑定不同的配置 note，而共享知识 note 不会被某个实例的文件同步流程接管。所有文档同步任务仍携带 `instance_id`，worker 只能 claim 自己实例的任务；冲突保留本地、远端和平台三份内容，恢复必须显式选择并重新验证端点。

### 2.3 `MEMORY.md` 的分层

`MEMORY.md` 不再被视为共享主数据库，而是一个有明确来源的文件投影：

```text
Seraph L1 cache / L2-L3 knowledge
              |
              +-- projection(instance A) -> A/MEMORY.md
              +-- projection(instance B) -> B/MEMORY.md
```

默认推荐两种 cache：

- `shared/user-memory`：跨实例共享的用户事实和偏好；
- `private/<instance_id>/memory`：只给一个实例使用的运行经验和临时上下文。

共享 cache 仍只有一个 revision head。实例提交更新时带 `expected_revision`；版本不匹配就生成冲突，不覆盖另一实例内容。投影失败不会回滚已提交的中心记忆，而是记录该实例的 delivery failure，恢复后按同一 revision 重放。

### 2.4 `SOUL.md` 与技能

`SOUL.md` 默认属于实例。可以从一个受控模板生成多个实例，但模板发布和实例应用是两个操作；实例不能把自身角色文件自动写回共享模板。

技能分为：

- shared bundle：明确批准、无实例专属授权、无疑似凭据的公共技能；
- private bundle：只属于一个 profile 的技能；
- blocked：触发 `CREDENTIAL_CONTENT` 或格式/身份检查的技能，保持阻断。

共享 bundle 只共享版本引用和内容来源，不把文件绑定到多个 home 后再让它们互相覆盖。每个实例仍有自己的启用列表和本地文件绑定。共享技能升级后，实例逐个确认新 revision，再更新投影。

## 0x03 身份、scope 与权限

### 3.1 稳定身份

新增一层 `hermes_instances`，实例身份不能只由 `profile_id` 或 home 推断：

```text
instance_id       UUID，永久标识一个 Hermes 接入实例
scope_id          共享 Seraph 空间
profile_id        Hermes profile 名称
home              绝对路径，实例拥有且私有
principal_id      调用平台身份
status            active / paused / revoked
config_revision   实例配置 CAS 版本
```

`profile_id` 在一个 scope 内必须唯一；home 也必须唯一。重新安装同一个实例可以复用 `instance_id`，新建另一个实例不能复用旧 ID。

### 3.2 权限分离

权限至少分为：

- `memory.read.shared`：读取共享 L2/L3；
- `memory.write.shared`：提交共享 L1/L2 候选；
- `memory.read.private` / `memory.write.private`：访问实例私有 namespace；
- `documents.read` / `documents.write`：该实例绑定的本地文档；
- `skills.read` / `skills.write`：实例技能文件；
- `trilium.read` / `trilium.write`：实例或共享笔记映射；
- `admin.instances`：注册、暂停、撤销实例；
- `work.pipeline`：消费共享派生队列。

实例的普通 `write` 不能修改另一个实例的 home、绑定、权限或 profile 配置。管理员操作必须使用独立的 CAS revision 和审计记录。

### 3.3 查询过滤

每次共享记忆查询都带：

```text
scope_id
requesting_instance_id
principal_id
visibility = shared | private | explicitly_granted
namespace_filter
```

服务端根据授权过滤结果。客户端不能通过提交任意 `instance_id` 来读取另一个实例的私有内容。共享知识的来源中保留产生它的实例，但来源信息不能成为越权读取依据。

## 0x04 数据模型改造

现有 `plugin_documents` 已按 `(scope_id, plugin_id, profile_id, relative_path)` 唯一，并且 noteId 也有 scope 级唯一约束；这是多 profile 文档并存的基础。当前 `plugins.py` 和 `ConfigDocuments.bind()` 仍把活动 Hermes 配置当成单例，需要解除这个限制。

### 4.1 实例表

```sql
CREATE TABLE hermes_instances (
  id TEXT PRIMARY KEY,
  scope_id TEXT NOT NULL REFERENCES scopes(id),
  profile_id TEXT NOT NULL,
  home TEXT NOT NULL,
  principal_id TEXT NOT NULL,
  status TEXT NOT NULL,
  revision INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(scope_id, profile_id),
  UNIQUE(scope_id, home)
);
```

实例配置历史单独保存，不复用 plugin revision：

```sql
CREATE TABLE hermes_instance_revisions (
  instance_id TEXT NOT NULL REFERENCES hermes_instances(id),
  revision INTEGER NOT NULL,
  config_json TEXT NOT NULL,
  reason TEXT NOT NULL,
  principal_id TEXT NOT NULL,
  operation_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY(instance_id, revision)
);
```

### 4.2 文档绑定

`plugin_documents` 增加 `instance_id`，并保持以下约束：

```text
(scope_id, plugin_id, instance_id, relative_path) UNIQUE
(scope_id, plugin_id, note_id) UNIQUE
instance_id -> hermes_instances(id)
```

旧数据迁移规则：现有单一 Hermes 配置注册为一个 `instance_id`，原 `profile_id` 和 home 原样保留；不复制 source、cache、note 或历史 revision。

### 4.3 每实例运行状态

当前 `plugin_runtime_state` 的 key 只按 scope/plugin/key 区分，无法让两个 worker 保存独立 cursor。新增 `instance_id`，或者把所有实例状态包在版本化的 instance state 表中。推荐前者：

```text
(scope_id, plugin_id, instance_id, key) UNIQUE
```

文档 cursor、pending、inflight、last_step、失败退避和 delivery receipt 全部带 instance_id。共享 pipeline 的 outbox cursor仍按 scope 保存，消费任务用幂等键保证多个 worker 不重复产生同一派生任务。

### 4.4 共享 cache 的绑定

`plugin_documents.cache_id` 可以继续指向共享 L1 cache，但绑定关系必须记录：

```text
visibility = shared | private
namespace
projection_policy = on_change | explicit | disabled
```

同一个共享 cache 可以投影到多个实例，但每个实例有独立的 projection cursor 和 delivery 状态。不同实例不能通过绑定关系复制出第二个 cache。

## 0x05 Worker 与 API 改造

### 5.1 插件配置

保留现有 `hermes` 插件作为能力和全局 grant 的声明，但配置不再保存唯一的 `profile_id/home`。实例配置改由 `hermes_instances` 管理。

兼容过渡期：

1. 读取旧单实例配置时自动建立默认 instance；
2. 旧配置 API 返回 `active_instance_id` 和实例列表；
3. 当 scope 有多个实例时，旧的单实例写接口返回 `MULTI_INSTANCE_REQUIRES_INSTANCE_ID`；
4. 不静默选择第一个实例；
5. 删除旧配置字段前保留迁移和回滚读取路径。

### 5.2 Worker 调度

`NativePluginWorker.step()` 改为：

```text
step(scope)
  1. 读取 active instances，按 instance_id 排序并分页
  2. 为每个实例建立独立 HermesFiles(home)
  3. 读取该实例的 document cursor/pending/inflight
  4. 运行该实例的文档和 profile projection
  5. 运行 scope 级 Trilium graph/pipeline 队列
  6. 保存每实例结果和总 step receipt
```

实例之间必须公平调度：单个实例失败不能中断其他实例；每轮对每个实例使用独立 limit 和租约。不能把所有实例的 pending ID 合并进一个列表，因为这样会导致 cursor、权限和恢复边界混淆。

推荐运行形态：

- 一个 worker 进程可以调度多个实例，但每次文件操作只持有当前实例 home 的锁；
- 需要独立故障域时，可运行多个 worker，它们使用相同 scope 的任务租约和不同 instance_id；
- 两种形态都必须使用相同的数据库 CAS、租约和幂等协议。

### 5.3 文件处理

现有 `HermesFiles` 的 owner、权限、符号链接、原子替换和真实 MemoryStore 文件锁检查继续保留。每次创建适配器前必须验证：

```text
实例存在且 active
home 与注册值一致
home 属于运行用户且私有
profile_id 与 home 不被其他实例占用
```

一个 worker 不能因为数据库里的路径变化就直接访问新目录；路径变更必须先暂停实例、完成新 home 的安全检查、创建新 revision，再恢复实例。

### 5.4 共享记忆写入

共享写入 API 统一要求：

```json
{
  "instance_id": "...",
  "namespace": "shared/user-memory",
  "expected_revision": 12,
  "content": "...",
  "operation_id": "hermes:<instance>:<request-id>",
  "reason": "..."
}
```

服务端顺序：

1. 校验 instance、scope、principal 和 grant；
2. 校验 namespace 可见性；
3. 检查 expected revision；
4. 检查 credential-like 内容和大小；
5. 记录 source revision 与 instance provenance；
6. 提交 cache/source 更新和 outbox 事件；
7. 生成 projection 任务；
8. 以 operation_id 幂等返回原收据。

revision 冲突返回双方 revision 和摘要指纹，但不自动选择内容。完整双方正文留在受权限保护的冲突记录中。

## 0x06 事件、幂等与冲突

### 6.1 事件分类

共享 scope 事件：

- `memory.shared.updated`
- `assertion.created/updated`
- `entity.updated`
- `acceptance.changed`
- `projection.requested`

实例事件：

- `hermes.instance.registered`
- `hermes.instance.paused`
- `hermes.instance.revoked`
- `profile.file_updated`
- `instance.document.delivery_failed`

事件必须保留 `scope_id`、`instance_id`（共享事件可为空）、source revision、operation_id 和 event sequence。

### 6.2 幂等键

不同副作用使用不同幂等键：

```text
写入：hermes-write:<instance_id>:<operation_id>
投影：hermes-projection:<instance_id>:<cache_id>:<source_revision>
Trilium：trilium:<instance_id>:<mapping_id>:<remote_revision>:<platform_revision>
提取：pipeline:<scope_id>:<source_id>:<source_revision>:<model_revision>
```

重复请求只能返回原收据，不能重新创建 source、cache、note、embedding 或同步意图。网络成功但响应丢失时，按原 intent 对账，不盲目重发。

### 6.3 冲突分类

| 冲突 | 处理 |
| --- | --- |
| 两个实例同时写共享 cache | CAS 失败，保留双方版本，进入人工/显式合并 |
| 一个实例写 Seraph，另一个编辑本地投影 | 形成三方冲突，不能用本地时间覆盖中心版本 |
| 两个实例绑定同一 noteId | 拒绝绑定，除非声明为同一个共享映射 |
| 两个 profile 使用同一 home | 注册拒绝 |
| 同一技能不同 revision | 每实例保留绑定 revision，升级需显式确认 |
| Trilium 远端变化且平台也变化 | 使用现有三方 CAS，保留完整 HTML/正文 |
| 某实例撤权时存在未决投影 | 暂停发送，保留 intent，管理员对账后处理 |

共享知识的语义冲突仍由现有来源、身份、审核和晋升流程处理。多实例来源数量不能被当成独立来源数量；同一用户或同一 Seraph 事实的多个实例重复提交必须去重。

## 0x07 Trilium 设计

### 7.1 共享知识笔记

共享知识笔记绑定到 scope 级 canonical mapping。任一 Hermes 可以在授权范围内观察和提交变更，但远端写入仍通过现有 note revision/blob CAS。实例来源写入审计，不创建多个镜像 note。

### 7.2 profile 配置笔记

`SOUL.md`、profile-specific `MEMORY.md` 和技能笔记使用各自 instance_id 的绑定。两个实例不能绑定同一个配置 noteId。

### 7.3 回声抑制

Seraph 生成的投影写回 Trilium 时，记录 `projection_operation_id` 和目标 revision；Trilium 事件回流时识别该 receipt，不重新生成记忆。人工编辑同一 note 仍按现有三方冲突流程处理。禁止通过 note 标题、正文相似度或路径猜测实例归属。

## 0x08 生命周期与回滚

### 8.1 注册第二个实例

1. 以管理员读取当前 scope 和 Hermes plugin revision；
2. 创建 instance 计划，检查 profile/home 唯一性；
3. 为实例绑定 principal、grant、home 和文档集合；
4. 对每个 `SOUL.md`、`MEMORY.md`、技能执行明确的 bind/adopt；
5. 先启用 `documents.read`，运行只读 shadow；
6. 只读连续稳定后启用共享 memory read；
7. 再单独启用 shared write、projection 和 Trilium write；
8. 每个阶段都保留 instance revision 和回滚指针。

### 8.2 暂停与撤销

暂停实例只停止该实例的 worker 和投影，不冻结共享 scope。撤销实例前：

- 停止其新写入；
- 等待或对账该实例 intent；
- 记录未发送和未决任务；
- 保留历史 source、audit、mapping 和 projection receipt；
- 删除实例凭据引用前确认没有未决远端请求。

撤销不删除共享记忆，也不删除另一个实例的文档和映射。

### 8.3 回滚

回滚实例配置时，只回滚 `hermes_instance_revisions` 和该实例投影。不能用旧的 `MEMORY.md` 或 SQLite 备份覆盖共享 Seraph 数据库。共享记忆修复必须按 source/cache/assertion revision 逐项生成新版本；旧版本保留审计。

## 0x09 分阶段实现

### Phase 1：数据和兼容层

- 新增 instance 表、revision、唯一约束和迁移；
- 将现有单实例登记为 default instance；
- 增加 instance list/get/register/pause/revoke API；
- 单实例回归必须完全不改变行为；
- 旧配置 API 在单实例时继续兼容，多实例时明确报错。

### Phase 2：多实例 worker

- 将 `NativePluginWorker.documents()` 的单一 `HermesFiles` 改为按 instance 分页；
- runtime state 和 cursor 加 instance_id；
- 每实例独立 pending/inflight/receipt；
- 增加公平调度、失败隔离和重启恢复；
- 共享 graph/pipeline 队列保持 scope 级并发安全。

### Phase 3：共享 cache 和 projection

- 为 cache 增加 visibility/namespace/projection policy；
- 实现 shared cache 到多个 `MEMORY.md` 的版本化投影；
- 实现共享写入 CAS、冲突记录、幂等回执；
- 明确实例私有 cache 不进入共享检索。

### Phase 4：技能和 Trilium

- 引入 shared/private skill bundle；
- 共享技能升级按实例确认；
- Trilium 配置绑定增加 instance_id；
- 共享知识 note 与 profile note 分开；
- 保留 `CREDENTIAL_CONTENT` 阻断，不因共享模式绕过。

### Phase 5：合成验收和灰度

- 先启动两个本地合成 Hermes instance；
- 运行只读 shadow；
- 开启一个实例写入，再开启第二实例写入；
- 验证冲突、重放、断电恢复、撤权和回滚；
- 通过全部验收后再考虑生产第二实例。

## 0x0A 合成验收矩阵

至少需要以下 fixture，全部只使用仓库代码和临时 SQLite：

| 编号 | 场景 | 必须证明 |
| --- | --- | --- |
| M1 | 两个实例注册 | instance/profile/home 唯一，旧单实例迁移不变 |
| M2 | 同一 shared cache 读取 | 两实例读到同一 revision 和同一 source 链 |
| M3 | A 写入后 B 查询 | B 能看到新版本，带 A provenance |
| M4 | 并发 CAS | 一个成功，一个 `REVISION_CONFLICT`，双方正文保留 |
| M5 | 重复 operation_id | 不重复创建 source/cache/job/embedding |
| M6 | 本地投影 | A/B 各写自己的 `MEMORY.md`，不互相覆盖 |
| M7 | 投影失败恢复 | B home 不可用时中心写入不丢，恢复后按同 revision 重放 |
| M8 | 私有 namespace | B 无法读取或写入 A private cache |
| M9 | SOUL 隔离 | A 修改 SOUL 不改变 B 的文件和绑定 |
| M10 | 技能阻断 | 含 credential-like 内容的技能仍返回 `CREDENTIAL_CONTENT` |
| M11 | 共享 Trilium note | 一个 mapping、CAS 写入、回声不重复提取 |
| M12 | 配置 note 隔离 | 两实例不能绑定同一 profile note |
| M13 | 一个 worker 失败 | A 失败不阻塞 B，状态和 retry 分开 |
| M14 | 两 worker 并发 | 租约、fencing 和 cursor 不重复处理副作用 |
| M15 | 重启恢复 | pending/inflight 恢复，未决远端结果不盲目重发 |
| M16 | 撤销实例 | A 停止新写入，B 继续使用共享记忆，历史可审计 |
| M17 | scope 隔离 | 两个 scope 的查询、事件和 note mapping 完全隔离 |
| M18 | 旧 API 兼容 | 单实例调用继续工作，多实例调用要求 instance_id |

通过标准不是“服务 active”，而是每项都具备数据库断言、返回值、审计记录和重启后的复读结果。没有真实 Hermes/Trilium 连接时，只能报告合成协议通过，不能称为生产验收。

## 0x0B 自评审

### 11.1 已确认的基础

- 当前 `plugin_documents` 已有 `scope_id`、`profile_id`、`relative_path`、`note_id` 和 revision，能够保存多个 profile 的文档绑定。
- 当前绑定约束已经阻止同一 scope 下相同 profile/path 和相同 noteId 重复绑定。
- 当前 `HermesFiles` 已有 home 所有权、权限、符号链接、普通文件、UTF-8、大小和原子替换检查。
- 当前同步已经有 source revision、baseline、三方冲突、Trilium CAS、任务租约和失败对账基础。
- 当前安全策略会阻止 `CREDENTIAL_CONTENT`，多实例设计不改变这个阻断。

### 11.2 发现的实现缺口

1. `plugins.py` 的 Hermes 配置要求配置键严格为 `profile_id/home`，没有实例注册表。
2. `ConfigDocuments.bind()` 只接受当前 plugin 配置中的单一 profile。
3. `NativePluginWorker.documents()` 只读取一个 Hermes home，并把 cursor/pending/inflight 存在 scope/plugin 级状态。
4. `plugin_runtime_state` 当前没有 instance_id，多个 worker 会竞争同一状态键。
5. `profile_delivery.py` 通过活动 Hermes 配置查找绑定，无法安全选择第二实例。
6. Trilium graph 处理已有 instance_id，但 destination policy 仍与当前单一插件连接配置绑定；共享知识和 profile 配置需要分开策略。
7. 共享 L1 cache 可以被多个文档绑定引用，但目前没有 visibility、namespace 和 projection cursor 契约。
8. 现有设计未定义同一共享事实由多个实例重复产生时如何计数，必须复用来源族和内容去重规则，不能把实例数当独立证据。

### 11.3 设计风险

- **权限扩大风险**：把 plugin grant 复制给第二实例可能让它获得不需要的 Trilium 或文件写权限。解决方法是实例 grant 取全局 grant 与实例 grant 的交集，并在每次执行前检查。
- **重复模型处理**：多个 worker 看到同一 outbox 可能重复提取或向量化。解决方法是 scope 级任务唯一键、租约/fencing 和 source/model revision 校验。
- **投影回声**：Seraph 投影到 `MEMORY.md` 后再次被当成新用户输入。解决方法是 projection receipt、source system 标记和事件回声抑制。
- **配置污染**：将 shared cache 直接映射成两个可写文件会产生隐含多主。解决方法是中心 CAS，文件只作为受控投影。
- **路径身份欺骗**：数据库中路径被替换后 worker 访问错误 home。解决方法是注册实例 revision、home 唯一约束和运行前 realpath/owner 检查。
- **撤权期间的远端副作用**：撤销实例时可能已有 Trilium 请求在网络中。解决方法是冻结该实例发送、对账 intent/attempt，再完成 revoke。
- **把运行状态误认为健康**：两个进程显示 active 不代表同步正确。验收必须连续观察 cursor、pending、inflight、失败和实际内容。

### 11.4 自评结论

方案满足共享记忆与实例隔离两个目标，且复用了当前 Seraph 的 source、revision、CAS、租约和 Trilium mapping 设计。最关键的改动不是复制第二个 Hermes 配置，而是把当前“单一活动 profile”提升为“显式 instance registry”，并把所有文档游标、投影任务和权限检查绑定到 instance_id。

当前不应直接把第二个 Hermes 接入现有生产 scope。实现 Phase 1 和 Phase 2、完成 M1-M8 后，才具备只读共享灰度条件；完成 M9-M18 后，才具备共享写入和 Trilium 双向同步的验收条件。

## 0xFF 跋

最终形态是一个 Seraph 记忆中心、多个有身份的 Hermes 客户端。共享事实集中在 Seraph，实例配置留在各自 profile，`MEMORY.md` 由中心版本化投影，Trilium 依据共享知识和实例配置分别建映射。这样既能让多个 Hermes 共享同一套长期记忆，也能保留每个实例独立的角色、权限和故障边界。

这份设计完成的是边界、数据模型、协议和验收标准。代码改造尚未开始，生产第二实例尚未接入。
