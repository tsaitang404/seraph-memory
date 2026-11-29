# 独立模型配置与调用接口

schema v6 追加 model_configurations 与 heads；语言模型和 Embedding 配置在同一修订事务保存，历史不可覆盖。model_configuration_get/configure 通过既有认证工具服务暴露；修改需管理员、scope 授权、expected_revision、理由和 operation_id。保存只写元数据，不测试或发起网络请求，不复用或读取 Hermes 凭据。

当前默认未配置（values=null），不存在隐式模型、端点或凭据。配置同时包含 language 和 embedding。共有字段为 endpoint、model、auth、credential_ref、timeout；语言额外包含 protocol、temperature、max_output，Embedding 包含 dimensions、batch_size。未知字段一律拒绝，包括 api_key；凭据只接受 secret:// 引用。远程端点必须 HTTPS，HTTP 仅允许回环地址，拒绝 URL 用户密码、查询、片段和控制字符。

语言模型支持 chat-completions 与 responses，参数按对应协议分别发送；temperature=null 时不发送温度，不自动改模型或降级协议。Embedding 的 dimensions 用于验证返回值，不自动发送为调整维度指令。更换 Embedding 端点、模型或维度增加 embedding_generation；改语言预算或超时不改变嵌入空间代数。当前尚无真实向量索引，增加代数不表示重建完成。

## 传输边界

ModelTransport 默认 enabled=false；必须显式启用并注入凭据解析函数才会执行网络请求。解析函数只接收到引用，本模块不读家目录、环境变量或凭据文件。未解析引用明确失败，不伪造模型结果。当前服务提供元数据及受控提取/向量/流水线工具；网络仍默认关闭，只有宿主显式开关才启用，未配置任何真实模型。

传输使用系统 TLS 校验，不跟随重定向，不自动读取系统 HTTP 代理。请求正文限制 1 MiB，响应读取限制 4 MiB；timeout 为 socket 等待超时，并非整个任务的严格墙钟截止时间，任务预算还需由执行器控制。错误只返回安全代码，不记录 API Key、模型输入或提供方错误正文。不自动重试有成本的请求，重试策略须由任务执行器与调用收据管理。

语言响应必须完整：Chat finish_reason=stop，Responses status=completed；空结果、截断、拒绝、工具调用和畸形 JSON 不作为成功。Responses 发送 store=false、非流式请求；当前没有流式重组或自动工具执行。

Embedding 验证返回批次数量、唯一 index、索引顺序、维度、有限数值和非零向量，按原输入顺序返回。当前要求返回 model 精确匹配配置模型；服务会返回版本化名称时应配置实际固定名称，不能静默混合嵌入空间。模型别名解析与能力发现尚待接入。

协议参照官方 [Chat API](https://developers.openai.com/api/reference/resources/chat)、[Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create)及 [Embeddings API](https://developers.openai.com/api/reference/resources/embeddings/methods/create)；兼容服务是否支持具体参数仍须真实接入时验证，不据本地测试声称所有提供方兼容。

## 任务与验证

JobQueue 支持 model_configuration 版本输入，配置变更使绑定旧配置的任务失效。已有结构化提取消费者、证据校验及向量存储；摘要/Skill 工作流和模型调用持久收据仍待完成，不能将通用返回文本直接写成已采信知识。

7 项模型专项测试使用项目内临时数据库与本机 HTTP 假提供方，覆盖配置 CAS/权限/代数/重开、端点与凭据字段、配置变化失效、三种协议、返回索引和维度、模型不匹配/零向量、截断、未启用/未解析凭据、提供方错误及重定向；另 1 项 MCP HTTP 测试验证普通 Agent 只能读未配置状态，不能设置模型。没有调用任何真实模型。

本轮回归曾发现并发首次开库在 WAL 切换阶段 SQLITE_BUSY。已按 [SQLite journal_mode](https://www.sqlite.org/pragma.html#pragma_journal_mode) 和[结果码](https://www.sqlite.org/rescode.html#busy)定义，仅对该阶段 BUSY 做有截止时间的重试，核对实际返回 wal；不重放业务写入，不吞掉其他错误。并发首次初始化测试扩大为 5 轮、每轮 4 个连接，并核对各自模式与版本。

页面原型尚未连接本后端，线上与已有 pacman 产物均未变更。

后续已新增[向量存储和精确余弦查询](vector-persistence.md)，具有修订/代数隔离及提交后重检；仍未完成后台重建、真实模型配置或检索质量评测。
