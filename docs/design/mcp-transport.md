# 本机 MCP 传输

现有服务进程的 `/mcp` 提供 Streamable HTTP 的 JSON 响应模式；复用同一个 ToolService、凭据、scope 和核心事务。未创建任何新线上连接、令牌、应用或系统服务。

实现依据为官方 [传输规范](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)、[生命周期](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)和[工具规范](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)。选择不发 MCP-Session-Id 的无状态模式，不维护初始化会话记录；客户端仍应执行 initialize、notifications/initialized 再调用工具。Bearer 身份不依赖会话 ID，每次请求重新验证。

支持 initialize、ping、tools/list、tools/call。声明 tools 能力，不声明任务、提示词、资源订阅、采样或动态工具列表。版本协商支持 2025-11-25、2025-06-18、2025-03-26，未知 initialize 版本返回最高支持版本；非法/不支持的 HTTP MCP-Protocol-Version 拒绝。缺少该头时按兼容默认 2025-03-26 处理相同基础工具语义。POST 要求 Accept 同时包含 application/json 和 text/event-stream。通知返回空正文 202；通知不能执行写工具。响应及错误保留请求 ID；批量请求拒绝，解析错误与协议错误区别处理。

工具成功返回 content 文本 JSON；业务失败以 isError=true 和安全错误码返回，未知工具/方法及非法协议参数返回 JSON-RPC 错误。工具描述提供参数类型、必填项、身份和幂等约束；核心接口继续执行细节值校验。operation_id 才是写入重试身份，JSON-RPC id 只用于关联响应。

GET/DELETE 仍检查 Origin、Host 和认证，然后返回 405；不支持 SSE、会话删除或断线恢复。身份凭据来自本机私有配置，不是已实现 OAuth。仅监听回环地址，尚未适用于公网部署。

本轮 5 项真实本机 HTTP 专项测试覆盖初始化/通知/工具发现、MCP 读写/重复提交/纠错、无权限、非法 ID/版本/批次、解析错误、Accept、GET 认证及 Origin。复用测试夹具但没有重复执行继承的服务测试。未安装官方 SDK，尚未经过独立 SDK 客户端、Inspector 或真实 Agent 验证，因此不声称全协议兼容或 Hermes 已接入。

## Hermes 兼容缺口

只读核对仓库现有 MemoryProvider 插件：工具为 fact_store 和 fact_feedback；fact_store 包含 search/probe/related/reason/contradict、add/update/remove 以及实体管理。旧数据使用整数 fact_id/entity_id，检索有 category/min_trust 参数，写入触发旧版模型抽取与 Trilium 桥接。新核心是 UUID、不可变修订及独立 L3 采信，不能只改工具名字或用名字查找对象就声称兼容。

下一步适配必须明确旧 ID 到同源目标 ID 的解析、查询/实体关系召回、反馈/信任语义和安全删除映射，以及自动提取钩子。尚未实现的动作须明确拒绝；不能静默丢弃 min_trust、category 等条件，不能伪造 fact_id 或信任分。独立 MemoryProvider 适配器应复用现有 Agent 入口，不覆盖旧插件，也不能在生产双写。当前没有更改根目录旧插件、api_server.py 或旧同步脚本。

## 已补齐的身份桥梁

`legacy_resolve` 和 `note_targets` 已通过认证 MCP 暴露，详见[运行时旧身份解析](legacy-runtime-access.md)。它们只解析精确身份，不替代 fact_store 查询或反馈，Hermes 兼容缺口仍按上述列表追踪。
