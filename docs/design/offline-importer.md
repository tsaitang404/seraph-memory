# 离线迁移器与本地验收

日期：2026-11-29。入口：`scripts/migrate_offline.py`；应用接口：`seraph_platform.importer.OfflineImporter`。本次只处理本地源文件和独立目标库，没有连接 soul、Trilium 或模型，没有修改线上服务，也不触发 Git 推送。

## 当前实现范围

支持从旧 Seraph/Hermes SQLite 只读快照或原始格式 JSON 导入实体、事实、关系、fact_entities、note_map，以及另行导出的 Trilium 笔记 JSON。不是读取线上库的命令，不带 SSH/HTTP 或自动获取令牌功能。

首次导入必须选定一个空的独立 scope。一个稳定的 instance 标识绑定一份不可变快照与一个 scope；重复导入同一内容返回同一批次和对象，行顺序变化不产生新对象。输入内容改变时明确返回 `IMPORT_SOURCE_CHANGED`，不会覆盖原映射、自动新建替代 scope 或悄悄进行增量迁移。增量批次/逐批反向补偿尚未实现。

所有导入知识保持 L2 候选，没有 L3 接受记录。旧 trust_score、别名、类别、标签、时间和其他原始字段保存在批次原始账本和来源修订中，不伪造为新政策评分或已验证证据。实体名称、类型和可接受长度的人工描述进入原生实体；别名尚未接入原生消歧器。

## 持久映射

schema v2 通过 `migration_v2.sql` 从平台 v1 做追加升级，原 `schema.sql` 不变；在一个事务中保存迁移摘要并升级版本。升级失败回滚至 v1，不删除旧平台数据。旧 Hermes 数据库仍只作为只读输入，绝不能作为 PlatformStore 目标库自动升级。

- `import_batches`：instance、scope、完整输入摘要、导出级元数据、状态、原生数据基线摘要和对账结果。
- `import_items`：每条输入的类别、旧 ID、原始 JSON、摘要、导入/待复核/排除状态及原因码；克隆路径和重复行同样逐条记账。
- `legacy_refs`：旧 entity_id、fact_id、relation_id、noteId 到原生 entity/assertion/source 的持久映射；包含拆分 part，可在进程重启后查询。
- `trilium_notes`：noteId、已提供的原始笔记来源、所有克隆路径/父级变体和是否实际导出了正文。
- `trilium_bindings`：noteId 到既有实体/断言的绑定；不按笔记标题重新创建实体。
- `legacy_fact_entity_links`：保留旧事实与实体的出现关联，不把“提到实体”伪造为带语义谓词的关系。

同一语义关系的多个旧 relation_id 复用一个原生 assertion_id，同时保留各旧记录映射、原始行来源和关联 fact 来源。旧 ID 的外部键包含 source instance 的摘要，避免不同旧库相同整数 ID 被错误合并。

## Trilium 笔记规则

导出可用 noteId 字典或笔记数组。数组中同 noteId、同内容但不同 parentNoteIds/路径的条目视为克隆：复用一个笔记映射，所有原始路径保存在账本和 variants。相同 noteId 内容冲突则在预检查时拒绝整批，不猜测哪个版本最新。

绑定优先使用 note_map、实体已有 noteId、笔记显式 entityId/factId；`syncKey + entityType` 可识别实体，`syncKey` 与明确 note_map 一致可识别事实。其他未分类 syncKey、矛盾属性、多实体绑定或缺失旧对象进入复核。不能通过标题相似度绑定。

HTML、人工正文、原始属性和附件引用作为源 JSON 原样归档，不执行笔记代码，不把所有笔记超链接当作知识关系。没有导出正文的 note_map 明确计入 notes_without_export；附件未提供内容时列为待复核，工具不会从线上下载缺失附件。仅保留附件引用不等于附件字节已迁移。

事实超过 16,000 字符按顺序分块，旧 fact_id 映射到各 part，note_map 绑定全部对应断言；完整原始文本仍存原始行。单条原始行最多 1 MB，原生 source 仍受核心 500 KB 限制，超出原生处理限制的记录保存账本并标为待复核，不截断成成功记录。超过账本归档上限则整批预检查失败。

## 幂等、事务与对账

批次应用是一个外层事务，逐条处理使用 SAVEPOINT；预检查/进程中断/非预期异常不留下半批对象。可预期的数据缺项保留为待复核项，其他合格记录可以完成导入。同一输入的并发导入由数据库写事务和唯一约束裁决，返回相同批次。

对账不只比较数量：

1. 按 entity/fact/relation/fact_entity/note_map/note 分别核对输入 = imported + review + excluded。
2. 重新计算每条原始记录及整份排序输入摘要，包括导出级元数据，发现遗漏/删除/篡改。
3. 比较核心修订、来源、证据、事件、旧 ID 映射和笔记绑定的基线摘要，发现导入后修改。
4. 执行外键检查；逐条审计使用分页 items，默认不打印原始私人正文。

报告中的 committed 只表示离线目标事务提交，不代表线上可切换；`local_only=true`、`ready_for_cutover=false` 明确保留这一边界。plan 的状态为 planned，临时批次不会成为正式目标批次。

## 回滚语义

回滚恢复的是独立导入范围的可用性基线：把批次标为 rolled_back，核心读写、幂等回放与队列调用均拒绝访问该 scope；取消尚未领取的任务并增加 fencing token。不可变历史、来源、旧 ID 和账本保留供审计，不做物理删除，不改变其他 scope 或授权记录。

以下情况拒绝回滚，并在同一事务中保持当前状态：原始账本/映射被篡改，出现后续核心修改或 L3 接受记录，或者任何任务已经领取执行。这样不会声称已撤销未知 worker/外部副作用。重复回滚返回同一结果；重复导入不能悄悄重新激活已回滚批次。

这不是线上服务切换回滚，也不是把任意混合业务库恢复到备份。当前不支持将导入混入已有业务 scope 后只删除部分实体；需要增量切换与补偿回放时必须另行实现。

## 本地使用

以下路径及 ID 是占位；目标父目录应已存在，源应为明确选定的本地一致性快照。

先仅做临时计划，结束后自动回滚并移除临时库。安装包提供同等的 `seraph-memory-migrate` 命令；可用 `--scratch-dir` 指定已存在的临时父目录，默认使用系统临时目录：

```sh
python3 scripts/migrate_offline.py plan \
  --legacy-db artifacts/source-copy.db \
  --notes-json artifacts/trilium-export.json \
  --instance soul-seraph
```

原始 JSON 可改用 `--export-json`，结构为 `entities / facts / relations / fact_entities / note_map / notes`，前两类必需。已有 `prototype/data/imported.json` 是脱敏展示格式，不是正式迁移源，不能直接替换原始导出。

显式初始化新的本地目标，保存输出的 principal_id、scope_id（只是身份 ID，不是访问令牌）：

```sh
python3 scripts/migrate_offline.py init \
  --database artifacts/platform-local.db \
  --workspace 个人空间 --owner 本地管理员 --scope 离线导入
```

随后使用真实返回 ID 导入：

```sh
python3 scripts/migrate_offline.py import \
  --database artifacts/platform-local.db \
  --principal PRINCIPAL_ID --scope SCOPE_ID --instance soul-seraph \
  --legacy-db artifacts/source-copy.db \
  --notes-json artifacts/trilium-export.json

python3 scripts/migrate_offline.py reconcile \
  --database artifacts/platform-local.db --principal PRINCIPAL_ID --batch BATCH_ID

python3 scripts/migrate_offline.py items \
  --database artifacts/platform-local.db --principal PRINCIPAL_ID --batch BATCH_ID --limit 100

python3 scripts/migrate_offline.py rollback \
  --database artifacts/platform-local.db --principal PRINCIPAL_ID --batch BATCH_ID
```

CLI 是可信本地管理工具，不提供网络认证。不能把外部请求中的 principal_id 直接包装为 Session。程序接口 `items(..., include_record=True)` 可按明确授权读取原始账本，CLI 默认只输出审计元数据，不打印来源全文。

## 本地验收

新增测试位于 `tests/test_offline_importer.py`，使用自建 SQLite 和合成 Trilium 导出，覆盖持久映射、克隆、多个来源的关系合并、长事实、缺失正文/附件、重复属性冲突、重排/并发幂等、逐项对账、篡改检测、失败事务、v1 追加升级及升级失败恢复、命令行 import/reconcile/rollback 往返。

另有 700 条合成输入的导入、复用和回滚验证。只读源库校验确认输入文件字节未变；所有临时库均建在项目 artifacts 下并自动清理。未用真实线上源库验证，也未执行完整真实附件迁移或线上切换。

运行：

```sh
python3 -m unittest discover -s tests -p 'test_offline_importer.py' -v
python3 -m unittest discover -s tests -p 'test_*.py' -q
node --test --test-reporter=dot prototype/*.test.mjs
```

本次结果：新增离线迁移专项 27 项通过，Python 全部 95 项通过，原型模型 78 项通过，总计 173 项。现有线上入口文件差异检查为空；本地验证未推送远端。

## 真实旧笔记的目录角色

当旧库没有 note_map 且事实笔记只有数字 syncKey 时，可以给 plan/import 指定 `--fact-note-root NOTE_ID` 或 `--entity-note-root NOTE_ID`。这些 ID 必须是导出内已有的目录，不按名称搜索或新建。角色只用于解释旧同步键，写入批次元数据及输入摘要，不修改原始笔记属性。嵌套的显式角色目录覆盖祖先路径；跨不同角色克隆而无法确定的笔记进入复核。目录缺失则预检查失败。

Trilium 的 book 节点只需保留目录结构与属性，没有正文不应误报为附件遗漏。对真正缺失内容的文件/图片节点仍保留待复核提示。
