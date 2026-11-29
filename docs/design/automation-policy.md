# 持久化查实阈值策略

schema v5 追加 automation_policy_revisions 与 heads，保留每次策略的完整值、修改者、理由和操作 ID；历史不可覆盖。每个 scope 独立设置，权限和原有 Hermes 访问路径不变。

当前真正执行的字段只有 auto_verify 与 verify_below。默认值为 true、0.65，来源标记 defaults-v1、revision=0，不在读操作中隐式写库。管理员通过 automation_policy_configure 提交完整配置、expected_revision、理由和 operation_id；重复原请求复用收据，旧版本或额外字段拒绝。auto_verify 必须是布尔值，阈值为有限 0..1 数值。automation_policy_get 可由同范围有读权限的 Agent 查询。

## 已自动执行的检查

每次正式 KnowledgeReview.assess 提交 verified 时，同一事务运行阈值检查。分数低于当前 verify_below，则追加 needs_review 修订、暂停召回并入队查实；原审核分数保存在历史中，不静默覆盖证据。任务仍绑定知识版本和新审核版本。

这是采信权限内部的保守检查，不要求给审核者新增 write 权限。它只能暂停，不能提高分数、清除争议、修改实体身份或写 L3。普通 Agent 不能通过修改策略绕过采信权限。

关闭自动检查不会清除已有审核暂停；wrong/uncertain 反馈始终仍会要求查实。显式正式审核可以在关闭自动检查后给出低分 verified，检索仍可通过 min_confidence 做调用方筛选。低分和错误不是同一个概念，系统不把它们暗中互换。

尚无分数、已拒绝或已待核实的修订不会在重复扫描中无休止产生任务。unknown 保持 unknown，不默认赋分、不据此晋升。正式审核分数相同但知识已更改时，不沿用旧审核。

## 策略变更后的已有记录

automation_evaluate 以最多 100 条一页扫描当前断言，按稳定 UUID 排序，返回 has_more/next_after；需 read+write。每页在同一事务内读取策略并检查当前修订。已暂停记录重复扫描不新建任务。

新阈值不会在配置请求中无限扫描全库；对历史记录须调用扫描工具逐页处理。尚无后台调度器自动续扫、提供方模型或定时消费者。页面原型设置未连接此持久化接口，不能声称界面保存已改变服务策略。

## 尚未开放的自动动作

自动晋升现已使用独立的来源/身份核实与晋升策略，详见 [受约束晋升](guarded-promotion.md)，不把两个 source UUID 或相同转述当成独立证据。本查实配置仍只接收自身支持字段，晋升使用 promotion_policy 工具配置。自动调整实体/关系及真实质量评测仍待完成，不将现有模块称为完整自动记忆引擎。

## 验证

7 项专项测试覆盖默认规则、审核自动触发、持久化与重开、幂等/CAS、管理员权限、关闭后保留争议、升高阈值扫描、未知分数、非法值和 accept-only 审核者；另 1 项真实 MCP HTTP 测试覆盖配置权限及读回。历史 pacman 包未更新，未部署到 soul。
