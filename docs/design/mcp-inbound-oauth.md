# 客户端连接 Seraph 的 OAuth 授权

本阶段实现入站授权：Agent 客户端 → Seraph `/mcp`。复用已有本地平台账号和知识空间权限，默认关闭，不创建真实云端应用、认证提供商或替代连接。上游 MCP 的 OAuth 登录与刷新仍未实现，现有出站凭据引用继续独立使用。Hermes/原静态凭据监听不调整。

## 权限与授权流程

启用后提供 RFC 8414 授权服务器元数据、RFC 9728 受保护资源元数据、`/authorize`、`/token`、`/revoke` 和可选 `/register`。受保护资源严格绑定同一 HTTPS origin 的 `/mcp`，不接受其他 audience/resource，错误以 Bearer challenge 告知资源元数据位置和所需 scope。

仅支持 authorization_code + PKCE S256、refresh_token。公开客户端和 client_secret_basic/post 客户端都必须使用 PKCE；回调完整匹配已注册地址，仅 HTTP loopback IP 回调允许端口变化，换码时仍严格绑定本次授权使用的完整回调地址。禁止隐式流程和密码换令牌。

授权请求五分钟失效，授权码一分钟且仅用一次。登录复用原 WebAccounts，授权确认必须同时满足当前 Cookie 会话、同源、CSRF、当前计划摘要。外站导航先转本地确认页，再同源获取会话；保留原 SameSite=Strict Cookie，不要求每次为跳转重建账号。空间默认不勾选，写入/管理默认不勾选；拒绝、过期、计划变化和错误验证不会发令牌。

客户端名字与回调作为不受信任文本显示，不执行上游提供的 HTML。确认页仅调用本地接口，未导入第三方脚本。接收不到现有有效会话时才显示账号登录表单。

三种 scope：`mcp:read` 仅 read；`mcp:write` 允许 read/write/accept/work；`mcp:admin` 额外允许 maintenance/admin。它们是权限上限，仍与平台身份、既有空间授权、路由 ACL、主机开关和一次性写审批取交集；scope 不产生这些权限。受限管理员的只读令牌不能调用管理工具。嵌套请求上下文只能收窄，结束后恢复，不污染下一个普通请求或线程。

OAuth HTTP 使用独立受限 service 视图，保留原网关的受信任传输工厂及开关，复用同一数据库。公开 `/mcp` 只接受本 issuer 的 access token，不接受账号 Cookie、refresh token 或原静态 Agent token。入站 token 不向上游转发。原服务对象的静态凭据和动态验证器不变；代理的每次发送守卫还会重新核对当前令牌。

## 有效期、撤回与存储

access token 默认 900 秒，配置范围 60–3600 秒；refresh family 最长 90 天（可配置 1–90），始终固定从首次换码开始的绝对截止时间，刷新不能延期。刷新令牌每次轮换；验证通过后的旧刷新令牌重用撤回整个 family，授权码重用也撤回已发 family。撤回写入事务提交后再返回错误，不能因抛错回滚撤回。

账号密码重置/停用/修订、客户端停用/重新启用、账号空间移除和平台身份或读权限撤回会令旧授权失效。个人授权清单分页，允许当前账号撤回自己的授权。客户端管理使用原所有者身份和修订 CAS，已有公共回调配置重复注册复用原 client ID/名字，私密客户端不重复披露 secret，不另建替代对象。

账号数据库从版本 1 原子扩展到 2；知识 Schema 仍为 41。保存 issuer/resource/owner/workspace 和 schema 指纹，配置不一致拒绝启动，既有账号密码/会话/授权不改写。代码、access/refresh token 和 client secret 只存 SHA-256 摘要（都是高熵随机值）；PKCE verifier 不落盘。授权 state 仅私有短期请求保存，使用/过期后清除；过期无代码请求清理。授权审计只追加事件种类、客户端/账号/family ID 和时间，不记录令牌/参数/知识正文。没有改变账号 DB 文件权限要求或把它纳入知识导出。

平台锁 → OAuth DB 锁为统一顺序；WebAccounts 连接由独立可重入锁串行化。OAuth 启用的 HTTP 使用已有 16 并发上限服务器，普通网页原始查询仍由平台锁保护，工具写入复用自身事务，网络路由等待不整体持有该锁。已接收请求使用非 daemon 线程，server_close 等待其收尾后再关闭数据库。队列满返回 503，不无限创建线程。

## 配置与验收边界

`seraph-memory-web serve` 显式增加 `--enable-oauth --oauth-owner EXISTING_PRINCIPAL`，沿用已有 `--database --accounts --origin`。可配置 `--oauth-access-seconds`、`--oauth-refresh-days`。动态注册只有另加 `--oauth-registration` 才开放，默认不开放；代码层预注册必须传原 owner session。最多 100 个客户端、200 个同时有效待确认请求，完整分页核对现有客户端，不能用名称推断对象不存在。

入站网关代理还需要显式 `--enable-gateway-routing`，需要时指定已有 `--gateway-secrets` 引用映射，继续使用传输总预算和独立清理预算。该文件只供出站使用。此轮未启用任何真实选项，未修改系统配置或安装候选包。

本地验收覆盖真实 HTTP 登录会话与同意、资源/PKCE/回调约束、代码与刷新防重用、固定 90 天到期、账号重开与撤回、权限上限、原静态凭据隔离，以及 OAuth → 原生 TLS 上游的读调用和精确写审批。浏览器仅使用虚构数据核对页面默认选择；真实协议行为由独立 HTTP/TLS 测试验证。

仍待完成：上游 OAuth、客户端 URL 元数据（CIMD）、授权/客户端完整管理 UI、第三方插件代码隔离，以及真实客户端与线上迁移验收。本阶段不声称 CFMCP 已被替换或已兼容全部客户端。

规范依据：[MCP 2025-11-25 Authorization](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)、[RFC 9700](https://www.rfc-editor.org/rfc/rfc9700.html)。
