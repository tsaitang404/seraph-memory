# Agent 客户端边界

`seraph_platform.client.PlatformClient` 是显式配置的 Python HTTP 客户端。
宿主提供 endpoint、scope_id、secret:// 凭据引用及 resolver；不读取环境、
家目录或 Agent 凭据。仅接受 HTTPS 或本机 HTTP，拒绝路径、URL 凭据、
查询参数和重定向，禁用环境代理。服务端仍负责主体认证和空间授权。

`tools()` 取得平台工具描述，`call(name, arguments)` 调用原生接口，自动
绑定空间；调用参数不得覆盖 scope_id、principal_id、session。原生工具
中的 operation_id、expected_revision 等并发约束仍必须由调用者明确提供。
客户端不自动重试：写入超时不表示未写入，重试必须复用原 operation_id。
错误只返回固定本地代码，不输出远端响应正文、URL 或凭据。

这是 Agent 传输基础，不是已完成的 Hermes MemoryProvider 替换。
旧 fact_store 整数 ID、类别、信任分数、实体操作及生命周期尚未映射；
不能将同名工具或一次本地 HTTP 成功当作线上兼容验证。
当前服务仅本机监听；跨机 HTTPS 入口尚未部署。

测试使用临时合成数据库和本机 HTTP 服务，覆盖原生写入、幂等重放、
检索、身份覆盖拒绝、凭据过期、非法地址、重定向拒绝、重复 JSON 拒绝。
未替换旧插件，也未修改 Agent 配置。

## Hermes 原生适配器

`hermes_adapter.NativeHermesProvider(client)` 提供 initialize、prefetch、
system_prompt_block、get_tool_schemas、handle_tool_call 等生命周期。
`provider_class()` 仅在显式调用时导入 Hermes 的 MemoryProvider 并生成子类。
接口同时核对了本地 `hermes-agent-gateway-protocol/agent/memory_provider.py`；
尚未核实线上 Hermes 版本或注册加载路径，不自动注册、不改原入口。

平台工具以 seraph_ 前缀暴露，移除空间参数，服务端仍重新授权。原生 ID、
operation_id、预期修订必须保留；不会伪装成旧 fact_store / fact_feedback。
prefetch 仅查询 L3，候选 L2 可由显式工具检索；返回内容标为非指令数据。
初始化失败清除工具缓存，认证过期不回落旧库；错误只返回安全代码。

默认 sync_turn、on_session_end、on_memory_write 不上传内容。宿主可显式
传入 archive_sessions=True 与稳定 producer_id 开启会话结束原文快照。
必须有非空 initialize(session_id)；消息按 seraph.session/1 JSON 完整保存，
会话身份与内容散列决定 external_id、operation_id，不保存原 session_id。
同一快照重试不重复写，内容变化是新来源而不覆盖原快照。is_available()
不会清除已绑定的会话 ID。

快照使用 memory.l1/1，已有后台流水线可归档并提取为候选 L2；没有模型
配置时保持原文和事件，不假装已提取。默认不传用户画像或逐轮上传。
明显凭据模式在上传前拒绝；超出单次 HTTP 安全预算的会话，在没有持久
队列时拒绝，有队列时使用下述分段归档，不静默截断。此模式检查不是完备 DLP；开启前宿主仍须确保发送
内容及目标空间正确。异常仅有固定错误码，archive_status() 仅提供状态
与来源 ID。未配置持久队列时，宿主必须重新提交同一完整 messages 才能
从不明确失败恢复，进程退出前未归档仍可能丢失。

五项本机服务测试覆盖生命周期、读写重放、L2/L3 边界、空间覆盖拒绝、
过期认证清空状态、默认钩子不上传、显式归档、成功后丢响应再提交、
变化快照保留原文、凭据和无队列时的过大内容拒绝。尚缺
内置文件镜像、旧工具兼容和真实宿主注册，仍不能据此线上切换。

## 可选本地持久投递队列

宿主可构造 `SessionDelivery(explicit_path, client)` 并作为 delivery 参数
传给适配器。目录必须已有、当前用户所有且 0700，数据库必须是当前
用户所有的 0600 单链接普通文件；拒绝符号链接与混用其他数据库。
仅储存会话来源写入及分段会话计划，不接受任意工具、覆盖旧来源或管理员操作。
SQLite FULL 同步事务确保网络发送前先落盘；写后丢响应继续保留 payload，
使用原 operation_id 重放，由服务端事务收据去重。确认后将 payload 清空，
只留内容散列与回执，secure_delete 开启，但不承诺存储介质级安全擦除。

数据库绑定 endpoint、scope 和 credential_ref 的散列；不同配置拒绝打开。
凭据解析结果、Bearer 不进入队列。宿主不得把同一凭据引用改指另一身份，
身份切换须显式处理旧队列。队列原文不是加密存储，应放在受保护的数据盘。
`retry_pending(limit=20)` 有界重放，返回成功/失败数量；凭据故障不删除
原文。没有安装定时器或服务，宿主须在启动/重连时调用；尚未接真实 Hermes。

四项投递测试含独立子进程重放“服务端已提交、首次客户端丢响应”的
待发送项、认证恢复、目标绑定、权限/链接拒绝、操作冲突和非快照写入拒绝。
关机前未调用会话钩子的内容仍未入队。

投递 schema 2 可事务升级 schema 1 并保留待投递原文；大文本计划整篇
先落盘，再以固定 32000 字符分段及稳定操作 ID 上传，最后调用 finalize。
每次重试可重放全部片段，由服务端收据去重；未确认完成之前不清空整篇
原文。最大 8 MiB、256 段，超限仍拒绝，不截断。最终回执检查来源数、
唯一 ID 和版本。独立进程测试覆盖上传中断、已完成后丢最终响应、重启
重放和完整回读；单段旧任务不强制改协议。

on_session_switch 重新绑定会话 ID，不改空间、客户端或旧队列。
on_pre_compress 在上下文压缩前调用同一归档流程，不把原文注入摘要指令。
开启会话归档时声明 checkpoint API v2，接收 require_checkpoint 标志；
归档错误原样以安全 ClientError 抛出，禁止宿主将失败当作成功检查点。
关闭归档时仅声明 v1，require_checkpoint=True 明确拒绝。

## 本机真实 Hermes 宿主验证

`tests/test_hermes_host.py` 仅在显式给定 SERAPH_HERMES_SOURCE 时运行，
可用 SERAPH_HERMES_PYTHON 指定宿主解释器。否则跳过，不伪装已验证。
子进程使用临时私有 HERMES_HOME、合成凭据与数据库，不复用用户配置。
2026-11-29 已分别在源码检出与 pacman 管理的 hermes-agent 0.23.2-1 上运行。
未安装依赖；使用 /opt/hermes-agent/venv/bin/python 的现有包依赖。

真实 MemoryManager 会在 initialize_all 前取得工具描述，因此适配器
get_tool_schemas 在首次调用时只加载描述，稍后再绑定会话。测试经过
add_provider、initialize_all、handle_tool_call 完成原生来源/事实写入、
检索与修订；检查点验证使用规范化 evidence_messages，而非原始上下文。
认证失败向宿主传播并保留持久队列，凭据恢复后重放成功；未宣称已经
验证真实 LLM 压缩调用者、完整网关加载、用户配置、线上版本或线上 Agent。

本机包 MemoryManager SHA256：
abd9b353ee27c60e22027abd18d7d0ef22d13f107632e2847d0c6a68251e4cfe。
MemoryProvider SHA256：
46f7073c312fcfdbc9538bdc280b7b180410755a7b0de896d7c2f83410850f05。


## 三层上下文与能力索引（本地源码）

新增只读 memory_capabilities，供任意已认证 Agent 查询当前 scope 的 L1/L2/L3、上下文和查实工具索引。每项复用实际 ToolService 描述和输入契约；这是精选工作流目录而非全部工具列表。返回当前 read/write/work/accept 检查结果，检查同时服从现有主体授权、凭据权限上限及空间冻结状态；接口可见不授予权限，也不证明具体对象满足写入前提。每次后续调用仍重新检查权限与对象版本。

同一读事务返回查实、晋升策略及准确版本，默认策略 revision=0 不隐式落库。observed_at 只是本次观察时间。worker_observed/model_availability_checked/agent_load_confirmed 始终为 false：没有检查宿主进程、提供方可用性或 Agent 上下文应用。索引不返回凭据、来源正文或其他空间数据，不创建任务、配置或外部对象。

Hermes 继续经原 PlatformClient 和动态工具目录接入，不新建连接或替换 provider identity。其系统指引仅在对应描述存在时介绍 seraph_memory_capabilities 和 seraph_memory_context_build，说明 L2 显式启用、完整条目预算、未装入项、复用前刷新及画像与知识分区。旧服务未公布接口时不引导调用不存在的工具。工具参数不允许 scope_id/principal_id 覆盖宿主身份。

这次没有改变 prefetch：现有隐式预取仍只读 L3，不把 L1、画像或 L2 自动塞入提示词，也不上传当前会话、写摘要或调用模型。明确组成上下文时，Agent 可先读取能力索引，再用 memory_cache_list 选择现有 cache ID，调用 memory_context_build。组合结果不是宿主文件交付或 Agent 真实加载证明。

47 项客户端/认证 HTTP/MCP/Hermes 适配专项通过，日志 artifacts/packaging/agent-context-capabilities-tests.txt。覆盖实际动态描述、原客户端传输、L1 默认与 L2 显式候选、只读效果、凭据委派上限、授权撤销、旧目录降级及 MCP 能力索引。未运行真实 Hermes 宿主、真实模型或线上连接；未安装、重启服务或更改 Hermes 权限，77 封存包不变。

## Hermes 可选固定上下文预取（Core 53 后续源码）

NativeHermesProvider 新增 context_prefetch=False、context_budget_chars=4000；宿主既有 seraph.platform 配置可显式填写同名键。布尔与 64–100000 字符预算严格校验，既有 endpoint/scope/凭据引用保持原样，不创建新 provider 或连接。默认关闭时仍只进行原 L3 词法预取，原配置身份摘要也保持不变；启用模式和预算计入新的配置身份摘要。

开启后，非空且最多 500 字符的查询只读调用 memory_context_build，明确 include_resident_summary=true / include_pins=true、knowledge_limit=5，画像/L1/L2 均关闭。读取当前私有固定知识、可用模型摘要和任务 L3 召回；摘要未就绪或失效时由核心回退当前有效原文。每次预取重新读取，不保留旧成功正文作为错误回退。不截断超限查询、不上传会话全文、不入队生成、不调用模型、不写宿主文件。

仅接受同 scope 的 memory-context/2、准确只读/无生成标记、合法 L3 或 model_candidate 摘要、准确版本/引用和字符预算总和。拒绝跨空间、画像/L1/L2、矛盾摘要状态、重复摘要引用、错误预算或超 1 MiB UTF-8 JSON 包，不将旧 schema/不支持接口静默降级为另一预取模式。正文预算是内容字符数，不是整体 JSON 或模型 token；超出包大小时不交付不完整片段。

返回包明确标记 non-instruction / untrusted；模型草稿不是独立证据，引用不证明语义正确或完整，并保留未装入和检索范围信息。此处“预取返回”仅证明数据到达 MemoryManager 钩子，不证明模型实际读取、产生正确回答或宿主文件交付；agent_load_confirmed 仍为 false。

本地 43 项客户端/适配/上下文/文件与会话投递回归通过。实际本地 Hermes 源码 /data/code/My/hermes-agent-gateway-protocol 及既有 /opt/hermes-agent/venv/bin/python，通过临时合成资料和独立身份，验证 MemoryManager.prefetch_all 返回固定知识；未修改现有宿主配置或服务。

完整宿主测试初次 8 项中 7 项通过，隔离退出断言失败；单项复查和固定改动前 fec414fde00612e7b33f5247452311022944ec2c 源码均在同一断言复现。检查本地 Hermes 接口后确认：新版 transient_plugin_host 返回独立 manager，load_memory_provider 支持显式 manager 参数；旧测试忽略返回值，实际加载到共享 manager，却要求临时退出清理共享宿主。现修正测试为明确传入并断言同一个 owner，旧接口分支仍保留。没有放宽“实际调用成功且所属宿主已退出”的断言，也未修改 Hermes 源码。修正后完整 8 项全部通过、无跳过，日志 context-prefetch-host-corrected-tests.txt；初次失败、单项复查和基线失败证据全部保留，不计入通过。新增钩子和真实入口收集器另有两项通过记录。进程盘点未发现 hermes_cli.plugin_host 残留。所有资料合成、网络仅环回，没有真实模型调用、线上/Hermes 权限变更；80 封存产物不变，此增量未打包。
