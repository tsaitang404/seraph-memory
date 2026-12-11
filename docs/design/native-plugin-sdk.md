# 原生插件 SDK：固定绑定、状态与事件

这是详细设计第 11 节的第一阶段实现，继续复用当前仓库、核心应用服务和三个内置插件。
首期只面向经过审核、随 pacman 包安装的原生 Python 插件。它是合作式接口，不是
Python 安全沙箱；原生代码仍属于可信平台代码，不接受用户上传入口或任意动态导入。

## 已实现接口

`NativePluginHost(store).bind(session, scope_id, plugin_id=...,
configuration_revision=..., capabilities=[...])` 固定当前身份、空间、配置版本和
能力上限。绑定要求管理员及该空间 work 权限。每次操作重新检查真实授权、插件
启用状态、声明审核状态、版本兼容性和配置修订，不能通过旧绑定恢复已撤销权限。

- `check(*capabilities)`：请求能力必须同时属于绑定上限和当前实际授权。
- `config()`：返回独立的非秘密配置副本，包括已有凭据引用；不返回凭据值。
- `core(name, arguments)`：按白名单访问同一核心应用服务，身份和 scope 由宿主固定，
  禁止调用者注入。当前提供 published-only `skill.export`（repository.read）、
  `entity.get`、`entity.resolve` 与 `assertion.get`（graph.sync）。不提供任意工具名或写库捷径。
- `state_get/put/history`：按 scope + plugin_id + logical key 隔离运行状态；单键
  16 KiB，逻辑 key 128 字符，版本核对、幂等操作、历史分页和不可变修订。
- `events(event_types, after_sequence, limit)`：显式事件白名单及对应能力检查；
  返回本空间事件元数据，不含知识正文、事件操作参数或凭据。分页不自动推进游标。
- `job_status(job_id)`：仅本插件命名空间、本空间的任务元数据；不返回 payload/result，
  不排队、不重试、不取消任务。
- `contributions()`：返回通过同一绑定检查的已声明扩展点副本，不执行插件 HTML。

状态写入保存修订和当前指针，并与 operation 回执在同一事务中提交。操作标识按
空间和插件命名；相同输入重放复用结果，不同输入复用标识被拒绝。状态只用于
游标、运行进度等非秘密元数据，不能代替知识来源和证据。凭据样式检测仅是保守
拒绝机制，不是完整敏感数据分类；插件作者不得把秘密或业务正文写入运行状态。

## Git 已接入

Git 原生读取和发布任务在真实 I/O 前后，通过 SDK 固定并复验对应配置与能力。
发布任务通过 `core('skill.export', ...)` 取得确切发布版，仍保留原有可信任务账本、
租约、候选证明、审批摘要、先保存尝试再发送、只读核实及分支并发保护。
SDK 不允许绕开这些发布流程，也不会因为具备 repository.read 而取得写入授权。

简化用法（已有授权对象，示例不创建仓库或凭据）：

```python
binding = NativePluginHost(store).bind(
    session, scope_id, plugin_id='git', configuration_revision=reviewed_revision,
    capabilities=['repository.read'],
)
page = binding.events(event_types=['skill.published'], after_sequence=cursor, limit=25)
# 根据事件准备待审核工作；读取事件本身不批准推送。
state = binding.state_get('cursor/skills')
binding.state_put(
    'cursor/skills', {'sequence': page['last_sequence']},
    expected_revision=state['revision'], reason='已处理本页事件元数据',
    operation_id=stable_operation_id,
)
```

已有 `plugin_runtime_state` 仍供旧内置同步器使用，未删除、重命名或盲目迁入新表。
新 SDK 状态不冒充这些旧游标的权威替代；后续迁移需要核对其消费者和恢复行为。
Git、Hermes、Trilium 的 manifest 和既有权限不因本阶段变化。

## Schema 与验收

Schema 36 增加 plugin_state_heads 和不可变 plugin_state_revisions，不修改核心
知识、原始证据或既有插件配置。35→36 验证既有配置 ID、修订、授权和完整性保留；
旧版模拟迁移夹具也同时覆盖新表。9 项专项覆盖配置/声明变化、权限撤回、能力上限、
固定身份、已发布导出、状态 CAS、幂等、重开、事务故障、插件/空间隔离、保守秘密拒绝、
元数据事件分页、任务隔离及贡献点。实际 HTTPS Git 流程继续回归。

## 尚未完成

Trilium 文件同步已增加[宿主代发和连接绑定凭据句柄](plugin-network-host.md)。
其他协议的通用宿主网络代理与秘密句柄、受限写命令注册、类型化任务调度、
持久订阅及游标提交协议、第三方插件进程/账户/文件/网络隔离、第三方 iframe UI
及完整安装来源/摘要/迁移注册尚未完成。现有专用 Git/Trilium 网络适配器仍各自管理
真实传输；不得把这套合作式 SDK 宣称为第三方代码隔离已完成。

MCP 网关已增加[原生上游与合成验证管线](mcp-gateway-native.md)；透明聚合、OAuth
和真实上游迁移仍为后续目标，CFMCP 和 Hermes 访问未调整。
本阶段只做本地实现、合成验收和候选包，不安装或切换线上服务。


## 规范身份与身份事件（Core65 开发源码）

`core('entity.resolve', {'entity_id': original_id})` 在当前授权快照内返回规范身份、
版本和路径，不改写原ID，不传递verified状态；仍需既有graph.sync能力与scope读取权限。
`entity.get`继续返回所请求物理ID，调用者可显式选择是否再读取规范对象。

`events(event_types=['entity.identity_changed'], ...)`同属graph.sync，增加
identity_transition元数据：原source_id、精确redirect_revision、state、target_id及
previous_target_id。它按outbox事件和不可变重定向历史精确关联，不返回原因、键或正文；
release事件保留原目标，插件据此重新核对两侧。缺失对应历史时拒绝读取/推进处理。
读取事件与解析身份不授予写入权限，不自动迁移插件状态。

内置Trilium工作器优先级队列已识别该事件，按当前身份分量及事件历史目标查找映射，
因此规范目标侧和release后旧目标侧也会被重新检查。映射处于身份复核暂停时，
工作器在远端observe前返回TRILIUM_IDENTITY_REVIEW_REQUIRED，不误报unchanged。
平台仍拒绝未经审查的插件状态参与实体合并；运行状态完整迁移与审核后恢复另行实现。
