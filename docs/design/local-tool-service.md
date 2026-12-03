# 本机认证工具服务与检索基线

本轮提供可运行的 `seraph_platform.service`，接入持久化核心；没有安装、部署、连接真实 Agent、创建外部令牌或调整 Hermes 入口。同时提供原 JSON HTTP API 与 `/mcp` JSON 响应传输，详见 [MCP 实现边界](mcp-transport.md)。

## 运行边界

使用已有、明确初始化的平台数据库和私有凭据元数据文件运行：

工作区现已实现 SIGINT/SIGTERM 排空当前串行请求后关闭数据库，见
[停机语义](service-shutdown.md)；已生成候选包是否包含该实现须按清单单独核对。

```sh
python3 -m seraph_platform.service \
  --database /absolute/path/to/platform.db \
  --credentials /absolute/path/to/private-credentials.json \
  --port 8766
```

只绑定 127.0.0.1，不支持通过参数开放外网。没有系统用户、服务单元、后台安装或配置自动发现；Ctrl+C 结束服务。显式目标库启动时执行既有版本迁移，不得用此命令打开线上库进行试验。CLI 拒绝缺失数据库，防止路径拼错新建空库。数据库及凭据文件须由运行账户按已有权限管理。

凭据文件根字段为 credentials，数组每项严格包含 sha256、principal_id、scope_ids 和 expires_at。sha256 是客户端高熵随机 Bearer token 的小写 SHA-256 摘要；principal_id 必须来自已有账户；scope_ids 是该凭据的范围上限；expires_at 是有限 Unix 秒时间。元数据文件必须是运行用户或 root 所有的私有普通文件，不允许组/其他用户读写和符号链接。文件中不存明文令牌。摘要不是低熵密码的安全替代，实际凭据生成和分发尚未接入管理界面。

凭据在进程启动时加载，修改配置需重启；数据库账户禁用和 scope 授权变更在每次调用重新检查。静态摘要配置不代表已实现持久化令牌管理、轮换、热撤销或 OAuth。正式部署仍需设计现有认证复用、TLS/反向代理、凭据生命周期和运行账户。

## 工具接口

POST `/v1/tools/list` 接收空 JSON 对象；POST `/v1/tools/call` 接收 name 和 arguments。两者要求 Authorization Bearer，令牌身份仅在服务器端解析。客户端不能提供 session 或 principal_id。工具参数有必填项、额外字段拒绝和核心值校验；描述解释证据、幂等、修订冲突和 L3 权限。列表包含：

- memory_search：按 scope 查询 L2 当前版本或 L3 独立接受版本。
- source_record/source_get：归档和读取明确来源修订。
- entity_create/entity_get/entity_revise：稳定身份登记、读取和内容修订。
- assertion_create/assertion_get/assertion_revise：候选事实与关系读取、创建、纠错。
- assertion_accept/accepted_get：具有 accept 权限的采信/争议/撤回及接受状态读取。

写工具复用核心 operation_id 收据和 CAS；来源和正文不进入访问日志。HTTP 错误只返回错误码，不回显请求、令牌或异常详情。响应 no-store，单请求连接关闭，拒绝 Origin、未知/重复 Host、重复 JSON 字段、重复认证头和分块请求；正文最大 256 KiB、连接读取超时 3 秒。仍须补正式服务容量、限流、停机和部署验证。

## 检索语义

当前实现为 Unicode NFKC 归一化的字面关键词检索，所有词必须匹配。搜索字段为事实正文、谓词和同范围主客体名称；按出现次数排序，再以稳定 ID 排序。分数是词频，绝不是可信度或语义相似度。没有 embedding、向量数据库、别名扩展、BM25 或模型重排；不宣称已达到旧服务检索质量。

每次调用先授权，再在同一事务中取一致视图。L2 返回当前候选；L3 返回独立 accepted_revision，并同时展示 current_revision，不能把候选修订冒充已采信知识。disputed/retracted 的断言在两层默认检索中均排除；显式历史读取接口保留审计能力。

未来/过期断言、不再匹配来源当前修订的证据不会参与检索。通过迁移决策覆盖层标记 historical/retract 的笔记来源也排除；仍有其他当前有效证据时允许召回。每项保留实际参与检索的 source_id/source_revision。该过滤仅覆盖当前持久化结构已有状态；置信度、证据评估和自动查实策略仍待实现。

游标绑定查询、范围、层、页大小、outbox 水位和结果摘要；数据变更或时间有效性变化引起结果集变化时拒绝继续旧页。游标不承担授权，逐页重新鉴权。扫描式检索是可核验基线，不适合作为大规模数据的最终索引方案；下一步建立性能/质量评测后再引入索引。

## 验证与剩余工作

真实 loopback HTTP 合成数据测试覆盖归档、创建、重复请求、纠错再召回、禁止自采信、凭据失效、账户禁用、scope 上限、撤权、冒充身份、Origin/Host、重复 JSON、超大请求、工具描述和安全错误。执行器联动测试覆盖历史来源退出检索及补偿恢复。专项测试没有读取或修改真实线上数据。

下一阶段：持久化凭据管理、独立 MCP 客户端验证与 Hermes 兼容适配，检索索引/评测，任务执行与真实模型接入，Trilium 同步。当前 pacman 0.2.0-2 是旧产物，不包含本轮服务与 schema v3，不可按本说明直接作为最新服务包部署。

本轮全仓验证：Python 152 项、原型 Node 78 项通过，git diff --check 通过；服务命令帮助入口可运行。测试进程和临时监听端口已关闭，没有常驻本地服务或新增线上对象。

后续补充：schema v4 与 [反馈/审核工具](knowledge-review.md)已加入源码，检索支持显式 min_confidence 并过滤修订级审核暂停。分数来自正式审核，尚无自动可信度评估；历史 pacman 包仍未包含这些变更。

## Core60 可选读取执行队列（2026-12-02）

原生服务及网页入口新增 `--read-execution-slots N`，配合既有 `--read-connections M`，约束为 `0 <= N <= M <= 10`。N=0默认保持原有行为；N>0限制同时执行的纯读取数量，M仍限制运行加等待请求总量，不扩大HTTP接入或授权范围。满M立即SERVER_BUSY；已接纳请求等待执行位最多5秒，超时同样返回SERVER_BUSY并释放接纳位。不承诺FIFO公平调度，不自动重试请求。

排队发生在借用连接和打开读取事务之前。取得执行位后，原宿主重查静态或动态凭据身份、有限有效期，再打开原生只读快照并按正常工具路径复核principal、scope和权限。避免请求在排队前冻结授权快照；队列不缓存结果或接受决策。查询完成/异常/超时均释放执行与接纳位，原有连接健康检查与关闭行为保持。仅原有纯关键词/上下文读取白名单使用，不将网络、模型或写入工具送入队列。memory_capabilities.read_runtime新增execution_limit用于说明当前宿主配置，不表明性能已达标。两CLI在打开数据库前拒绝不合法配置。

本轮仅本地源码支持和合成验收，未启用线上配置；默认不变。实际HTTP、撤权/静态动态凭据移除/过期、超时释放、队列饱和、CLI参数、既有池与服务生命周期检查见vector-persistence.md的对应验收；不能把小库的可选队列结果当成大库容量保证。

## Core64之后：显式启用预处理与来源刷新（仅本地源码）

API入口`python -m seraph_platform.service`与网页入口
`python -m seraph_platform.web_server serve`现在接受以下宿主参数：

- `--enable-prepared-bodies`：启用已认证L2正文提示；准备层缺失或未就绪
  时仍走规范读取，不因为启用选项自动建立索引或排队维护。
- `--enable-l2-source-refresh`：启用有界原生来源刷新状态。每个只读连接
  使用既有16MiB状态预算，当前身份、权限、时间和数据变更仍须核实。

两者默认关闭，并均要求显式`--read-connections 1..10`；来源刷新不得
与`--enable-lexical-index`组合，避免将候选集误当完整查询证明。允许
单独启用其中一项，不隐式替用户打开另一项；所有组合校验在打开知识
数据库、账号文件、凭据文件或端口之前完成。内部构造器的验证继续保留。
启动参数只控制宿主，不是Agent工具参数；不开放预算或凭据配置。

例如在既有启动命令后追加`--read-connections 2 --read-execution-slots 1
--enable-prepared-bodies --enable-l2-source-refresh`可显式试用，未获授权
前不要修改线上启动配置。此模式仍有冷读/持续写入容量缺口，不承诺
300ms。未开启模型网络、索引维护或线上服务，未改变Hermes及权限。
封存90包不含本次入口增量，需要后续新修订构建，不能将源码能力
误写为90包已具备。

本地相关回归74项通过38.154秒、无跳过：两入口的默认/显式启用、
预处理认证后的原生读取和刷新缓存采集/命中、非法组合先于读库拒绝，
以及既有HTTP刷新、连接池、网页和停服路径。入口测试通过观察服务器
构造边界运行真实原生读取，并非新增两套独立HTTP端到端验收。首次
测试命令错写一个模块名，其失败日志保留，不算通过；更正后的完整
74项结果见artifacts/retrieval-capacity/read-host-options-final-regression.txt，
源码与证据摘要绑定read-host-options-receipt.json。

### 独立启动进程与认证HTTP补验

新测试通过实际API启动入口，分别启用正文提示、来源刷新和两者组合。
对每种配置使用独立进程、临时合成凭据和真实环回HTTP，对比规范读取：
重复查询结果不变；来源修订后旧知识消失；新修订证据恢复同一断言ID；
私有scope及撤销授权后的已缓存查询均被拒绝；SIGTERM后进程正常退出。
网页入口另用独立进程与合成本地账号登录，对比首次/重复及来源失效
读取，核对缺少CSRF、退出登录后的请求被拒绝。不访问线上账号/会话。

memory_capabilities.read_runtime追加prepared_bodies和l2_source_refresh，
只说明宿主启动开关，不代表派生索引已就绪、缓存已命中或容量达标，
不提供索引正文、凭据或新的Agent可控参数。默认字段值均为false。
独立启动测试不把凭据或模型网络带入运行日志，不模拟跨主机TLS部署。
本增量未打包/安装，封存90不变。

服务/连接池/网页/启动相关75项通过37.550秒，MCP另18项通过2.215秒，
均无跳过。新增4项入口测试已包含在75项中，不重复相加。来源和
证据摘要绑定artifacts/retrieval-capacity/read-host-process-receipt.json。
仅小型合成数据和针对性回归，不是全量回归或十万条容量验收。
