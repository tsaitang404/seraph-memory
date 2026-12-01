# 固定加载知识引用

这是常驻摘要的依据层，不是另一套知识图谱。Core 52 的模型生成后端见 resident-summary.md，页面生成和自动上下文加载仍分阶段实现。平台保存当前调用者明确选中的 L3 身份及版本引用，组合上下文时实时读取已有知识；不复制断言、不生成独立证据、不写 Agent 文件。后续持久模型摘要应绑定这些依据，并复用当前失效检查。

Core 51 增加 context_pin_revisions / context_pin_heads。每个 scope 和 principal 独立，修订连续追加、禁止更新/删除，头引用采用延迟外键；新迁移与历史版本校验同一事务。历史正文仍在原知识表，引用清单只保存 ID 和版本。

`context_pins_set` 接受最多 20 条 `{assertion_id, assertion_revision, acceptance_revision}`，每个 ID 一次，需 read/write、expected_revision、理由和稳定 operation_id。只能选当前仍可正常召回的既有 L3 版本；候选、过期、来源失效、迁移隔离、冲突或采信版本错配均不通过，不靠选择操作授予 accept。空清单清除当前选择但保留原历史。命令、清单、头、操作回执和 outbox 同事务；最后事件失败全部回滚。

`context_pins_get` 读取当前调用者的清单，或明确 selection_revision 的不可变历史；不存在时返回 revision=0，不隐式建记录。没有 principal_id 参数，管理员也不能借此读取另一个调用者的私有选择。元数据读取标记 current_eligibility_checked=false，不能据此宣称旧版本现在可用。旧操作回执只是原命令结果，重放不会覆盖后来清单；重放仍重新检查 read/write。

`memory_context_build` 默认 include_pins=true，在画像之后、L1 工作缓存之前装入有效固定 L3。每次调用复用 Retrieval 的来源、迁移、时间、审核、撤回与结构冲突保护，再核对准确知识版本和采信版本。L2 新草稿不替换原 L3 接受版；采信指针或其修订变化时不静默换到新版本。失效项仅返回 PIN_STALE_OR_UNAVAILABLE 和已知版本引用，不输出旧正文，不改写或自动清除原选择。关键词不匹配也可装入有效固定项；与普通查询按 `(assertion_id, revision)` 去重，保留准确 L2/L3 双版本。

固定项同样受完整条目字符预算约束；没有借固定加载绕过容量、授权、凭据掩蔽或召回保护。include_pins=false 完全跳过该清单。接口不返回其他调用者选择，不产生模型、提取、向量或晋升任务。私有选择事件从共享检索与 Trilium 知识水位中排除，不因修改个人固定项使公共知识分页或同步失效。

L1 页面支持固定加载开关、条目标记、失效说明和清单管理；Agent 仍可通过同一组工具维护。没有生成摘要、自动刷新采信引用、启动后台任务或修改现有隐式 L3 prefetch。

本地证据：

- 提取/知识相关旧 Schema 夹具按真实历史范围去掉 51 表，并继续检查旧迁移失败回滚和原数据；未放宽业务断言。整仓后端 1541 项运行、1529 项通过、12 项可选环境跳过（ResourceWarning 按错误处理），前端 257 项全部通过。
- 另补 1 项非空固定清单受保护恢复测试：三版选择、原回执、私有归属均保留，恢复发布的普通读取先被阻断，明确恢复后可读，原封存文件摘要不变。该新增测试晚于整仓启动，单独记录，不计入前述 1541。
- 真实封存 78 包创建 Core 50 的合成来源、私有画像、工作缓存、人工采信和非空审核历史，当前源码升级到 51：同 inode、140 张原非元数据表全部行摘要不变，仅新增两张清单表。原知识和组合仍可读，完整性/外键正常，旧 78 代码重新打开 51 明确拒绝；这不能阻断升级前已打开的旧连接，未来升级仍须停掉旧宿主。
- 实际浏览器只使用本地虚构资料与模拟会话，验证固定项在无匹配关键词时装入、失效正文省略、关闭固定加载后不装入。截图 fixed-context-preview.jpg。临时服务及数据库已清理。认证 HTTP/MCP 专项另行验证原身份和范围约束。

证据位于 artifacts/packaging/core51-full-python-tests.txt、core51-full-frontend-tests.txt、context-pins-interface-tests.txt、context-pins-restore-tests.txt 和 context-pins-core51-compatibility.json。78 源码/安装包不变；没有系统安装、真实模型、线上或 Hermes 访问变更，Core 51 新包尚未构建。


## L1 固定清单管理

“固定加载知识”入口复用现有 L1 页，打开时调用只读 context_pins_inspect。该接口在一个事务内返回调用者当前选择、准确版本及仍可正常召回的纯文本；失效项只给引用，不泄露旧正文。输出 schema 为 seraph.context-pins/1，固定 read_only/current_eligibility_checked=true、knowledge_changed/host_files_changed=false。它不输出原来源全文或复制另一份知识。

管理界面显示当前读取版本和顺序，可移除、上移/下移，通过 memory_search(layer=L3) 按关键词分页选择现有已接受知识。同一 ID 的新采信版本只能明确选择后替换原位置；不会按名称创建对象、重复加入或把 L2 候选变成固定已接受知识。失效项必须移除或明确更新后才能保存。清单无变化时不产生多余修订。

修改理由、完整清单预览和确认保存是分开的步骤。第一次提交冻结 references、expected_revision、reason 和 operation_id；含糊响应仅可原样重试，其他编辑保持冻结。版本/资格/权限等明确失败停止旧确认并要求重读；错配回执不显示成功。成功也只说明原操作已记录，要求重读当前清单，不能把历史幂等回执冒充后来没有新修改。空清单保存保留全部历史和原知识。

页面/空间退出或对话框关闭后忽略迟到读取；理由或草稿改变后旧确认失效，重新渲染后的旧移除/排序回调不能操作新的索引位置。查询变动或失败会清除旧查询结果及失效选择回调。正文用纯文本展示，不进入浏览器持久存储；未配置模型也能管理固定引用。

本地验收：13 项管理组件测试，整套前端 270 项通过；53 项核心/来源隔离/恢复/HTTP/MCP 及资源专项通过，另 2 项真实 Cookie/CSRF Web 专项验证管理写入、实时失效检查和静态资源。该阶段未重复整仓后端回归，也未修改 51 迁移。日志 context-pins-management-frontend-tests.txt、context-pins-management-tests.txt、context-pins-management-web-tests.txt。

实际浏览器在仅本地的虚构资料/模拟会话中走通移除失效项、搜索选择已有备份知识、理由预览、确认保存，整页刷新后读取到清单第 2 版和两条有效引用。截图 artifacts/packaging/context-pins-management-preview.jpg。模拟浏览器会话不证明线上认证，真实认证边界由独立 Web 专项覆盖；临时服务和合成库已清理。没有真实模型、系统安装、线上或 Hermes 访问变更，新包尚未构建。
