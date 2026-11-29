# Agent 查实与裁决工具

`Verification` 通过 MCP 暴露 verification_claim/get/heartbeat/retry/report，复用既有 JobQueue 的租约、fencing、输入版本检查和完成收据。不新建线上 Agent、连接或凭据，不改变现有 Hermes 插件。

## 领取和恢复

verify 阶段领取 knowledge.verify，要求 read+work；adjudicate 阶段领取 knowledge.adjudicate，另外要求 accept。所有请求仍受凭据 scope 上限约束。不存在可领取任务返回 null，不伪装为已完成。回报必须提供领取返回的 job_id 与 fencing_token，不能提交另一主体身份。

heartbeat 仅续期仍归当前执行者的活动租约；retry 只保存安全大写错误码，不保存提供方响应体或凭据。失联任务按原队列规则重新领取，接管后的 token 增加，旧执行者不能再提交。领取请求丢失时应依赖租约恢复，不把重试领取当成同一分配的幂等操作。耗尽尝试的失败任务仍需明确处置，不自动另建替代任务掩盖故障。

## 报告不是采信

report 要求 outcome（verified/rejected/uncertain）、有限 0..1 的 confidence、理由及已归档且附属于该知识修订的证据引用。证据不得重复或使用外来/陈旧来源；最多 98 条，为任务的知识与审核版本引用预留两条。引用校验不证明证据真实，报告的事实责任仍属于查实过程。

普通执行者只能提交提案：任务 succeeded 的 result 明确 applied=false，并生成带原报告关联的裁决任务。原审核暂停和检索屏蔽继续生效，不把 Agent 自评分当成可信度。裁决任务同时绑定知识、审核及每条证据来源版本；任何输入改变都会使旧任务失效。

具有 accept 权限的执行者可显式 apply_assessment=true，将结论通过 KnowledgeReview.assess 应用；裁决阶段必须显式应用，不能以“又提交一份提案”无限转发任务。uncertain 映射为 needs_review 并生成下一轮查实，不冒充已查实。审核完成不自动写 L3，晋升仍是独立动作。

## 原子性和重放

任务完成、提案/审核、跟进任务、outbox 和命令收据在同一事务提交。最终任务完成失败会撤销本次审核与收据。回报重试必须使用同任务、token 与完全相同的报告，复用完成收据；异内容重试拒绝。已完成收据是历史结果，不代表后来改变的知识仍然有效。

知识或审核已更新时，回报标记 superseded，不应用内容。来源变化使普通报告拒绝或裁决任务失效。任务状态与审核状态必须一起判断，不能将 succeeded 等同于“已采信”或“已晋升”。

## 验证与边界

7 项专项测试覆盖普通提案→特权裁决、重试收据、租约过期接管、错误执行者、纠错失效、外来证据、普通 Agent 禁止自采信、heartbeat/retry、来源变化及完成失败的整批回滚；另 1 项真实本机 MCP HTTP 测试验证领取和报告保持 applied=false、召回仍暂停。

这些是可调用工具和本地持久化执行路径，不是已运行的真实 Hermes 消费者、自动查实模型或后台守护进程。还需接入自动阈值策略、提供方执行、Agent 适配与真实业务验证。当前包产物未更新，线上未部署。
