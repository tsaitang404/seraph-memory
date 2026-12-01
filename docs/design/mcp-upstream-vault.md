# 上游 OAuth 私有持久化与恢复

修订 58 增加原生宿主私有 UpstreamVault，完成协议组件的持久化实现。现阶段没有网页回调路由、服务启动参数或自动接线；不会读取真实凭据、替换原静态解析器、启动线上认证或注册新客户端。知识 Schema 41、账号 Schema 2 不变，新的独立凭据库使用自身格式版本 1。

## 数据与权限边界

宿主明确给出已存在的私密目录、文件和原平台所有者。目录要求本机所有者且不向组/其他用户开放；数据库要求原所有者、单硬链接、0600、无符号链接。格式绑定 workspace、owner 和 SQL 指纹。初始化先检查文件、实际本地文件系统、版本和格式，再配置日志模式和建表，不把其他 SQLite 文件解释为凭据库，也不改变误选知识库的 journal_mode。

SQLite 使用 FULL 同步、DELETE 日志和 secure_delete。这里保存可恢复的访问/刷新令牌，以及未完成授权所需 state/verifier；文件内容没有应用层加密，保护边界是本机服务账户与文件权限。不能将此文件放入知识导出、Trilium、普通配置同步、日志或版本库。删除/覆盖不声称能清除历史磁盘副本；备份也必须按秘密材料管理。

对外状态仅包含已有引用、绑定、修订、状态、有效期、scope 和操作元数据，不返回令牌、verifier、state 或 client secret。授权发起结果中的 URL 包含防 CSRF state，仅交给已认证的所有者用于登录，不记录完整 URL。所有者身份与现有平台身份绑定；原生解析器不借代理调用者的只读 scope 执行管理员知识操作。

凭据以原 secret:// 引用为唯一键。一个引用只对应同一 resource/issuer/client ID/认证方式/token endpoint；已有记录只能在预期修订和原绑定下更新，不能借新名字或重复记录掩盖冲突。reserve 只建立本地等待授权记录，install 只接收已验证的新 grant，不创建云端应用。

## 原锁与刷新事务

每个引用有永久 UUID 文件锁，复用 GatewayExecutors 的实际文件系统、host、数据库 inode、目录 inode、锁文件 inode 和 nonce 摘要校验。私有锁不按请求完成删除，不因超时、PID 消失、文件缺失或替换而重建。回收只尝试取得该确切原锁；持有者尚在时返回原执行者仍活跃，不能以等待时间授权回收。

网关核心执行锁和私有凭据锁可同时通过原生 spawn 描述符传给 OAuth 网络 worker。worker 持有同一 open-file-description，不是重新打开相同路径；父退出后仍须等实际锁释放。原有单描述符调用保持兼容。

解析器取得私有锁后重新读取当前记录；有效令牌直接返回，接近到期才刷新。持锁期间没有长时间 SQLite 事务。发送前短事务持久写入 pending attempt，并把凭据改成 refreshing、增加修订；事务提交后才放行网络。完整且合法的响应、实时所有权/发送守卫和绑定检查通过后，在同一事务写入新令牌与 succeeded 回执。

两个连接/两个进程会串行取得该原锁，后一个使用新代令牌，不重放旧刷新值。旧访问令牌的迟到 401 不能否定新代令牌。清理不能刷新；原入站/出站权限、工具审批和业务不重试规则不变。

失败后只写 uncertain 或 reauth_required。若落盘本身失败而保留 pending，后续解析也不能自动重试。恢复须由原所有者取得空闲原锁、重新校验计划摘要与修订，再把 unfinished 改为 uncertain；不会宣称远端未发送或执行失败。即使测试能看到没有请求到达，恢复规则也不把这种观测冒充通用证明。新授权不能覆盖尚未恢复的 pending。

## 授权等待与换码

begin_authorization 保存回调、scope、state/verifier、五分钟有效期、原凭据修订与元数据摘要。相同有效等待流程返回原 pending ID 和 URL，不重复建一套；不同流程发生冲突时必须明确取消或等待到期。取消和拒绝清理等待秘密，保留已有可用 grant，不作远端撤销或永久删除的声明。

重启后可从同一私有库恢复 pending，由相同客户端与元数据完成换码。发送前持久写入 exchanging 与 authorizing；worker 也持有原私有锁。新 grant 与 succeeded 状态在同一事务提交，随后清除 state/verifier。换码超时、保存失败或崩溃同样进入隔离/人工恢复，不能重放回调 code。

等待期间若已有凭据修订改变，旧计划会拒绝提交；所有者可明确取消并重新核对。这里优先保护并发变更，不静默覆盖另一操作。网页接线的账号会话/同源/CSRF 验证见下文；运行时启用仍待完成。

## 证据与后续门槛

本地合成测试覆盖两连接与两进程单次刷新、请求前 durable marker 可见、网络期间可读取状态、发送前与轮换后进程崩溃、换码崩溃、成功提交失败、原锁缺失不重建、双原锁 inode/OFD 继承、重启、CAS、所有者/文件权限、误选数据库、取消/拒绝/过期及回调不重放。独立合成 AS 额外验证重启后 PKCE 和资源，再执行持久化刷新、MCP 调用及重开读取。

仍待完成授权后的网关路由显式激活、完整状态和审计界面、真实供应商互操作、私有库备份/迁移流程及线上验收。文件/主机身份发生变化时当前实现拒绝自动恢复；没有为跨主机/NFS/多副本提供分布式锁。第三方插件隔离仍是单独门槛。不得将本轮本地合成成功等同为正式迁移完成。

## 本地网页授权接线（显式选择启用）

新增原生 `UpstreamWeb`，仅由受信任启动代码显式注入 `website(..., upstream_authorization=broker)`；必须复用同一 service、账号库和精确 HTTPS origin。映射键为已有空间和 upstream ID，值为已准备元数据的既有客户端及请求 scope。默认不启用；没有动态注册、客户端创建或密钥输入表单。默认网站仅报告未启用，不创建私有库。

查看只读；开始前显示现有端点、客户端、回调、权限、凭据修订及当前平台注册的全部共享引用，并绑定计划摘要。只允许实际 vault 所有者的有效 Cookie 会话；账号空间上限、Core 权限和插件修订均再次校验。POST 同源且要求 CSRF。等待流程额外绑定原会话摘要、账号修订和连接快照；另一浏览器不能继续换码。会话失效后，当前有效所有者可明确取消旧等待，保留原 grant。

`upstream_web.sql` 为私有库独立可选扩展，保持既有 vault schema 1 定义不变。回调 GET 只提供静态页，无换码动作；页面先移除地址栏参数，再通过同源 Cookie 获取 CSRF 并 POST 回调。后端拒绝额外字段，页面不显示上游错误详情、code 或 state。成功回调仍只保存授权，不修改网关配置或激活解析器；刷新/换码不会重放旧回调。

本地验证包含虚构 HTTPS 上游、真实 HTTP Cookie/CSRF 路径、重复回调、另一会话、配置变化、重新构造 broker 和前端导航失效。生产启用前仍须完成凭据代数变更后的工具重新审核、反向代理回调查询日志脱敏、真实供应商互操作及部署验收；这些尚未完成。本段不表示 0.3.0-58 已包含网页接线。


### 显式启动参数

`seraph-memory-web serve` 同时提供 `--upstream-oauth-config`、`--upstream-oauth-vault` 和 `--upstream-oauth-owner` 才启用本地上游授权网页。所有者必须是已有 workspace 管理员。配置文件必须是当前用户或 root 所有的私有普通文件，不能是符号链接/硬链接，不超过 64 KiB；父目录不能由其他用户写入。参数不完整、回调不是精确 HTTPS origin、已有连接不匹配时拒绝启动，不创建替代客户端或连接。授权库目录复用既有 0700 目录；文件按原 vault 规则检查/初始化。

配置格式示例（全部是虚构标识，不能直接用于线上）：

```json
{
  "format": "seraph-upstream-web/1",
  "providers": [{
    "scope_id": "existing-space-id",
    "upstream_id": "existing-upstream-id",
    "resource": "https://notes.example/mcp",
    "issuer": "https://login.example",
    "client_id": "existing-client-id",
    "client_auth": "none",
    "requested_scopes": ["notes.read"],
    "approved_origins": [],
    "metadata": {
      "issuer": "https://login.example",
      "authorization_endpoint": "https://login.example/authorize",
      "token_endpoint": "https://login.example/token",
      "code_challenge_methods_supported": ["S256"],
      "response_types_supported": ["code"],
      "token_endpoint_auth_methods_supported": ["none"]
    }
  }]
}
```

最多 50 条映射，空间/upstream 不能重复；端点必须与已有 bearer 网关连接精确一致。同一私有凭据引用的多条映射必须具有相同客户端、元数据、scope 和客户端秘密引用。元数据由管理员预先核对并提供，启动和查看不联网发现。confidential client 使用 `client_secret_basic` 或 `client_secret_post` 并给出 `client_secret_ref`，通过既有 `--gateway-secrets` 映射延迟读取；配置禁止明文 `client_secret` 等额外字段。这里没有更改既有 static resolver，保存授权仍不激活网关 OAuth 路由。

本地浏览器已检查已有连接列表、审核弹窗及取消等待的二次确认；HTTP/虚构 TLS 测试负责实际授权协议。浏览器示例没有提交真实授权，也不代表真实供应商验收。

## 授权身份与请求期间保护（修订 60）

私有库升级到 `user_version=2`；知识库仍为 schema 41，独立账号库仍为 2。保持原 `upstream_vault.sql` 的格式指纹、数据库文件 inode、owner/workspace 与每个引用的原执行锁，额外加载 `upstream_grants.sql`。扩展格式指纹单独校验；版本 2 缺少身份表时拒绝启动，不自动重建身份。旧版本有刷新/换码未完成时，先由原版本完成或按原锁恢复，再升级。禁止多个版本并行使用私有库；旧版本重新打开会因版本号拒绝，缺少 grant-aware SQL 函数的旧连接也无法再修改凭据，但旧只读进程仍须通过停服升级退出。

每次新安装或成功重新授权，在保存令牌的同一事务写入随机 `grant_id` 和不可修改的身份历史。正常刷新、取消等待、上游拒绝和保守恢复不生成新身份。标识不是令牌摘要，不包含凭据。旧版已有 grant 不在打开库时自动绑定；原所有者先通过 `grant_adoption_preview` 核对原修订和锁摘要，再用计划摘要提交 `grant_adoption_apply`。这只补身份，不更新凭据、创建客户端或激活路由。只允许已有 ready 记录，已有身份不重复补建。

`vault.resolver(..., expected_grant=reviewed_id)` 对缓存令牌和刷新入口都核对所审核的身份。重新授权后，即使 token 字符串相同也拒绝旧绑定；旧身份的迟到 401 不能使新身份失效。省略 `expected_grant` 的旧底层接口仅保留兼容，不能作为未来路由激活时的审核绑定。

原生 MCP transport 在取得令牌后、网络发送前进入 `request_guard`：重新核对身份、当前令牌、绑定和 ready 状态，持有确切原私有锁直到请求返回/失败，并让网络 worker 同时继承原核心锁和原私有锁描述符。清理同样受保护，不刷新。取令牌与发送之间发生变化时直接拒绝，无自动回退或业务重试。发送期间不能在本机切换这份 grant；父进程退出后的 worker 原锁持有规则继续适用。

本地测试覆盖稳定刷新/重启、新授权失效、相同 token 的新身份、取消不改变身份、旧库原位打开及显式补身份、旧连接写入阻断、缺失扩展拒绝、身份历史不可修改、真实虚构 TLS MCP 与网络调用期间原私有锁持有。

这一步仍未激活生产路由。Core 路由审核还需显式绑定这个身份并使所有共享引用的旧工具发现/审批失效，同时实现两库之间的保守激活状态机。现有静态 resolver 和 Hermes 配置保持原状。私有格式 2 不能直接交给 59 及更旧版本回滚使用；正式升级前必须核实停服、完整数据恢复和原身份校验流程，本轮仅本地打包与合成验收。

## Core 激活与工具审批绑定（修订 61）

Core 知识库升级到 schema 42，私有授权库仍为格式 2，账号库仍为 2。迁移仅增加不可修改的 `gateway_authorization_bindings`，不会自动激活连接、重建 grant 或扩充权限。原有 schema 41 数据通过版本化事务升级；失败时新表和版本号一并回滚。不支持混跑不同 Core 版本，旧版本不能直接打开 schema 42。

新增所有者工具 `gateway_oauth_activation_preview` 与 `gateway_oauth_activation_apply`。宿主必须显式配置既有 provider 和私有库，原 vault 所有者必须仍是平台管理员，并具备所有共享引用空间的写入权限；Agent 凭据的空间和权限上限同时适用，包括旧式无显式权限列表的凭据。查看计划不联网、不写库。计划绑定 grant 身份、客户端绑定摘要、原私有锁摘要、完整共享引用集合、所有连接/插件/路由修订和未完成操作。不能凭一次授权成功自动切换，也不创建替代连接。

提交时先取得原私有锁并读取 ready grant，再执行**一个 Core 事务**：所有既有共享引用的 upstream 修订同时加一，配置和原 owner 保持原样，分别写入身份绑定。旧工具发现、路由和精确单次审批仍保留历史，但因 upstream 修订变化而失效；必须重新发现、核对工具并显式审核策略和写调用目的。共享引用涉及另一资源、另一 owner、凭据范围外的空间、冻结空间或未完成调用/队列任务时拒绝提交。任何 Core 写入失败会回滚全部受影响的 head、绑定和幂等回执。

此流程不需要跨库两阶段提交：激活只读私有库，持有原私有锁期间只提交 Core 写入；令牌没有复制到 Core。之后若 grant、原锁、配置或当前绑定改变，调用拒绝执行。相同 operation ID 的提交返回原回执，不重建修订；重新请求相同已激活 grant 不产生无意义版本。收窄 Agent 凭据空间后不能借旧 operation ID 读取范围外的回执。

原生 transport 接收宿主从 Core 取得的不可修改绑定。`ActivatedResolver` 用该绑定选择已准备客户端并固定 grant 身份；每次取得令牌和发送前均重查绑定。已绑定过的引用或连接发生配置变更后，不能因为缺少当前绑定或新宿主配置而退回静态令牌。没有绑定能力的宿主拒绝调用。普通、从未激活的静态引用沿用原显式静态解析器；不读取其他凭据来源。

网页服务、原生 Agent API 和插件宿主均支持相同的 `--upstream-oauth-config`、`--upstream-oauth-vault`、`--upstream-oauth-owner` 参数。启动只准备宿主，不激活引用或启用原本关闭的网络/路由开关。插件宿主必须以原 vault owner 运行；对应的 `--enable-gateway-network` 和 Agent API 的 `--enable-gateway-routing` 仍单独控制网络执行。网页授权面板目前仍只保存授权，激活经上述所有者工具进行；面板内专用激活审核入口尚待补齐。

本地合成验收覆盖完整链路：正式网页启动入口完成授权，经过 Cookie/CSRF 的工具接口审核并激活；正式插件宿主入口重新发现工具；正式 Agent API 入口在策略审核前拒绝、审核后通过动态 grant 调用虚构 TLS MCP。专项测试同时验证旧写审批在激活后不可用、正常刷新保留新审批、新授权必须再次激活、共享引用全事务回滚、凭据范围限制与幂等重放范围限制。没有调用真实供应商、改线上服务或改 Hermes 权限。

仍待补齐网页专用激活审核/状态入口、明确停用/恢复策略、真实供应商兼容、回调访问日志脱敏，以及新 Core/私有库格式下的正式备份恢复和部署验收。本地通过不等于已完成 CF Portal 替换或线上切换。
