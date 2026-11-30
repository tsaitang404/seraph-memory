# 原生 MCP 网关：上游与验证管线

本阶段实现详细设计第 12 节的持久化上游、原生发现和指定只读工具验收。
新增的 gateway 是代码包内置插件，默认关闭；未创建云端插件、OAuth 客户端、
令牌、应用或替代连接，未迁移现有 CFMCP 或修改 Hermes 入口。

## 核心归属与配置

Gateway 独立于记忆核心 MCP：使用同一平台身份、scope、事务、队列和插件审核。
manifest 声明 upstreams.read、upstreams.configure、tools.verify，默认均未授予。
Git、Hermes、Trilium 的 manifest 与原授权不变。插件 config 是空对象，实际连接
进入独立的 scoped registry，禁止把 endpoint 或凭据值塞进启用设置。

上游配置保存稳定 upstream_id、显示名、确切 endpoint、streamable-http、
none/bearer、已有 credential_ref 和管理员确认无副作用的 verification_tool。
owner 固定；修订、操作者、原因和操作 ID 留不可变历史。配置保存不发请求。
按规范化 endpoint + auth + credential_ref 检查本 scope 所有现有行，不只看首屏；
改显示名、一次认证失败或未发现工具均不会创建替代上游。只读配置/任务历史可分页。

这里只判断已有凭据引用身份，不解析令牌来猜测云端账户；真实迁移前仍需按用户
规则核对现有服务、账户和全部引用。代码和本地虚构配置不是创建真实云资源的授权。

## 实际请求流程

1. 管理员显式排队 discovery，固定 owner、scope、上游修订、插件修订和输入摘要。
2. 原生 worker 在租约、可信账本和 SDK 能力检查后初始化上游；网络不持有数据库事务。
3. 完整读取 tools/list 分页，重复游标、重复名字、超过边界或中途目录变更均丢弃
   整份部分结果。成功后事务提交不可变工具目录、服务元数据、协议版本和观察时间。
4. 状态进入 tools_loaded，仍不是 call_verified。只有管理员再明确排队已配置的
   verification_tool，且本次重新发现的目录摘要一致，才调用该工具。
5. 成功业务结果只保存摘要，不保存工具输出。isError、协议错误、认证错误和传输
   错误分别记录安全代码，不能用健康页或队列 succeeded 代替原生验证回执。

verification_tool 的“无副作用”来自管理员对具体工具的审核，不能由上游 annotation
自证。验收参数只接受有界、非秘密合成 JSON；这是连接验证，不是任意业务调用通道。
本阶段不自动调用其它工具。工具名按 scope + 稳定上游 ID + 原名字生成不超过
128 字符的 gw_ 命名空间（长短名称都带摘要，拒绝映射碰撞），显示名变化不改变映射；目前仅导出描述，尚未开放透明路由。

源状态区分 configured_not_checked、tools_loaded、call_verified 和 plugin_disabled；
401/403、HTTP、RPC、目录及工具业务错误在请求中分别可见。观察和验证均是历史
时间点，不保证当前连接仍可用；没有单独推断 OAuth 身份或上游账户权限。

## 传输子集与认证分离

依据官方 [Streamable HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)
和 [Tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) 接口实现：
支持 initialize、initialized、tools/list 和指定 tools/call；POST 同时声明 JSON 与
SSE，支持有界 POST SSE 通知及对应响应。协议版本协商后发送版本头，会话 ID 仅在
内存并限定于这个客户端的相同 endpoint，不记录到数据库、队列或日志。

入站平台 bearer 不传给上游；宿主只从显式 gateway secret map 解析已有出站引用，
不回退到 Trilium、Git、模型或环境凭据。TLS 使用系统信任根，只有显式环回可用 HTTP；
关闭代理继承和重定向。HTTP/RPC 错误正文不透传，拒绝原样或 JSON 转义秘密回显。

50 页/1000 工具/约 1 MB 完整目录、2 MiB 单次响应、最多 256 SSE 事件和有界参数。
15 秒为 socket 等待超时，尚无强制传输总时限。不自动重试或重放调用；会话 404
清除当前客户端状态并要求显式重新开始，不把失联当取消或证明工具没有执行。

未实现 OAuth 授权发现/refresh/audience/resource 校验、旧 HTTP+SSE、GET 长连接、
恢复重放、服务器发起请求以及主动 DELETE 会话清理，不能宣称完整 MCP 协议兼容。
真正 OAuth 上游和透明门户迁移仍需后续单独实现与授权，现有 Portal/Hermes 保留。

## Agent 工具与 worker

- gateway_upstream_get/list/configure/history：复用、维护与回读既有 scoped registry。
- gateway_discovery_request：排队一次完整工具发现，不做业务调用。
- gateway_verification_request：按确切修订和原生发现排队指定只读合成工具验收。
- gateway_request_status/list：本人任务与原生回执；原始 queue.result 不作为证明或回显。
- gateway_tool_list：分页输出不受信任的命名空间工具描述，call_routing_enabled 为 false。

原生 worker 额外要求 --enable-gateway-network，出站凭据文件通过 --gateway-secrets
显式提供。未打开 flag 时任务不出网；公开 none 上游无需伪造凭据文件。
原 --trilium-secrets 参数现在可选，既有服务参数及凭据引用继续有效。

## 本地验收与当前范围

15 项专项以实际 TLS MCP 上游验证 JSON、POST SSE、会话/版本头、全分页、命名空间、
配置去重及分页、401/协议/业务错误区分、变更前后校验、伪造任务、普通任务伪造成功、
数据库事务回滚、重开、历史、Schema 36→37 和独立入站 MCP 认证/出站凭据。
迁移只添加 gateway 表，未自动启用原先未配置的插件，也未改旧插件权限。

当前仍缺透明 tools/list/call 聚合路由、业务调用逐工具授权/确认/审计、独立上游
停用、UI、OAuth、共享会话池与清理、预算限速、硬总时限、第三方运行隔离及真实
CFMCP 迁移。整体原型目标保持，不以此管线完成标记整个门户或平台已上线。


后续阶段已增加[透明聚合、路由与逐次写审批](mcp-gateway-routing.md)。以上 0.3.0-45
阶段的 false 路由标记现改为未知（registry 无法决定某个服务进程的开关），另明确
routing_requires_host_and_policy；实际可用性以当前认证的 MCP 聚合目录与实时授权为准。
OAuth、管理界面、会话清理与真实迁移仍未完成，CFMCP/Hermes 访问路径未调整。

## 后续传输生命周期

[上游总预算与会话生命周期](mcp-gateway-transport-lifecycle.md) 已补齐可终止的网络交换、
原锁描述符传递、独立 DELETE 预算及清理回执。OAuth 和真实线上切换仍未完成。
