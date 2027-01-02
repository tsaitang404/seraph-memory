# Agent 通用记忆接口

通用记忆接口通过 Seraph ToolService 提供，支持 MCP 与原生 `/v1/tools/call`。凭据记录显式启用后，工具目录才向该凭据展示这些接口。项目使用现有的 `scope_id`，调用时必须携带该项目的 ID。

Agent 技能目录使用独立的工具和凭据。[Agent 技能目录](agent-skills.md)

| 工具 | 权限 | 行为 |
| --- | --- | --- |
| `agent_memory_context` | `read` | 返回项目中可召回的 L3 和调用者自己的 L3 固定项，遵守字数预算 |
| `agent_memory_search` | `read` | 默认查询 L3，显式指定 `layer=L2` 可查询当前可召回候选 |
| `agent_memory_save` | `read`, `write` | 一次事务归档提交内容并创建 L2 候选，返回知识和来源的版本 |
| `agent_memory_update` | `read`, `write` | 按断言和接纳版本提交 L2 修订，返回知识和来源的版本 |
| `agent_memory_forget_preview` | `read`, `accept` | 取得撤回影响、当前版本及确认摘要 |
| `agent_memory_forget` | `read`, `accept` | 应用已审阅的摘要和版本，停止正常 L2/L3 召回及固定项召回 |

保存与更新采用现有证据和接纳治理。提交内容作为调用者提供的证据，L3 接纳需要走现有流程。更新已接纳的记录时，已接纳版本仍按原有资格规则参与召回，直到后续治理改变该状态。撤回保留证据、历史和回执，当前候选及已接纳版本都会退出正常召回。文件、外部副本和备份的处置仍走已有流程。

更新提交 `assertion_id`、`expected_assertion_revision` 和 `expected_acceptance_revision`。接纳版本为零表示还没有接纳记录。撤回提交预览返回的 `plan_digest` 和两项版本。出现 `REVISION_CONFLICT` 时要重新读取并确认。保存、更新和撤回均需稳定的 `operation_id`。同一 Seraph 主体通过不同渠道重试相同命令时返回原回执，变更请求须使用新操作 ID。成功写入的原生 outbox 事件带有首次写入渠道，重试沿用原记录。

## 可信渠道与项目

受信主机在原生 `--credentials` 私有配置中，为通用记忆凭据填写 `sha256`、`principal_id`、`scope_ids`、`expires_at`、`permissions` 和 `agent_memory_channel`。`scope_ids` 必须恰好包含一个现有项目。渠道为 `hermes` 或 `magpie`。为同一主体和项目配置两条渠道时，使用彼此独立的密钥及相同的权限上限。服务将凭据上限与主体的实时项目授权取交集。调用参数和转发标签不能设置主体、项目授权或渠道归因。

普通客户端由经过身份校验的 Magpie 入口使用其专用上游凭据。原生记忆引擎插件使用独立的 Hermes 渠道凭据。Seraph 验证上游凭据持有人。网关必须独立保证调用者到该凭据的一对一映射，未经隔离验收的共享 Library 不具备启用条件。既有 Hermes 实例试点凭据继续遵守原有工具白名单。通用记忆凭据仅能调用本页工具。

## 本地验收与回滚

在隔离执行机上运行 `PYTHONPATH=tests python -m unittest -q test_agent_memory`。夹具为原生 HTTP 和 MCP 客户端签发独立的合成凭据，验证目录、默认 L3、项目隔离、同主体授权与幂等、版本冲突、撤回、渠道审计和失败回滚。夹具覆盖 ToolService 侧的两条传输路径。实际 Magpie 入口的身份路由、网络隔离和目标插件接入沿用独立验收卡。

回滚入口时移除对应通用记忆凭据并按原流程更新隔离监听。现有工具、凭据格式和数据库结构无需迁移。若已产生写入，原生证据、候选和撤回记录按既有治理流程处理。
