# 持久化反馈与置信度审核

schema v4 追加 knowledge_feedback、review_revisions、review_heads。反馈与审核历史不可覆盖；单一头指针表示最新审核修订。迁移在现有核心迁移事务中追加执行，保留原始知识、旧映射和 L3 采信记录。本轮未操作线上，也未重建旧 pacman 包。

MCP 暴露 knowledge_feedback、knowledge_assess、knowledge_review_get，继续使用服务器解析身份、凭据 scope 上限和实时授权。反馈要求 write，正式审核要求 accept；读取要求 read。API 不能提交 principal_id 或将模型返回的分数自动当成权限。

## 状态与版本

反馈 kind 为 wrong、uncertain 或 helpful，必须给 assertion_revision、理由和 operation_id。只允许对当前知识版本反馈，旧反馈不能追溯修改纠错后的版本。wrong/uncertain 将该修订置为 needs_review，清空已知置信度并暂停默认召回；helpful 只记录意见，不加分、不解除审核，也不自动晋升。

首次进入 needs_review 在同一事务生成 knowledge.verify 任务。相同审核状态下的重复负面反馈保留独立意见但复用任务；同 operation_id 重试复用原收据。任务输入绑定 assertion 和 review 两种版本。人工正式查实或知识纠错后，旧任务会在领取/完成时被识别为 superseded。新反馈周期生成新审核修订和任务，不复活已完成任务。

正式审核必须同时匹配 assertion_revision 和 expected_review_revision，并引用该断言修订上已归档且仍为当前修订的证据。只支持 verified、rejected、needs_review，分数必须是有限 0..1 数值；空证据、外来证据、旧来源、布尔值或 NaN 拒绝。审核者对证据真实性负责，关联证据校验不等于平台已自动查实来源。

置信度目前是具权限审核者明确给出的策略分，不是经过校准的概率，也没有按反馈次数、相同文本或模型自评自动累加。自动证据评分、来源独立性、阈值配置和模型审核仍待实现。

## 召回、晋升和队列

默认 L2/L3 检索排除相应修订的 needs_review/rejected。未审核新修订返回 unassessed、confidence=null，不继承旧修订的分数或负面反馈。min_confidence 是明确的查询条件，指定后只返回当前对应修订已 verified 且达到阈值的记录；未设此条件的 L2 仍允许召回无争议候选，不能把它当成可信结论。

L3 仍使用独立接受版本；该版本被反馈标记待核实后也退出默认召回。核心 accept 阻止将处于审核暂停或拒绝状态的修订重新采信，须先正式解除审核。verified 不自动写 L3，也不绕过现有 accept CAS 和权限。

JobQueue 新增 review 版本引用，确保审核改变会使旧查实任务失效。任务产生与反馈/审核/outbox/收据共用事务，入队失败不会留下半条反馈。这里只实现持久化任务与失效机制，尚无真实 Agent 查实消费者或后台模型执行器，不能把任务入队当作查实完成。

## 验收

9 项审核专项测试覆盖负面暂停、重复反馈去重、正面不抬分、权限、双版本冲突、来源证据检查、纠错隔离、查询分数阈值、任务失效、L3 暂停、原子失败和不可变历史；另 1 项真实 MCP HTTP 测试验证负面反馈退出检索及普通 Agent 无法自授置信度。全仓测试结果见本轮运行记录，不代表生产或真实模型效果。

后续已补 [Agent 查实与裁决工具](verification-agent-tools.md)：支持领取、续约、重试、回报和特权裁决；本地验证通过，但仍无线上真实消费者或自动模型查实服务。

后续已接 [持久化阈值策略](automation-policy.md)：默认正式分数低于 0.65 时自动暂停并查实；阈值可按 scope 配置。分数本身仍来自具权限的正式审核，尚无自动证据评分或模型自评采信。

## 历史知识修订与审核版本对应

修复 knowledge_detail 的历史正文与当前审核混用：指定 assertion_revision 时，review 状态/置信度现在取该知识修订对应的最新审核记录，而非当前 L2 版本。该版本从未审核则仍为 unassessed/confidence=null，不借用其他版本的置信度。这里是“指定知识修订的最新审核”，不是按过去某时刻还原整个数据库或保证该历史知识当前可靠。

knowledge_review_get 同样支持可选 assertion_revision。不传时保持原当前版本返回结构和行为；显式传入时返回该版 assertion_revision/status/confidence，另给 current_assertion_revision 与 selected_review_revision。原 review_revision 始终保持整个审核流的最新版本，继续作为正式写入的并发令牌，不能拿 selected_review_revision 替代。读取旧版不允许对过期知识修订直接正式审核，原版本/权限/证据检查不变。

提取关联记录可通过“查看关联时的知识版本”传递保存的 target_assertion_id/target_revision，打开确切版本而非最新正文。历史详情明确提示当前 L2 版本与所看归档版本不同，正文和对应审核来自同一知识修订；没有改动事实、分数、接受或提取决定。

38 项知识视图/审核/查实专项、243 项前端测试及 1 项实际认证 Web 专项通过，日志 historical-review-tests.txt、historical-review-frontend-tests.txt、historical-review-web-tests.txt。新增案例覆盖历史 verified/0.8 与当前 rejected/0.2 分离、未审核旧版保持空值、全局 CAS 令牌保留且历史写入拒绝、默认调用结构兼容、纯读无写入，以及确切目标版本传递。真实 Web 读取同样验证所选审核与当前审核不混用。

实际浏览器使用虚构只读数据，从提取关联记录打开第 2 版知识，页面提示当前 L2 第 3 版，并显示第 2 版正文及对应审核；截图 artifacts/packaging/historical-review-preview.jpg。临时监听已关闭。没有真实模型、系统安装、线上或 Hermes 访问变更；76 封存产物保持原样，本源码修复尚未打包。

## 知识详情与来源读取的异步隔离

修复知识详情和完整来源先等请求、再创建窗口的竞态。现在先显示本次读取中的窗口并清除旧内容；读取序号、页面 generation、窗口是否打开及是否仍包含原表单共同决定响应能否渲染。后发知识/来源读取、关闭、切页或退出使早期成功/失败失效，不再用迟到响应重开窗口或覆盖新选择。读取失败只显示固定说明，不输出提供方原错误，也不保留旧成功内容冒充最新结果。

知识详情响应核对 assertion_id、显式请求的知识修订和审核对应修订；完整来源核对 source_id、revision 及正文类型。引用或版本错配不显示正文。旧详情的来源/查实按钮在其读取会话失效后不继续发送请求。该隔离不取消服务端已在途的只读请求，也不是浏览器断网或供应商取消功能。

248 项前端测试通过，新增五项覆盖旧成功晚于新选择、关闭/离页后不重开、旧失败不覆盖新成功、新失败清除旧内容、迟到来源不覆盖新知识，以及知识审核/来源修订错配拒绝。日志 artifacts/packaging/knowledge-detail-race-tests.txt。

实际浏览器使用虚构会话和本地受控响应，在知识请求等待时关闭窗口，再放行响应后观察仍为 L2 页面、没有重开；截图 artifacts/packaging/knowledge-detail-race-preview.jpg。临时监听与本次响应放行标记已清理。没有业务数据写入、真实模型、系统安装、线上或 Hermes 访问变更；76 产物未覆盖，本源码增量尚未打包。
