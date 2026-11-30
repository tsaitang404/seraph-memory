# Cloudflare Workers AI Embedding 接入

2026-11-30，用户要求在 OpenAI API 本月额度不可用期间先使用 Cloudflare 免费额度。
已用 soul 安装的 seraph-memory 0.3.0-13 验证成功，不需修改适配器或再次升级包。
总结/提取保持原 Hermes 模型配置；仅替换 Embedding。

## 实际配置

- 端点：Cloudflare 账户下的 `/client/v4/accounts/<account_id>/ai/v1`，使用
  [官方 OpenAI 兼容 Embedding 接口](https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/)。
- 模型：`@cf/baai/bge-m3`，实际验证 1024 维；配置 batch_size=16、timeout=15。
- 凭据引用：`secret://models/cloudflare-workers-ai`。完整盘点现有用户令牌后，
  复用已有 Workers AI 专用令牌，账户范围为 CrossFire，具备 Workers AI Read/Write，
  原期限不变。没有创建、轮换或扩大令牌权限，也没有部署 Worker、Gateway 或 Vectorize。
- 通过已解锁的既有保险库服务在 soul 内部取用保存值，与 Cloudflare 当前令牌
  ID 验证匹配；未把令牌、保险库内容或认证会话导出到聊天、本地工件或 Git。

## 免费额度边界

[官方计费](https://developers.cloudflare.com/workers-ai/platform/pricing/)为账户每日
10000 Neurons 免费额度，UTC 00:00（北京时间 08:00）重置。它与同账户其他
Workers AI 应用共享，不是每个令牌或 Seraph 独享。

只读查完账户订阅（共 5 条、1 页），没有 Workers Paid；R2 Paid 是其他产品，
不能当作 Workers Paid。当前 Workers Free 路线在免费额度耗尽后拒绝请求，
没有开通付费套餐、预付费 Gateway 或自动付费后备。不得把账户以后升级付费
套餐后的超额收费也描述成仍会自动免费封顶；变更套餐时需重新核实这一边界。

## 实际验收

直接由安装版 ModelTransport 发出一次请求，三条文本全部为虚构中文内容。
HTTP 200，OpenAI 兼容响应包含 data/model/object，model 精确匹配；三条向量
均为 1024 维、数值有限。相关句余弦相似度 0.622794，无关句 0.274773。
这只是中文语义冒烟验证，不等于整个真实知识库的检索质量或生产晋升验收。
没有真实记忆外发、没有客户端自动重试、没有追加语言模型调用。

## soul 状态与正式迁移边界

已按原生配置契约保存迁移所需的配置和运行时秘密映射：

- `/home/joy/.local/state/seraph-memory/model-configuration.json`：模型元数据和引用。
- `/home/joy/.local/state/seraph-memory/model-secrets.json`：仅服务用户可读的运行时凭据。

目录 0700，文件 0600，属主 joy；秘密属于运行状态，不能以明文加入 chezmoi/Git。
这里保存的是待导入元数据和认证运行状态，按本机约定归入 XDG_STATE_HOME，
不是将应用静态配置一律放入 state；正式生效模型配置仍以数据库版本记录为准。
没有新增 chezmoi 或 lostfiles 忽略规则。
语言凭据仍复用现有 Hermes 提供商，不修改 Hermes 原有配置或环境文件。
缓存中的临时凭据副本已清理。没有系统配置修改，因而没有新的 etckeeper 配置提交。

这些是正式迁移待导入的模型配置：生产原生平台数据库尚未创建或写入模型记录，
Hermes/旧 API 尚未切换，不能把本阶段称为整个平台已经迁移完成。
后续使用真实冻结输入导入，再将此配置写入目标 scope 的 ModelConfiguration，
服务和 worker 均显式引用同一秘密映射；待核实来源继续禁止自动处理及回写。
不把 1024 维 BGE 向量伪装成旧 1536 维 OpenAI 向量。将来切换模型使用新的
embedding_generation 并重建向量，不自动在下月切回或混用向量空间。

证据位于私有 artifacts/target-validation/formal-migration/workers-ai：
existing-token-inventory.bounded.json、account-plan-model-schema.bounded.json、
existing-credential-reuse-result.json、synthetic-embedding-acceptance.json、
prepared-model-state.json、integration-summary.json、postflight.json。
初次 urllib 盘点未在本地观察期限内返回，不能当作“无既有令牌”或网络完全不可达；
后续有明确总超时的只读查询已完成用户令牌全页盘点。账户令牌列表仍为 403，
保留未知覆盖，不声称穷举了所有账户令牌。复用的既有专用身份已单独验证匹配。
超时诊断进程已核实结束，未停止业务进程。
