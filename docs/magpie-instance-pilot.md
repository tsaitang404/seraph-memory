# Seraph 方案二 · 独立 Magpie 实例只读试点

本地任务 `t_d1a2b570`，2027-01-01。基线 `eb7ac8c`（实例凭据和 MCP 统计的本地集成）。参考 `76ceac6` 的原版 Magpie 运行报告、`2f707ba` 的双渠道原型和 `0ea03f8` 的接入原卡证据。试点用合成数据和临时凭据，范围为 `memory_capabilities` 和 L3 `memory_search`。

## 结构和原生配置缺口

```text
A 持有入口 Bearer A → Caddy /pilot/a/mcp → Unix socket A
    → A 网络命名空间内的守卫、原版 Magpie A、Seraph MCP A
    → Seraph 实例渠道凭据 A → A 的主体和 scope
B 持有入口 Bearer B → Caddy /pilot/b/mcp → Unix socket B
    → B 网络命名空间内的守卫、原版 Magpie B、Seraph MCP B
    → Seraph 实例渠道凭据 B → B 的主体和 scope
```

每个 Magpie 进程用独立 HOME/XDG 状态、单个本地 Library 项、单个配置了显式 MCP allowlist 的内部 Gateway Key。守卫固定请求的 Magpie Hub 地址和内部 Key，将目录和调用都限制在该项的两个工具。Caddy 用完整 URI 和各自 Bearer 匹配，认证后只将必要路径转给所属 Unix socket。入口 Bearer 不传给 Magpie。两个原始 TCP 监听在各自网络命名空间的回环地址，命名空间没有外部接口或端口映射。正常客户端只能到 Caddy。

原版 `v0.1.7625` 的原生 Key ACL 可以收窄 Hub 工具。历史实测 `76ceac6` 显示共享实例的缺省 all、组权限与匿名回环行为无法仅靠 Library 配置满足互斥；固定上游头也没有最终 DSH 调用人身份。本卡由专用进程、Linux 网络隔离、Caddy 和 Seraph 守卫共同建立边界。没有重新运行历史绕过复现。需要开放的 Magpie 源码改动数为零。

Seraph 上游监听仅接受其固定实例的 `magpie` 渠道凭据。鉴权从存储的凭据摘要解析 `principal_id`、`instance_id`、`scope_id`、`channel`，核对到期、撤销、实例活动状态和实时读授权；共享监听使用原有 Hermes 解析链。`final_caller_verified` 仍为 `false`。该字段衡量 Seraph 是否验证了最终调用人，入口处实际验证的是对应入口 Bearer 的持有者。`last_used_at` 记录凭据使用时间，独立的逐调用持久审计仍待实现。管理页继续显示原有关闭模板，试点运行态由专用服务与握手读回确认。

## 本地复跑

准备原版 Magpie、Caddy、Python、iproute2、util-linux、bubblewrap，并使用当前环境的受控 scratch `TMPDIR`。从本任务 worktree 根目录执行：

```sh
sh -n scripts/run_magpie_pilot.sh
sh scripts/run_magpie_pilot.sh
PYTHONPATH=tests python -m unittest -q test_instance_credentials test_hermes_channel_credentials test_observability_mcp test_platform_service test_mcp
node --test prototype/instance-credentials-ui.test.mjs
```

脚本用外层独立网络、PID 和文件系统视图运行真实 Caddy，内嵌两个独立的后端网络命名空间。客户端沿 Caddy 网络运行，但看不到实验目录、socket 或管理地址，也连不上两个后端端口。临时库用真实 Seraph 写入 A/B 各一条已接纳的合成 L3 记录。退出时清理进程和临时目录。测试请求仅发送到试点入口和受信的 Seraph 合成上游；不会直接调用原版 Magpie 的已知匿名行为。

| 验收项 | 实测判据 |
| --- | --- |
| 正向功能 | 两边 `initialize` 200、初始化通知 202、持有独立 MCP session。目录各恰好两个限定前缀的工具。各自 `memory_search` 仅返回本方一条合成 L3 记录。 |
| 入口隔离 | A/B 互换入口 Bearer，即使带着目标会话 ID 也返回 401。无 Bearer、无效 Bearer、合成试点中实际签发且保留默认权限的 Magpie Key 均返回 401。其他路由、普通 Hub、直接 Library 路径、查询串和尾斜杠样例均返回 404。GET 到授权路径返回 405。 |
| 网络隔离 | 客户端只能连到代理的实验 TCP 监听。其网络空间连不上原始后端端口和宿主网关，文件视图没有后端目录。宿主没有试点 TCP 监听。 |
| Seraph 身份和只读 | 能力回执与凭据表中的 A/B 主体、实例、空间、渠道及 `read`/`L3` 一致。跨空间、L2、跨实例参数在 MCP 层被拒。守卫拒绝聚合、裸别名、对方前缀和写工具；直接经受信 Seraph 上游提交合成写入也明确返回 `FORBIDDEN`，来源记录数未增加。 |
| 服务身份隔离 | 专用 Seraph 上游拒绝匿名、对方渠道凭据和本实例 Hermes 凭据（401），同时拒绝其他 HTTP 路由。共享凭据解析器拒绝试点 Magpie 凭据。 |
| 入口撤销与恢复 | A 上游凭据仍有效时删除 A 路由，已建立会话的请求与新握手都返回 404，B 继续读取。恢复路由后，A/B 已有会话均重新读到各自记录。 |
| 上游独立撤销 | 路由恢复后经 Seraph 管理器撤销 A 凭据，A 已发现会话的 L3 调用收到 MCP 错误，B 继续读取，A 的独立 Hermes 凭据仍可解析。 |

本次使用 Magpie `v0.1.7625` 和 Caddy `v2.11.7`。隔离端到端脚本退出码为 0，47 项定向 Python 测试与 6 项前端回归通过。HTTP 测试使用隔离的本地回环，合成进程共用测试账号。真实私有地址的 TLS、服务账号与 socket 的文件权限、容量、DSH 注入均要在部署侧验收。

## 最小线上变更清单（待授权部署）

1. **先确认 Seraph 版本与试点数据。** 部署含本变更的 Seraph 版本，等已有升级流程完成 schema 103 后才启动试点。启动器用只读连接预检版本，再由 `PlatformStore` 做正常校验和打开维护。先使用专用合成 scope。上游 Seraph 服务账号需要数据库及 WAL 的常规权限，包括更新 `last_used_at`；只读限制施加在 MCP 工具与业务数据授权层。Magpie、守卫和 Caddy 的服务账号均无需数据库权限。通过已验证的实例凭据管理能力为每个试点身份单独发行 `magpie` 凭据，核对 scope、到期时间和凭据 ID。
2. **为每实例创建专用隔离进程。** 生产候选用独立 Linux 网络命名空间，每个只有已启用的 `lo`。例如由宿主受信部署流程通过 `ip netns add` 维护命名空间，再在该实例的三个 systemd 服务中配置 `NetworkNamespacePath=/run/netns/seraph-pilot-%i`，确保命名空间就绪后才启动。不给后端增加 veth、NAT、TCP 代理或端口发布。为每个 Magpie 使用独立服务账号、私有 HOME/XDG 和独立配置。后端管理命令仅在受信进程及对应命名空间中运行。
3. **添加两个专用后端。** 启动 `python -m seraph_platform.magpie_pilot upstream --database "$PILOT_DB" --instance-id "$PILOT_INSTANCE" --port "$PILOT_SERAPH_PORT"`。在同一命名空间启动原版 `magpie serve`，由 `MAGPIE_ADDR` 指向该空间的回环端口，配置 `MAGPIE_NO_ACCOUNTS=1`。按本地探针用 `library mcp add … --local` 注册唯一项，使用字面参数 `'header=Authorization=Bearer ${SERAPH_PILOT_UPSTREAM_TOKEN}'`，由 Magpie 服务进程从受限凭据源解析环境变量。给守卫签发唯一内部 Gateway Key，使用 `gateway-key mcp` 将其限于该 Library 项，打开专属实例 router。只把内部 Key 写进守卫可读的凭据文件，避免把发行输出放进日志。核对配置中只有一个上游、显式 allowlist、无共组或缺省 Key；测试发行的默认 Key 仅用作本地拒绝对照。
4. **添加受认证的私有入口。** 同一后端空间内运行 `python -m seraph_platform.magpie_pilot ingress --socket "$PILOT_SOCKET" --gateway-port "$PILOT_MAGPIE_PORT" --library "$PILOT_LIBRARY" --key-file "$PILOT_GATEWAY_KEY_FILE"`。用两个独立受限 runtime 目录、专用 socket 组和 `0660` socket，将连接权限只交给各守卫和受信 Caddy。Caddy 绑定已批准的私有地址，启用受信 TLS，在独立站点导入 `deploy/magpie-pilot/routes.caddy`，分别导入 `seraph_pilot_route a/b` 的单独条目并保留末尾 `respond 404`。每条条目依次传入实例后缀、该实例独有的入口 Bearer（64 个小写十六进制字符）、对应的 socket 绝对路径。先验证所有实例、路由、socket 和秘密值互不重复。渲染配置和 Caddy 管理面限受信账号，禁止通过公开站点、管理端口或访问日志暴露试点凭据。`caddy validate` 后才加载。配置与支撑进程均为增量，现有线上 Magpie 的 Library、默认 Key 和匿名本地入口不参与试点。
5. **先验网络再发放入口 Bearer。** 在目标机读回 namespace、进程归属、各层监听与 socket 权限。分别从宿主的普通本地账号、另一个实例的执行域和实际试点客户端确认原始后端不可达。全程只做连接状态和授权断言。由受信部署方在私有 TLS 入口重复表中的矩阵，确认路由和 Seraph 撤销各自生效，随后才交给原接入卡做目标 DSH 验收。

## DSH 会话验收（待原卡执行）

本机 `deepseek-harness` 包 `0.4.0.alpha1-1` 的 `docs/config-catalog.md` 在 `StreamableHttpConfig` 说明 `transport: streamable-http`、唯一 `serverName`、`url`、`headers` 及 `expandTemplates`。上线前按目标版本确认 profile 和安全凭据引用格式，只给 A/B 各自的会话注册自己的私有入口、唯一 `serverName` 和入口 Bearer 引用。不得把入口明文、内部 Gateway Key 或 Seraph 上游 Bearer 交给模型。

在目标 DSH 会话实际验证工具发现或按需加载、精确的模型侧工具名、capabilities 身份映射、一次随机空 L3 查询、跨实例/匿名/默认 Key/拒写，并在撤销后从旧会话重试。确认 DSH 实际协商版本、会话续用/关闭行为和重新加载配置的效果。原卡还需保留已授权写入同权和持久渠道审计的后续验收，本卡仅覆盖只读试点。

## 回滚清单

1. 对应 Seraph `magpie` 凭据撤销后，验证已发现会话不能读取。移除该实例的 Caddy pilot route、校验并加载受保护的配置，确认新旧请求被拒和其他实例仍可读。回滚全部试点时移除整个专用站点。
2. 从受影响 DSH profile 撤掉试点 URL 与入口 Bearer 引用，按客户端支持的方式重新加载或新建会话，验证试点工具消失。失效入口 Bearer、守卫专用 Gateway Key 和 Magpie 的上游秘密引用。
3. 停止对应的专用守卫、Magpie 实例和 Seraph 上游，核对无遗留 PID、socket 或监听后回收这些试点资源。不需要撤回 t_c11a5584 的实例凭据和统计集成，不运行数据库降级。生产接入原卡 `t_97136e62` 的关闭状态由其既有验收决定。
