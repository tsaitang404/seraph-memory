# Trilium 完整范围与缺正文保留

旧真实试验副本包含 932 篇笔记，采集入口只有实体、事实两个既有分支，
不能代表整个知识图谱根。最新只读核对发现根下还有地图、配置、另一个
目录和关系图四个分支；真实图谱迁移应核对全根及跨路径克隆，不能继续
拿旧两分支报告声称全量。具体 ID 与计数留在私有
artifacts/target-validation/trilium-whole-graph-coverage.json。

一篇既有文本笔记的元数据可读，但正文接口返回 500，明确指出 blobId
为 null。现有 MCP 关系搜索会因尝试读取它而整体失败；搜索失败不是零结果，
元数据核对改用原有 ETAPI 身份，未创建替代认证或笔记。正式采集前仍须
重新核实全部分支、缺正文条目与审核漂移，不把当前观察当最终冻结快照。

## 采集行为

capture_migration_snapshot.py 默认仍在正文缺失时中止；新增显式参数
--retain-unavailable-content 才允许保留可读元数据及 captureContent 异常。
仅接受元数据读取成功后的内容 404，或 500 中与当前 noteId 完全一致的
已知 null-blob 错误。其他 500、认证失败、重定向问题、超限或错误正文均
中止，不统一降级。HTTPError 响应亦关闭，不留下读取连接。

缺正文记录没有 content 字段，绝不填入空字符串；真正可读的空字符串
仍原样保留。二次读取比较包含异常状态，缺陷恢复/恶化也会使本次采集
漂移失败。私有封印清单与非秘密摘要增加 unavailable_content_retained
计数，不能把这些条目算成正文已无损导出。

文本、代码、noteMap、relationMap、search、render 读取原始 UTF-8 正文，
保留地图布局等原文，不擅自转为普通事实。图像/文件及附件二进制仍不在
此 JSON 采集能力内；出现此类数据须完整单独保全并对账，不能因已有元数据
就宣称附件完整迁移。超出导入器行/来源长度限制也不得截断以通过门禁。

使用的现有公开读取接口对应固定构建的
[ETAPI 规范](https://raw.githubusercontent.com/TriliumNext/Trilium/d83d7151f1c6d4292be88d8d34008f409b252f7f/apps/server/src/assets/etapi.openapi.yaml)。
上限内元数据搜索不等于跨系统冻结；最终仍须先完成已批准维护窗口中的屏障。

## 导入与审核边界

既有导入器能原样归档 captureContent 元数据并将缺正文条目标为
NOTE_CONTENT_NOT_EXPORTED review，回滚本条的身份绑定，不创建空正文知识；
重复导入保持幂等。它不会因此自动恢复丢失内容、批准身份或建立采信版本。
正式导入后必须对新增待核实条目建立持久隔离，验证来源/同步/晋升均被阻断；
仅有 review 状态不是持久隔离已经生效的证明。原有 249+27 也继续隔离，
新范围的审核与阻断数量要重新形成对账，不沿用旧固定数字当完整覆盖。

新采集辅助属于本地工具修改，没有改写 0.3.0-9 归档。
专项 5 项及导入器 32 项通过，资源警告作为错误；用合成缺正文行验证保留
元数据、无绑定、无采信及幂等。真实缺陷没有修复、删除或伪造正文。

## 新鲜完整只读副本

复用原 soul SSH 身份成功捕获全图谱根（没有写远端文件或修改服务），共
1,413 篇：7 个 book、1,404 个 text、一个 noteMap、一个 relationMap。
一个文本正文缺失已显式保留；两次读取一致，但 cross_system_atomic=false，
仍不是正式切换的冻结快照。SQLite 当前为 301 facts、2,043 entities、
4,782 relations、3,434 fact/entity links；原 note_map 为空。

用未改写的包 0.3.0-9 完成本地 plan/import/repeat/reconcile/rollback/
repeat/final audit：11,973 条全部入账，11,944 imported、29 review；外键
完整、源摘要未变、撤回保留全部历史。29 项由 27 条原缺失引用、一个属性
冲突、一个缺正文组成；review 不包含另外需要身份核实的正常导入笔记。

审核工具对后两类原本拒绝继续，现明确输出可重放 note_exceptions，使用
seraph.identity-review/2 并纳入决策完整覆盖、原始账本摘要和持久隔离。
没有将正文缺失伪装为旧 ID 缺失。最新清单为 727 篇身份待核实、27 条
失效引用、2 条笔记异常，所有决定 pending；旧 249 只是早期两分支副本的
数量，不再代表全图谱。三项新增组合测试验证异常留存、决策防自动重绑、
隔离幂等及来源提取/笔记同步阻断；31 项审核与 46 项决策/隔离回归通过。

新异常审核实现尚未进入 0.3.0-9，需要后续新包。不得用旧包生成/应用新
报告后就假设它理解 note_exceptions；生产部署必须绑定包含此实现的候选。
私有明细在 whole-graph-capture、whole-graph-validation、
whole-graph-identity-review，各自已有证据不覆盖、不加入 Git。
