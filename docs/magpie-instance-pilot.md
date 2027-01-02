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

## 部署审查与 dry-run

`deploy/magpie-pilot/` 提供每实例四个 systemd 单元、sysusers 账号、独立 Caddyfile 和非秘密参数示例。上游服务创建仅有 `lo` 的 `PrivateNetwork`，Magpie 和守卫通过 `JoinsNamespaceOf`、`After`、`BindsTo` 加入同一个命名空间。各实例名称不同，可以复用后端回环端口。Caddy 单独运行在宿主侧，用 Unix socket 跨越网络命名空间。它只在指定 RFC 1918 IPv4 地址和非特权端口监听 TLS，同时检查实际 TCP 对端的私网 CIDR。保留宿主或私网防火墙的来源限制，并以实际网络探针验收。

```sh
python3 scripts/render_magpie_pilot.py deploy/magpie-pilot/pilot.example.json --dry-run
stage_parent=$(mktemp -d "${TMPDIR:?Use a controlled scratch directory}/seraph-pilot-review.XXXXXX")
python3 scripts/render_magpie_pilot.py deploy/magpie-pilot/pilot.example.json --stage "$stage_parent/stage"
systemd-analyze verify --recursive-errors=yes "$stage_parent/stage"/etc/systemd/system/*.service
systemd-sysusers --dry-run --root="$stage_parent/stage"
```

dry-run 在内存中渲染。`--stage` 只写入调用者私有父目录中的新子目录。按目标核对示例中的 scope、实例、主体和凭据 UUID，TLS 私网地址、监听端口、DNS 证书名、实际客户端 CIDR、目标 DSH 主机和独立 profile。校验会拒绝跨实例共用 scope、实例 ID、主体 ID、凭据 ID、TLS 名称、监听地址与端口组合或 DSH 主机与 profile 组合。输入表单只放这些非秘密字段。目标主机是否拥有该地址、证书 SAN 和信任链是否吻合、端口与 UID/GID 是否有冲突，需在各自的管理面和目标机核对。

Caddy 语法也可在隔离 staging 验证。将合成 `edge-token`、`tls-chain`、`tls-key` 放在专用 scratch 目录，用 `CREDENTIALS_DIRECTORY="$PILOT_SYNTHETIC_CREDENTIAL_DIR" python3 "$stage_parent/stage/etc/seraph-magpie-pilot/launch.py" caddy validate "$stage_parent/stage/etc/seraph-magpie-pilot/lab-a/Caddyfile"` 校验。对 `lab-b` 重复。Python、Caddy 和原版 Magpie 的绝对路径取自 Arch 包。

### 待授权部署的输入和步骤

1. 管理员从正式 Seraph Web「接入凭据」为选定 scope 的活动实例签发 `magpie` 渠道。签发者须有该 scope 的 `admin`，实例主体须有 `read`。设定覆盖测试窗口的最短有效期，记录 ID、scope、实例、主体、到期时间和 `read`/`L3` 工具范围。明文只由管理员从一次性响应安全交付。管理页的 `blocked_native_isolation` 描述共享入口策略，专用上游仍须用现场调用确认。若签发响应丢失，先查正式记录，按管理面轮换并核对新的 ID。已有静态凭据不用于本试点。
2. 确认 Seraph 已安装的 Python 环境可用 `python3 -I` 导入 `seraph_platform.magpie_pilot`。为每个上游准备 `/var/lib/seraph-pilot-<slug>-db/platform.db`，该库须由正式管理面实时管理并已迁移到当前 schema。示例以独立试点库为边界，复制凭据库会切断正式撤销。上游账号只需该库目录的 DB/WAL 权限，`last_used_at` 仍会更新。目录用 `0700`，数据库及伴随文件用 `0600`，由部署方核对实际所有权及管理面所用身份；其余三个账号无需访问。源代码、单元和配置由管理员持有并负责安装，服务账号只有执行或读取所需文件的权限。
3. 在管理员控制的 `/etc/seraph-magpie-pilot/<slug>/credentials/` 提供 `upstream-token`、`gateway-key`、`edge-token`、`tls-chain`、`tls-key`。目录 `root:root 0700`，源文件 `root:root 0600`。每个单元通过 `LoadCredential=` 取得自己的文件。入口 Bearer 使用每实例独立的 64 位小写十六进制值，只有对应 DSH profile 和边缘服务持有它。证书链和私钥须对应指定 DNS 名。安装前由受信管理员确认各实例的入口、内部 Key 和上游 token 没有复用。Magpie 和 Caddy 启动器从 systemd 凭据目录加载所需值，日志和 `ExecStart` 无需携带明文。`caddy adapt` 的完整输出可包含入口 Bearer，审查请用合成凭据。
4. 经授权后先准备上游和 Magpie，再在该实例 Magpie 账号、HOME/XDG、回环地址和命名空间下进行原版 CLI 初始化。按 `scripts/probe_magpie_pilot.py` 的 CLI 顺序注册唯一 `pilot-<slug>` Library 项，指向专属上游回环 `/mcp`，保留 `--local` 和字面参数 `'header=Authorization=Bearer ${SERAPH_PILOT_UPSTREAM_TOKEN}'`。发行守卫内部 Gateway Key，给 Key 配置明确的单 Library allowlist，打开专属 router。发行输出走受控凭据存储。读回确认只有该 Library，内部 Key 无组共享或默认 all。默认权限 Key 的拒绝对照使用本试点专门获批的测试身份。验收后随试点回收该对照身份。
5. 守卫的 `RuntimeDirectory` 为 `0750`，守卫创建 `0660` socket。入口账号只有自己的 `*-sp-sock` 附加组，普通账号、其他试点和共享 Caddy 无需加入。`StateDirectory` 为 `0700`。Caddy 管理接口和配置持久化关闭，避免误接共享管理面或留下含明文的自动保存配置。先用有合成证书和 Bearer 的 staging 配置验证语法。批准上线后由目标服务执行实际 `validate`，应用层验收之前不注册 DSH profile。四个单元均未声明开机安装目标。

### 目标机与实际授权验收

- 通过 `systemctl show` 读取各单元 `MainPID`、`User`、`Group`、`SupplementaryGroups` 和命名空间属性。比较 `/proc/<pid>/ns/net` 的 inode，确认同实例三个后端相同、A/B 互异、与宿主侧 Caddy 互异。通过 `nsenter --target <upstream-pid> --net ip -brief link` 及同空间的 `ip route`、`ss -ltn` 验证只有 `lo`、没有外部路由、TCP 只绑定回环。宿主 `ss -ltnup` 只应新增批准的单实例私网 TLS 监听。确认试点依赖没有连到共享服务。
- 用 `namei -l`、`stat -c '%a %U %G %F'` 和 ACL 读回验证实际路径。以各实例 Caddy 账号按 unit 的有效附加组实测能连接自己的 socket，宿主普通账号和另一实例账号连接被拒。以同样的身份确认 DB、凭据和对方状态目录不可读。再从另一实例、普通宿主账号和目标客户端实际检查后端 TCP 不可达。网络拒绝和 Unix 文件权限分别留证据。
- 从获批的 DSH 运行地址执行下方探针。它直连参数中的私网 IP，验证批准的 CA 和证书 DNS 名，对照管理面签发回执校验 `credential_binding`，完成真实 MCP 目录、空 L3 与拒绝路径。A/B 双边均运行，有独立凭据对照时可额外传入 `--other-edge-token-file`、`--default-key-file`。拒绝路径另从不在 CIDR 内的来源验证。管理员随后核对正式管理面的 `last_used_at` 和撤销事件，保存状态码及非秘密身份、权限和时间信息。接口探针通过后再验 DSH 自身的工具注入。

```sh
PYTHONPATH=. python3 scripts/check_magpie_pilot_https.py "$PILOT_PLAN" "$PILOT_SLUG" \
  --ca "$PILOT_CA_FILE" --edge-token-file "$PILOT_CLIENT_TOKEN_FILE"
```

探针使用客户端自己的私有 token 文件，文件权限应为 `0600`，不经 argv 传入明文。`check_magpie_pilot_https.py` 会发送 DELETE 结束它创建的会话，并接受服务器不支持主动关闭时的 HTTP 405。回滚要另保留一次实际 DSH 会话作为旧会话对照。

### 合成部署验收记录

在 cynic 执行，使用原版 Magpie `v0.1.7625`、Caddy `v2.11.7` 和合成凭据。两实例的 8 个单元通过 `systemd-analyze verify`，两套服务账号通过 `systemd-sysusers --dry-run`，两份 TLS 配置通过 `caddy validate`。5 项渲染和参数测试、6 项实例凭据回归通过。

- 原有 `scripts/run_magpie_pilot.sh` 通过。A/B 回环端口独立，工具目录精确限定为两个只读工具。撤下 A 路由后旧会话和新请求都得到 HTTP 404。恢复路由并撤销 A 的 Seraph 凭据后，旧会话读取被拒，B 继续读取。
- 单独的离线容器运行渲染出的两份 TLS 配置，复用原探针的合成库和原版 Magpie 后端。证书校验、来源 CIDR、作用域与凭据绑定、空 L3 和拒绝路径通过。不在允许 CIDR 内的连接得到 HTTP 403。以渲染的服务账号验证自有 socket 可连，另一实例 Caddy 身份和普通账号均得到 `EACCES`。
- 在同一 TLS 实验撤销 A 的 Seraph 凭据，A 的旧会话读取被拒，B 继续读取。停掉 A 的独立 Caddy 后 A 的 TCP 连接被拒，B 仍可读。两个后端退出，实验 socket 路径已清理。

systemd 单元本轮做静态校验。合成运行使用 `unshare` 和实际进程 UID/GID；目标机上的 `JoinsNamespaceOf`、`LoadCredential`、cgroup 来源限制及 `RuntimeDirectory` 回收仍由现场验收。正式管理员签发、私网证书和 DSH profile 绑定由接入卡继续处理。

## DSH 会话验收（待原卡执行）

本机 `deepseek-harness` 包 `0.4.0.alpha1-1` 的 `docs/config-catalog.md` 在 `StreamableHttpConfig` 说明 `transport: streamable-http`、唯一 `serverName`、`url`、`headers` 及 `expandTemplates`。上线前按目标版本确认 profile 和安全凭据引用格式，只给 A/B 各自的会话注册自己的私有入口、唯一 `serverName` 和入口 Bearer 引用。不得把入口明文、内部 Gateway Key 或 Seraph 上游 Bearer 交给模型。

在目标 DSH 会话实际验证工具发现或按需加载、精确的模型侧工具名、capabilities 身份映射、一次随机空 L3 查询、跨实例/匿名/默认 Key/拒写，并在撤销后从旧会话重试。确认 DSH 实际协商版本、会话续用/关闭行为和重新加载配置的效果。原卡还需保留已授权写入同权和持久渠道审计的后续验收，本卡仅覆盖只读试点。

## 回滚清单

部署前保留单实例清单、批准的 DSH 引用、其他实例和原有 Hermes 直连的健康基线。正式回滚只作用于对应 slug，记录每一步的状态与时间。

1. 在正式 Seraph 管理面撤销该实例的 `magpie` 凭据，保存撤销回执。在私网边缘仍可达时复用旧 DSH/MCP 会话做一次空 L3 读取，须得到明确的 MCP 拒绝。同期验证其他实例和独立 Hermes 仍可用。若管理面不可用，先隔离该入口并继续追踪凭据撤销。
2. 停止该实例专用的 `seraph-pilot-<slug>-edge.service`。模板每实例一个站点，停止边缘即可撤下路由。以新连接验证目标 TLS listener 消失，用原会话确认无法再读。其他实例应照常提供 TLS 和 L3。对于历史合成共用站点，现有脚本以删除单条路由验收，预期是 HTTP 404。两种拓扑分别记录实际结果。
3. 从目标 DSH profile 移除该 URL 和入口 Bearer 引用，按该版本支持的方式重新加载或新建会话，核对相关工具消失。撤销专用内部 Gateway Key 和入口 Bearer 引用，再停止该实例守卫、Magpie 和 Seraph 上游。核对单元 inactive、PID 已退出、`RuntimeDirectory` 与 socket 已回收、没有残留监听。根据保留策略收回该实例的凭据文件、本地配置、单元和服务账号。上游试点库按现有备份与保留流程处理。生产接入卡 `t_97136e62` 继续负责目标私网、正式凭据和 DSH 的现场验收。
