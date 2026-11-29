# Trilium 条件写入内核（未部署）

本轮只读访问 soul 已配置的 ETAPI /app-info，认证材料仅留在远端进程
内存，不输出或复制；确认 appVersion 0.107.0、dbVersion 242、syncVersion
41，构建 d83d7151f1c6d4292be88d8d34008f409b252f7f，buildDate
2026-11-08T21:50:21Z。未改动笔记、令牌、配置或服务。

核对该构建的官方源码，而非仅使用 main 分支文档：

- [后端脚本 API](https://github.com/TriliumNext/Trilium/blob/d83d7151f1c6d4292be88d8d34008f409b252f7f/packages/trilium-core/src/services/backend_script_api.ts)
- [同步事务实现](https://github.com/TriliumNext/Trilium/blob/d83d7151f1c6d4292be88d8d34008f409b252f7f/packages/trilium-core/src/services/sql/sql.ts)
- [原生正文更新](https://github.com/TriliumNext/Trilium/blob/d83d7151f1c6d4292be88d8d34008f409b252f7f/packages/trilium-core/src/becca/entities/bnote.ts)

存在同步 api.transactional 和同步 BNote.setContent，可在不插入 await
的一个事务内检查当前正文和 blobId，再通过原生 API 更新，保留 Becca
与同步事件机制。源码存在这些方法不等于已验证实际部署实例的事务行为。

`integrations/trilium/conditional-note.mjs` 为未激活的内核工厂，不创建
HTTP 路由、代码笔记或令牌。工厂要求宿主提供 authenticate/authorize
实现及显式允许的 noteId 列表；认证返回 true 后才检查笔记。没有默认
口令或允许所有人的分支。未实现真实 ETAPI 凭据验证适配器，不能直接
把本模块粘贴成未认证的公开 Custom Request Handler。

runtimeVerified 默认 false；即便版本匹配也禁止写。只有可信宿主在
真实运行时验证后启用，且构建匹配，才可 compare_replace；请求参数
不能开启此能力。拒绝非 HTML 文本、受保护/虚拟/系统笔记、未知 noteId
和额外字段。期望完整原文与 blobId 都要匹配，避免只依赖时间戳或旧哈希。
单次期望/目标正文总计最多 1 MiB，外层 HTTP 仍须设置独立的请求限制。

目标正文已是当前正文时返回 already_current，因此写成功丢响应可通过
状态回读恢复。它证明目标状态一致，不证明某 operation_id 只运行一次；
内核没有持久操作账本。平台侧后续必须持久化写入意图、目标摘要与基线，
不能把这一状态回放描述成 exactly-once 调用。

八项 Node 单元测试用合成宿主验证默认关闭、一次写入及重放、人工并发
修改保留、正文与版本双校验、先认证后读取、范围/类型/版本限制、宿主
事务回滚、异步 writer 拒绝。模拟事务不是实际 Trilium 证明。后续另已
通过[本机原生 Core 组件验证](trilium-installed-core-validation.md)的事务、
缓存回滚、附件及新进程读取。完整服务器/脚本加载、实际编辑器、同步
消息、原有认证、发布前资产复用盘点与最终授权均未完成。当前远端 CAS 能力仍视为未验证，合并计划器的自动
推送继续阻断。

本地新增 `http-handler.mjs` 请求适配器，不注册路由或开启监听。宿主须在
JSON body parser 之前挂载，并自行负责 TLS、路由和超时；适配器先认证再
读取正文，限制原始请求 2 MiB（含 JSON 转义开销），拒绝 Origin、压缩正文、
非 JSON、无效 UTF-8、嵌套值及重复键（包括转义后的同名键），响应禁用缓存。
实际回环 HTTP 测试覆盖这些主要请求路径，仍不是 Trilium 服务器路由验证。
现有 ETAPI 哈希适配器及原生撤销已通过独立测试，未新增或读取生产令牌。

新增 `observe` 动作，只接受 action/note_id，经相同认证、目标白名单、
类型/保护检查和固定构建检查，在同步事务中一起读取 content/blob_id。
只读动作不依赖写入开关，capabilities 的 atomic_observe 表示当前构建
支持该动作，不是线上部署证明。正文最多 1 MiB，超过明确拒绝。
经本机原生路由验证读取不新增 entity_changes；不再依赖分开 GET 元数据
和正文来构造一致观察。远端连接器仍未接入，不宣称已有线上观察证明。
