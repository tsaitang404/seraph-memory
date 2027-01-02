# Agent 技能目录

Agent 技能向项目内授权的客户端提供已批准的 `SKILL.md` 和文本附件。它沿用 Hermes 与 Trilium 的文档绑定、来源历史和同步回执。Processing Skill 仍通过 `skill_*` 为 Seraph 的压缩、提取和核验提供版本化指令，两套工具各自管理自己的版本。

## 凭据与工具

在服务的受信凭据文件中，为一名现有主体和一个 `scope_id` 加入独立记录。沿用 `sha256`、`principal_id`、`scope_ids` 与 `expires_at`，并明确填写 `permissions` 和 `agent_skill_tools`。只读 Magpie 入口可仅授予 `read` 和 `get_skill`。按实际需要为提案者与独立审批者配置各自的白名单。工具可见性还受主体的实时项目权限和管理员身份限制。

| 工具 | 所需权限 | 用途 |
| --- | --- | --- |
| `get_skill` | `read` | 省略参数时返回首批目录。提供 `name` 时读取 `SKILL.md`，可用 `file` 指定附件 |
| `agent_skill_list`、`agent_skill_search` | `read` | 分页列出已批准技能，按名称子串搜索 |
| `agent_skill_get`、`agent_skill_history`、`agent_skill_version_get` | `read` | 读取当前版本、历史版本元数据或指定历史版本的文件 |
| `agent_skill_register` | 管理员及 `read`、`write`、`accept` | 从已有且已对齐的 `SKILL.md` 绑定显式注册第 1 版 |
| `agent_skill_proposal_base`、`agent_skill_propose` | `read`、`write` | 读取版本基线，提交更新或历史回滚提案 |
| `agent_skill_proposals`、`agent_skill_proposal_get` | `read` | 查阅自己的提案。管理员可查阅其他提案，列表须显式指定 `review_all=true` |
| `agent_skill_decide` | 管理员及 `read`、`write`、`accept` | 由另一主体按已查阅的摘要批准或拒绝提案 |
| `agent_skill_feedback` | `read`、`write` | 针对已批准版本提交 `helpful`、`needs_revision` 或 `unsafe`。同一主体、版本仅记录一次 |
| `agent_skill_outcome_record` | `read`、`write` | 用稳定执行 UUID 向准确的批准版本提交 `succeeded`、`failed` 或 `unknown`。上报口径见 [运营统计](observability.md#agent技能经验与-mcp) |

`get_skill` 从凭据推导项目，接受 Magpie 形态的可选 `name`、`file`，通过 MCP 返回原样文本。目录返回包含 `items` 与 `next_after` 的 JSON 文本，继续分页可授权使用 `agent_skill_list`。原版 Magpie 通过配置的上游 MCP 路由使用带路由前缀的 `get_skill`。其余 Agent 技能工具显式接收 `scope_id`。通用记忆凭据、实例渠道凭据、旧 HTTP 和其他原生工具继续使用各自的权限入口。

## 注册、提案与同步

1. 确认现有文档同步基线已对齐。管理员将绑定 ID、文档与来源的精确版本、可选附件和稳定的 `operation_id` 提交给 `agent_skill_register`。普通文档同步只更新该绑定的历史，目录随显式注册和审批更新。
2. 提案者通过 `agent_skill_proposal_base` 获取技能、文档基线和来源版本。普通提案携带完整正文和可选的完整附件列表。省略附件列表会沿用当前批准版本的附件，空列表会移除附件。历史回滚提案只提供早于当前版本的 `target_revision`，内容和附件取自该批准版本。
3. 独立管理员读取 `agent_skill_proposal_get`，通过 `agent_skill_decide` 提交 `plan_digest`、决定和稳定的 `operation_id`。批准时再次核对当前版本、来源使用状态、同步冲突和未结投递。冲突应通过已有文档流程解决，再重新读取基线和提案。拒绝保存决定，回滚批准则追加新版本并保留历史。
4. 新批准的正文进入原文档同步流程，由已有 worker 针对本地文件和 Trilium 执行投递。技能版本回执证明平台完成批准。端点投递是否成功应读取原同步回执。附件随技能版本保存在项目内，经接口按精确相对路径读取。文档同步仍以已有的 `SKILL.md` 绑定为单位。

附件上限为 32 个、每个 65,536 UTF-8 字节，正文和附件合计最多 120,000 UTF-8 字节。路径区分大小写，禁用绝对路径、路径穿越、隐藏路径段、重复名称、大小写冲突及文件和目录前缀冲突。文本使用现有文档的敏感内容检测。读取附件不访问任意本地文件。审批、投递和反馈使用现有操作回执与审计事件，事件只带元数据。

## 本地验收和回滚

`PYTHONPATH=tests python -B -m unittest -v test_agent_skills` 使用双项目、独立主体和合成文档检验接口。schema 104 增加技能版本和审核历史表，升级保留现有同步绑定，既有绑定的首次发布继续走显式注册。

运行时可撤下独立技能凭据并重新加载服务配置，以关闭访问并保留审计历史。已批准技能内容可使用独立审批的历史回滚提案。升级前按现有流程保存一致快照。若需恢复至旧 schema，先在隔离环境核验备份恢复，再按部署流程恢复对应的旧代码和升级前快照。数据库恢复的时间点会影响升级后产生的记录。
