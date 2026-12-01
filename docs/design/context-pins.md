# 固定加载知识引用

这是常驻摘要的依据层，不是另一套知识图谱或已完成的模型摘要。平台保存当前调用者明确选中的 L3 身份及版本引用，组合上下文时实时读取已有知识；不复制断言、不生成独立证据、不写 Agent 文件。后续持久模型摘要应绑定这些依据，并复用当前失效检查。

Core 51 增加 context_pin_revisions / context_pin_heads。每个 scope 和 principal 独立，修订连续追加、禁止更新/删除，头引用采用延迟外键；新迁移与历史版本校验同一事务。历史正文仍在原知识表，引用清单只保存 ID 和版本。

`context_pins_set` 接受最多 20 条 `{assertion_id, assertion_revision, acceptance_revision}`，每个 ID 一次，需 read/write、expected_revision、理由和稳定 operation_id。只能选当前仍可正常召回的既有 L3 版本；候选、过期、来源失效、迁移隔离、冲突或采信版本错配均不通过，不靠选择操作授予 accept。空清单清除当前选择但保留原历史。命令、清单、头、操作回执和 outbox 同事务；最后事件失败全部回滚。

`context_pins_get` 读取当前调用者的清单，或明确 selection_revision 的不可变历史；不存在时返回 revision=0，不隐式建记录。没有 principal_id 参数，管理员也不能借此读取另一个调用者的私有选择。元数据读取标记 current_eligibility_checked=false，不能据此宣称旧版本现在可用。旧操作回执只是原命令结果，重放不会覆盖后来清单；重放仍重新检查 read/write。

`memory_context_build` 默认 include_pins=true，在画像之后、L1 工作缓存之前装入有效固定 L3。每次调用复用 Retrieval 的来源、迁移、时间、审核、撤回与结构冲突保护，再核对准确知识版本和采信版本。L2 新草稿不替换原 L3 接受版；采信指针或其修订变化时不静默换到新版本。失效项仅返回 PIN_STALE_OR_UNAVAILABLE 和已知版本引用，不输出旧正文，不改写或自动清除原选择。关键词不匹配也可装入有效固定项；与普通查询按 `(assertion_id, revision)` 去重，保留准确 L2/L3 双版本。

固定项同样受完整条目字符预算约束；没有借固定加载绕过容量、授权、凭据掩蔽或召回保护。include_pins=false 完全跳过该清单。接口不返回其他调用者选择，不产生模型、提取、向量或晋升任务。私有选择事件从共享检索与 Trilium 知识水位中排除，不因修改个人固定项使公共知识分页或同步失效。

页面只新增固定加载开关、条目标记和失效说明；清单编辑仍先通过上述 Agent 工具，后续需补管理界面。没有生成摘要、自动刷新采信引用、启动后台任务或修改现有隐式 L3 prefetch。

本地证据：

- 提取/知识相关旧 Schema 夹具按真实历史范围去掉 51 表，并继续检查旧迁移失败回滚和原数据；未放宽业务断言。整仓后端 1541 项运行、1529 项通过、12 项可选环境跳过（ResourceWarning 按错误处理），前端 257 项全部通过。
- 另补 1 项非空固定清单受保护恢复测试：三版选择、原回执、私有归属均保留，恢复发布的普通读取先被阻断，明确恢复后可读，原封存文件摘要不变。该新增测试晚于整仓启动，单独记录，不计入前述 1541。
- 真实封存 78 包创建 Core 50 的合成来源、私有画像、工作缓存、人工采信和非空审核历史，当前源码升级到 51：同 inode、140 张原非元数据表全部行摘要不变，仅新增两张清单表。原知识和组合仍可读，完整性/外键正常，旧 78 代码重新打开 51 明确拒绝；这不能阻断升级前已打开的旧连接，未来升级仍须停掉旧宿主。
- 实际浏览器只使用本地虚构资料与模拟会话，验证固定项在无匹配关键词时装入、失效正文省略、关闭固定加载后不装入。截图 fixed-context-preview.jpg。临时服务及数据库已清理。认证 HTTP/MCP 专项另行验证原身份和范围约束。

证据位于 artifacts/packaging/core51-full-python-tests.txt、core51-full-frontend-tests.txt、context-pins-interface-tests.txt、context-pins-restore-tests.txt 和 context-pins-core51-compatibility.json。78 源码/安装包不变；没有系统安装、真实模型、线上或 Hermes 访问变更，Core 51 新包尚未构建。
