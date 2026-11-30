# 上游 OAuth 协议与受控传输

修订 57 提供独立的原生上游 OAuth 协议组件，并把受控凭据解析接口接入现有 MCP client。当前没有 CLI/网页开关来自动启用它，没有真实凭据仓库或登录回调路由。它不等于已经完成上游 OAuth 产品接入，也未改变现有静态 Bearer/无认证配置。

## 发现与信任

`discover_resource` 可以先对选定 HTTPS MCP 地址作无凭据 GET 探测，仅接收响应状态和有界 WWW-Authenticate，不读取业务正文。采用 Bearer challenge 中的 resource_metadata 和 scope；没有元数据地址时，按带资源路径、根路径的顺序寻找 protected-resource 元数据。若调用方已有本次挑战，可直接传入，避免重复探测。

元数据必须绑定所选完整资源 URI，列出最多十个不同 issuer。这里只返回列表，由调用方明确选择 issuer，不自动连接所有候选。授权服务器发现支持 RFC 8414 路径插入、OIDC 路径插入与 OIDC 路径追加的顺序；只有 404/405 会继续下一个位置，缺失页为 HTML 时也能正确处理。不同位置共用一个总截止时间；有效 HTTP 200 下的坏 JSON、错误 issuer、PKCE/认证方式不匹配不会被另一个位置掩盖。

只接受严格 HTTPS、无凭据/查询/片段/路径遍历的元数据与端点地址。默认只允许已选 issuer 的 origin；跨 origin 的 token/authorization endpoint 或 resource metadata 地址必须由原生宿主先明确加入审核范围。既有网关端点仍由原配置管理，此组件不扩大其配置。发现不带客户端秘密或业务访问令牌，不跟随重定向，也不继承代理。

这些流程依据 [MCP Authorization 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization) 和 [RFC 8414](https://www.rfc-editor.org/rfc/rfc8414.html) 的元数据发现、已有客户端优先、资源参数和 PKCE 要求。此实现采用严格 URL 子集，尚未做真实供应商兼容验收。

## 已有客户端授权与刷新

使用明确给定的原 client ID，支持 none、client_secret_basic、client_secret_post。私密客户端凭据从宿主现有解析器取得，不写入公开配置、URL、argv 或日志。没有 DCR 调用、备用应用创建或一次失败后的新建逻辑；缺少既有客户端时须交由后续管理流程解决。

授权 URL 包含 S256 PKCE、随机 state、原注册回调和精确 resource。待授权对象五分钟有效，绑定原客户端实例及 token endpoint。换码前验证 state 和 issuer；已尝试的 code 不重放，授权拒绝也消耗待授权状态。代码和刷新请求都携带相同资源；不接受响应额外授予的 scope。令牌响应要求合法 Bearer、有限正 expires_in、可用刷新值；以请求前时刻估算到期，避免慢正文延长寿命。未知扩展不投射进公开结果。

令牌对象与待授权对象隐藏 repr。令牌绑定 resource、issuer、client ID、客户端认证方式和 token endpoint；不能拿到另一资源、引用或客户端刷新。显式重新发现失败后，旧授权上下文不能继续被当作已验证状态。

## 网关解析器与不重放

宿主构造 `UpstreamOAuthSession`，必须明确提供 record_attempt、record_success、record_failure 三个钩子和已有 secret:// 引用。普通静态解析函数保持原签名与行为。原生 aware 解析器额外接收 MCP 的同一 monotonic 截止时间、实时发送守卫及原执行锁描述符。刷新也运行在受控网络 worker 中，并持有同一原锁描述符；不另建执行锁或以父 PID 消失推断网络已结束。

同一会话并发解析只进行一次刷新。刷新放行前先调用宿主 attempt 钩子；只有完整、合法响应且 success 钩子完成后才发布新访问令牌。超时、坏响应、权限撤回、响应丢失或保存失败使会话进入 uncertain/reauth_required，不能重放旧刷新值。并发旧访问令牌的迟到 401 不会否定已更新的令牌。

缓存令牌收到 MCP 401 后仅失效对应缓存，不自动刷新并重试业务调用。新授权需走明确流程，原工具审批、attempt/回执及未知结果保护不变。DELETE 清理只用当前仍有效的令牌，不能启动刷新；其等待沿用独立清理预算。

OAuth 网络交换复用已有 spawn 准入、总超时、父死亡终止与退出核实机制。单个 JSON 响应限 64 KiB；错误只传递已知种类，不传递正文、description、重定向头、凭据值或 traceback。此 worker 是受信任原生网络代码，不是任意第三方插件隔离。

## 本地验收与后续门槛

合成 TLS 验收覆盖资源挑战、各发现位置、真实换码与刷新、并发单次刷新、轮换不重用、总预算不随 fallback 重置、原锁传递、错误状态/issuer/resource、scope 扩大、无效 JSON、TLS 信任、坏响应/超时/保存失败、真实 OAuth → MCP 调用以及会话清理禁止刷新。全部假客户端/证书和临时服务仅在本地，不创建外部 OAuth 对象、不使用真实记忆。

仍须实现：宿主私有凭据库、持久化 pending/code/refresh 状态、事务 CAS、跨进程刷新锁、崩溃对账与回收、重启后恢复、所有者回调/审核界面、现有引用与凭据映射的显式接线、真实供应商互操作，以及实际部署与调用验收。本轮钩子的测试实现仅留在内存，不能冒充持久化证据；在这些门槛完成前，不开放自动上线。

当前精确资源等于 MCP 端点；不同 canonical resource ID 的映射、带预置查询的授权端点、CIMD 和动态注册尚不支持。若未来需要新增云端客户端，仍须先核对完整既有对象与引用并获得单独授权，不能用协议失败当作不存在的证据。原 Hermes、CFMCP、入站账号/OAuth 和权限均未修改。
