# 旧身份与笔记的运行时解析

`LegacyAccess` 和 MCP 工具 `legacy_resolve`、`note_targets` 为 Hermes 适配建立身份桥梁；没有改动或导入旧 MemoryProvider 插件，不读取家目录配置，不调整线上连接。

旧身份必须同时提供 scope_id、原始 instance_id、kind 和 legacy_id。kind 只支持 entity、fact、relation；精确匹配旧编号，不把名字、相似文本、其他实例的同号对象或数字格式变体当成别名。每次先检查读权限和 scope 状态，再在已提交的同范围批次查询。不需要管理员权限，不向 Agent 开放原始账本正文或管理审计 API。

返回目标 UUID、当前修订和分块序号；事实/关系另外返回 candidate 或采信状态。该接口明确标记 identity_only=true、retrieval_approved=false，解析到对象不等于它值得召回，也不等于获得写入、信任调整或晋升权限。实际内容读取、查询和修改仍须经对应核心接口校验。

一个旧事实可以映射多条分块记录，调用者必须保留 part 顺序；相同文字的分块可能复用同一个断言 UUID，不能按目标 UUID 去重后重建原文。原文始终保留在归档来源中。缺失旧编号返回 NOT_FOUND，不自动创建替代实体或事实。

笔记解析以同源 note_id 读取关联，叠加已批准的迁移处置。historical/retract 隐藏有效目标，补偿恢复前一处置。实体关联采用覆盖层，断言关联保留原导入映射；不会凭笔记标题自动绑定。未决条目仍未决，来源身份解析不等于 Trilium 双向同步已经实现。

验收：6 项运行时专项测试覆盖读权限、撤权、相同编号跨来源隔离、精确键、笔记覆盖层与补偿、失效/撤回范围及重复分块的完整原文重建；另有 1 项真实 MCP HTTP 测试验证认证身份经过接口解析旧实体。没有执行真实核查清单中的任何批准决定。

尚待 Hermes 的 search/probe/related/reason、反馈/信任更新、旧 ID 写入纠错和自动提取钩子。旧 category/min_trust 等参数不能静默忽略；在对应模型落地前不宣称旧 fact_store 已兼容。安装包历史产物未更新。
