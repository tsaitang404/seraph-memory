# Seraph 实例渠道凭据（本地实现与验收边界）

本实现仅为本地代码与合成测试。没有登记或启动 Magpie Library、没有修改线上凭据、服务、Hermes 配置或任何生产授权。Magpie 渠道始终拒绝认证；管理页生成的 Library 模板 `enabled=false`、`agents=[]`、`hidden=true`、`hub=direct`，仅供隔离审查，不能作为启用许可。

## 实际身份模型

管理员在浏览器的「接入凭据」页为**已登记且处于 active 的实例**签发单独的 `hermes` 渠道身份，或生成保持禁用的 `magpie` 渠道记录。普通客户端统一走 Magpie；管理页不签发普通客户端直连凭据。来自早期本地原型的 `direct` 记录仅支持查看和撤销。每实例每渠道最多一份未撤销的凭据。凭据随机生成，数据库只存 SHA-256 摘要，响应只在首次签发或轮换成功时携带明文。相同 `operation_id` 重放返回脱敏回执，不再交付明文；结果不明时管理员应先查列表，再明确轮换，不能自动重试。旧凭据在轮换事务中原子撤销。凭据引用 `secret://seraph/<credential-id>` 是客户端本地私密文件中的引用，不是令牌，也不是 Magpie 上游 Authorization 值。

服务端由 Bearer 摘要查找 `instance_id`、`principal_id`、`channel`、单个 `scope_id`、到期和撤销状态，并在每次使用时重新检查实例 active、主体读授权和有限权限。只暴露 `memory_capabilities` 和显式 L3 的 `memory_search`；管理接口要求网页登录管理员、当前 scope 和 CSRF。所有请求里的 `instance_id`、`principal_id`、项目、producer 和 forwarded caller 标签均不参与认证，工具参数伪造身份被拒绝。`credential_binding` 是服务端解析的入口身份元数据，`final_caller_verified=false`：它不证明 Magpie 背后的实际调用人。项目参数当前没有授权语义，也不能扩大 scope。

## Hermes 插件的可回滚选择

原有插件配置保持可用。需要切换时，在**目标 Hermes profile** 的显式私密 `credential_file` 内存放专属 `secret://seraph/<id>` → 一次性交付的 token（文件由管理员保管，不能写入公开配置或提交）；配置继续指向原来的 Seraph 直连 `endpoint`，并设 `credential_ref` 为该引用、`instance_id` 为精确已登记 ID、`channel: hermes`、`read_only_l3: true`、`archive_sessions: false`。受管模式只呈现两个只读工具；注册和每次调用都会比对服务端返回的 ID、实例、渠道、scope、主体、read/L3 元数据。引用不匹配、撤销、过期或授权改变均停止调用并清空可见工具缓存。受管模式不得携带会话归档、文件桥、旧实例工具或上下文预取。恢复原有运行方式时回滚配置和私密文件引用到先前值；本任务没有实际执行切换。此模式不会执行 L1/L2 存档，生产迁移前需单独规划这些能力。

## Magpie 待验证条件

本地 Magpie CLI 帮助列出 `gateway-key mcp <id> [all|none|<server>|<server>/<tool> ...]` 和 `gateway-key key-group`。这些命令表明存在 Key 级显式 MCP 工具名单以及可共享设置的 Key 组；CLI 帮助不构成目标 Gateway 的实测隔离证据。生产入口的独占性仍待验收，Magpie 保持关闭。同权目标采用独立渠道凭据，同一 Seraph 主体在同一 scope 内按同一策略授权，包括明确授予的写操作，并保留渠道审计。原型 `2f707ba` 基于 `8bc8b6f`，用隔离夹具中的普通凭据验证同权，不依赖运营统计工具。接入前仍需验证生产可达性和最终调用方身份，完成实例渠道写入及持久调用审计。共享固定 Bearer 不能证明最终调用方身份。

## 本地回滚与证据

数据库迁移 `migration_v103.sql` 只新增实例渠道凭据及脱敏操作事件表；升级前应按现有数据库备份流程备份。生产数据库不应直接降级版本；如需要恢复，应从升级前备份还原。合成 v102 数据库升级测试验证旧实例保留、外键检查及迁移摘要拒绝篡改。新签发只读身份可以在管理页撤销；不影响旧式静态 Credential 认证。单元及 HTTP 集成测试的具体命令、通过数和局限应以本卡交接记录为准。
