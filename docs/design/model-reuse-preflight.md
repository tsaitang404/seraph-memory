# 既有模型配置复用的核对边界

用户已批准核对 soul 现有 Hermes 模型的地址、模型名和凭据引用；本阶段
仅做配置与模型目录读取，没有执行推理、刷新凭据或写入平台配置。

检查绑定实际 gateway PID 所服务的 profile，使用 YAML 安全解析，不导入
Hermes 运行时、不运行 key_cmd、不执行配置中的命令。仅导出模型路由及
凭据字段/环境变量名称和存在性；真实密钥留在原主机，输出额外检查不能
含已读取的密钥值。完整配置、环境文件和推理输入不进入报告或版本库。

Hermes 新版 provider 以 api、transport、default_model 存储；旧版与辅助
模型可能使用 base_url、api_mode、model。仅看旧字段会漏掉主模型地址，
所以这两种结构均已核对。主模型和辅助任务可以指向不同入口及凭据引用，
不能凭 provider 同名就断言当前线路、认证和费用完全相同。

实际核对找到了主模型及多个辅助任务的现有配置与凭据引用；没有发现
Embedding 配置。具体模型名、地址和字段引用只在私有元数据报告保存。
文件配置不等于运行中每个会话的最终模型选择；本阶段没有给出该项证明。

## 后续模型验收门禁

- 实际配置使用 codex_responses 线路；平台当前普通 responses 请求的负载
  与非流式响应处理不能直接视为已兼容。先核对负载、流式行为和终止事件，
  再在获准范围内用少量合成文本做真实调用，不能将读取配置当推理成功。
- 凭据复用必须保持现有权限与有效期，不复制进代码、日志或 Git。私有源
  字段/环境变量到平台 secret:// 引用的实际接线仍需在部署清单固定。
- 既有服务的模型目录已发现 Embedding 候选，最终模型选择与实际输出维度
  尚未验收，不把语言模型当作 Embedding。当前配置契约要求字段齐全，缺项时保持
  未配置，向量与自动流水线验收不能冒充完成。
- 真正调用的探测预算、提示词和合成输入须可核验；真实记忆外发、自动晋升
  和生产切换不包含在本次元数据核对授权内。

私有结果位于 artifacts/target-validation/hermes-model-configuration-metadata.json
与 hermes-model-normalized-provider-metadata.json。它们仅含非秘密元数据；
没有记录或导出 API Key。

## 既有 Embedding 路由核对

2026-11-30 使用主模型与辅助任务各自的现有凭据，分别只读请求既有
服务的 `/v1/models`，两者均返回 200、103 个模型。共同列出
`text-embedding-3-small`、`text-embedding-3-large` 和
`text-embedding-ada-002`。私有目录报告为
`artifacts/target-validation/existing-provider-model-catalog.json`。

继续只读核对 soul 已安装 new-api 的实际数据库：三个模型均在
`abilities` 中指向既有 channel 8，ability enabled=1、channel status=1、
channel type=1。查询仅选择模型、通道 ID、启用状态和类型，没有读取通道
密钥或修改 token、权限和路由。故已有可复用候选，并非需要先创建新服务。

目录和启用路由仍不能证明上游接受 `/v1/embeddings` 或返回正确向量。
本轮 generation_calls=0、embedding_calls=0；实际可用性、维度和质量需要
后续获准的合成文本调用验证，不能仅凭 Codex 线路或目录模型名宣告通过。


## Codex 适配实现契约

已核对目标机 pacman 所属 Hermes 0.23.1 源码：
`agent/codex_runtime.py` 的 `_open_codex_stream` 明确设置 `stream=True`；
`agent/codex_responses_adapter.py` 的 preflight 接受结构化 input，强制
store=false，stream 字段若存在只能为 true。平台原有 responses 模式则发送
input 字符串、stream=false，只接受 application/json。这是已证实的实现
差异，不是已经观测到的线上拒绝原因。

适配应新增显式 `codex-responses` 协议，不暗改已有 responses 的行为：

- 保留现有 endpoint、secret:// 引用、禁重定向、禁代理和显式执行开关；
  不创建 OAuth 登录、不读取 Codex 本机账号或刷新凭据。
- 输入使用 user message + input_text，instructions 独立传递，store=false、
  stream=true。不增加工具调用，不接受模型输出中的工具执行指令。
- 按 UTF-8 SSE 事件边界解析（含 CRLF、多行 data、注释），限制总字节、
  单事件大小、事件数量、读取超时与整个请求期限。网络分片不是事件边界。
- 仅有 delta、断流、[DONE]、incomplete、failed 或错误事件均不能代表成功。
  必须取得完整且身份一致的 completed response，再使用与非流式 Responses
  相同的输出校验，拒绝 refusal、工具调用、空输出和不完整消息。
- 请求 max_output 的上游支持需实际验证；不能为了过请求静默丢弃预算。
  本地响应字节限额不能冒称上游 token 或计费限额。
- 合成回环测试覆盖正常流、拆包、中文、心跳、重复终止、响应 ID 冲突、
  超限、断流、拒绝与错误脱敏；现有两种协议和 Embedding 必须回归。

随后才能按单独授权的少量合成输入核验既有远端线路，记录实际协议、
维度和输出而不持久化凭据。目录/路由检查不解除真实调用授权边界。


本地已新增独立 `codex-responses` 配置枚举与执行器，保持已有协议行为。
流解析器累计限制 4 MiB、单事件 1 MiB、10,000 个数据事件；请求读取前后
检查总期限，单次阻塞读取仍由 HTTP socket timeout 约束，因此期限不是
后台线程强制中止保证。需要 completed response 与 completed message；
断流、拒绝、身份不一致、重复完成事件均失败，不返回 delta 临时文本。
合成 HTTP 覆盖结构化输入、预算、中文终态；独立解析测试覆盖分片、CRLF、
多行 data、注释、异常终态、超限与总期限。未安装本轮代码；原型前端的
协议选项尚未扩展。本地测试与下方获准的真实合成验收分别记录。


## 获准的真实合成调用结果

用户明确批准语言与 Embedding 各一次合成调用后，使用本轮平台执行器
源码在 soul 内存加载，复用现有 Hermes 主模型凭据；不安装、不写远程
文件、不改配置。调用器分别仅发起一次 POST，没有客户端自动重试。
语言模型通过 codex-responses 返回准确的 SYNTHETIC_OK，完整终态解析
成功；`text-embedding-3-small` 返回 HTTP 429，未生成或保存任何向量。
因此语言线路合成验收通过，Embedding 实际可用性仍未通过。

只读核对 new-api 数据库日志没有找到对应模型记录；systemd journal
有一条 Embedding 429 记录，但没有可归类的额度、限流或不支持原因。
不能将 HTTP 429 进一步断言为上游额度耗尽或权限问题。没有追加请求、
切换模型、轮换凭据或修改通道。结果仅含计数/有效性/错误码，私有报告：
`artifacts/target-validation/authorized-synthetic-model-probe.json`。
真实记忆未外发，Embedding 维度 1536 仍是待验证的预期值。


### 429 的后续只读定位

进一步核对既有 channel 8：type=1、status=1、base_url 为空，三个
Embedding 模型均没有 model_mapping 覆盖。对应已安装版本的官方源码
[constant/channel.go](https://github.com/QuantumNous/new-api/blob/v1.0.0-rc.31/constant/channel.go)
将 type 1 定义为 OpenAI，默认地址 api.openai.com；Codex 则是 type 57。
故不能用语言模型走 Codex 证明这条 Embedding 通道也走 Codex。这里
只证明配置与默认值，尚未证明所有运行时覆盖或实际上游网络目标。

扩大只读日志上下文后找到 channel 8 的四条 429 错误行均含 billing，
此前只匹配带 Embedding 路径的行遗漏了这些上下文。未识别到可确认的
具体额度、计费状态或频率错误码，故仅记录为计费相关线索，不宣告根因。
这也不证明四条上游错误等于四次客户端请求：调用器明确仅请求一次，
中转内部重试策略未修改、次数未核实。整个后续定位没有新增模型调用。

Trilium 路由测试已按目标 Express 5 wildcard 无前导斜杠行为修正并再次
通过真实已安装 Core 的合成数据库/本地 HTTP 集成测试；未访问线上笔记。


0.3.0-11 已在用户单独授权后通过 pacman 安装并完成一次合成 MCP 验收，
旧 API/Hermes 未切换或重启。新增外部验收以解包后的实际模型/worker 模块
与隔离 CLI 子进程通过 Codex SSE 提取、L2 入库和合成 Embedding；第二
来源的相同事实复用已有 assertion/向量。真实上游仅有此前获准的两次
合成请求，未追加；Embedding 的 429 仍未解除，平台自动生产任务未启用。

## 正式迁移授权后的第二轮合成验收

用户明确允许新增/复用迁移身份、要求尽量长的凭据期限，并允许先各一次
语言及 Embedding 合成验收，通过后才处理迁移范围真实记忆。本轮调用直接
使用 soul 已安装 0.3.0-13 的模型适配器，复用现有 Hermes 上游身份。

UTC 2026-11-30 06:31:10 至 06:31:18，共发出 1 次语言、1 次 Embedding 请求，
无客户端自动重试。语言输出通过安装版 Extraction 的严格 JSON/原文证据校验，
恰好返回一条完整的虚构事实；没有把它称为真实生产任务写入或晋升已通过。
Embedding text-embedding-3-small 返回 HTTP 429 / MODEL_RATE_LIMIT，未产生向量。
这两次与先前授权的两次分别记账；未追加其他模型请求，没有发送真实记忆。

仅查询该时间窗口的 new-api 日志：14 行中有 5 行与 429 相关，其中 4 行包含
channel 8、credits、organization 和 billing 提示。没有确认的 insufficient_quota
或 rate_limit_exceeded 代码，不据此断言精确余额或账户状态；中转内部可有
重试，这些行不等于 5 次客户端请求。
当前该 Embedding 模型仍仅路由至启用的 channel 8，type=1、base_url 为空；
通道虽有其他模型映射，目标 text-embedding-3-small 并未重命名。
本机相应 token 唯一匹配、启用、未过期且可用额度检查通过，所属本机账户
额度为正。证据指向上游通道的计费/额度问题，不能用本机还有额度证明上游可用。
没有读取或导出通道密钥、修改路由、购买额度或另建供应商。

语言门禁通过，Embedding 门禁未通过，所以仍不进入停写窗口。旧网关、控制台、
API 进程号不变，旧 API 认证检查 200，原生生产目录仍未创建。
凭据创建授权保留，拟采用 9999 年底并为跨时区转换预留一天：
9999-12-30T23:59:59Z（253402214399）。原生服务只要求有限数字，没有策略上限；
此值通过构造校验及 UTC-12/UTC/UTC+8/UTC+14 日期转换，避免越过年份上限。
它替代此前未执行的 UTC 最大秒选择，尚未生成任何真实凭据。
凭据尚未实际生成；有效期选择不等同于已创建或已配置。

私有证据：artifacts/target-validation/formal-migration/ 下的
identity-model-authorization.json、authorized-model-acceptance.json、
embedding-429-readonly-diagnosis.json、embedding-model-mapping-metadata.json、
existing-token-quota-metadata.json、model-gate-postflight.json。

## Codex 是否提供 Embedding：已核实当前接入不支持

再次只读确认 soul 安装为 new-api-bin 1.0.0.rc.31-1，并核对同版本官方项目源码：
[Codex adaptor.go](https://github.com/QuantumNous/new-api/blob/v1.0.0-rc.31/relay/channel/codex/adaptor.go#L51)
的 ConvertEmbeddingRequest 直接返回不支持 /v1/embeddings 的错误。
这直接证明当前 New API 的 Codex 通道不支持该接口，不把它泛化为所有未来
Codex 产品或所有第三方实现永远没有向量能力。
[通道定义](https://github.com/QuantumNous/new-api/blob/v1.0.0-rc.31/constant/channel.go)
确认 OpenAI=1、Codex=57；缺省 base URL 分别为 api.openai.com 与 chatgpt.com。

本轮实际路由：gpt-6-luna 在 channel 7/type 57 和 channel 8/type 1 均有启用声明；
text-embedding-3-small 只在 channel 8/type 1 有启用声明。因此存在 Codex 语言
通道不能证明 Embedding 走 Codex，本次 Embedding 429 也不能当成 Codex 额度耗尽。
没有为证明这一点再发送任何模型请求。/models 出现名字仅证明目录/路由声明，
不能证明当前上游余额、权限或端点可用。

[OpenAI 官方 Embedding 接口](https://developers.openai.com/api/reference/resources/embeddings/methods/create)
提供独立的 POST https://api.openai.com/v1/embeddings，使用 Platform API key。
[官方认证说明](https://learn.chatgpt.com/docs/auth) 区分 ChatGPT/Codex 订阅认证与
API key，并说明通用 OpenAI API 请求继续用 Platform API key。
[计费说明](https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform)
确认 ChatGPT 与 API 平台分开计费、API credits 关联 API organization；部分计划可能
有可关联的 API credits 优惠，不能绝对宣称“有订阅就一定没有任何 API credits”。
这些说明不构成 Codex OAuth 自动拥有 Embedding API 权限或余额的证据。

Seraph 已允许 language/embedding 分别配置端点及凭据引用，无需因为这一发现
再换核心架构。当前需恢复可用的独立 Embedding 路线，或选择另一个明确可用的
Embedding 服务/本地模型；不会把向量生成交给语言模型伪造，也不自动新建供应商。
先前应更早核查 Codex 适配器能力，而非仅凭目录中有 Embedding 名字推进可用性假设。

源码及路由私有证据保存在 artifacts/target-validation/formal-migration/
codex-embedding-research。此次只读研究没有读取通道密钥、追加模型调用或改变服务。

## 用户改用 Workers AI 后的当前状态

Cloudflare Workers AI 的 BGE-M3 已通过安装版 Seraph 的实际合成请求：HTTP 200，
3 条 1024 维向量，中文相关性冒烟通过。复用现有令牌，没有新增云对象或改权限；
当前没有 Workers Paid，按免费计划每日 10000 Neurons 共享额度封顶。
配置和私有秘密引用已在 soul 准备好，临时副本已清理。原生生产数据库尚未
配置、Hermes 未切换，真实冻结导入及业务验收仍须完成。
旧 OpenAI 通道 8 的 429 并未被修复；本次通过明确选择不同的 Embedding 模型
解除连接门禁。完整配置、免费边界和证据见 cloudflare-workers-ai.md。
