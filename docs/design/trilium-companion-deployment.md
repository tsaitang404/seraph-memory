# Trilium 同步模块的分阶段上线

状态：经用户明确批准，已创建唯一模块并完成线上只读验证；写入保持关闭。
0.3.0-10 的通用 JS 资产已由 pacman 管理；生成的 backend code-note 是
Trilium 自身管理的扩展对象，不往系统路径手工安装软件。

## 复用检查

已完整返回 72 篇代码笔记，协议 seraph.trilium-cas/1 与工厂函数搜索均为零，
customRequestHandler 查询为零，拟用稳定 ID 也无匹配。旧启动/内容变更脚本
负责向原 /v1/memories 转发，不将它改造成 HTTP companion。原脚本所在的
现有上级可复用，未发现相关继承钩子；目标 backendScriptingEnabled 已为 true，
不需调整全局脚本设置。执行前仍重新检查，写入结果含糊时按已知 ID 回查，
不重复创建“恢复版”或备用对象。元数据和实际 ID 留在私有 activation 清单。

## 第一阶段拟申请的最小变更

新增一个稳定对象“Seraph 知识同步”（noteId seraphMemorySync），放在已核实
的现有脚本上级。类型 code、backend JavaScript；不设 backendStartup。
先核验内容摘要，再设置非继承 memoryIgnore。执行属性通过 MCP 维护时保存为
disabled:customRequestHandler=^seraph-memory$，由用户在笔记中启用。
本次用户已完成启用，当前唯一 customRequestHandler 值为 ^seraph-memory$。
新模块长期作为后续同步入口保留，
不会为了这次验收另建临时令牌、服务、账户或 MCP 连接。

生成器从固定 0.3.0-10 包提取并验证四个 JS 资产；只选择已导入、唯一实体
绑定、正文为非保护 HTML、没有任何待核实历史的笔记。未处理 review 行
缺少持久隔离则拒绝生成，不退回全库放行。本次仅允许 483 篇，753 篇待核实
笔记来源不在范围内；写开关固定 false，不执行 L3 接管、回写或自动采信。

认证复用现有 ETAPI 哈希校验，无令牌值写进代码，不改变权限或有效期。
固定 ID 的创建与冲突语义见固定构建的
[ETAPI 规范](https://raw.githubusercontent.com/TriliumNext/Trilium/d83d7151f1c6d4292be88d8d34008f409b252f7f/apps/server/src/assets/etapi.openapi.yaml)。

现有 Trilium 入口的正文解析上限远高于模块上限，因此先在现有 Caddy
站点给 /custom/seraph-memory 及其子路径加 2 MiB request_body 限制。
只插入该路径匹配器及限额，不替换原 reverse_proxy、错误页、认证或其他
站点；一次 Caddy 平滑重载，不重启 Trilium/Hermes/旧 API。原配置文件
与运行配置相同，候选已在内存中通过实际 Caddy 适配；stdin 自动隐藏的
配置文件名差异经单独定位后仅在比较时规范化，实际落盘仍按正式文件路径
重新适配，绝不据此忽略其他字段差异。只提交 caddy/Caddyfile 到 etckeeper。

## 验收及失败处理

1. 创建前检查稳定 ID、同用途对象、上级触发关系、代码及原 Caddy 摘要；
   任何新冲突先复用/排查，不能覆盖。
2. Caddy 变更在实际文件路径适配通过后才重载；否则恢复本次原字节，
   不动其他已存在修改、不创建旁路备份或扩展 lostfiles 忽略项。
3. 使用既有凭据真实请求 capabilities，要求 write_enabled=false；只读观察
   一篇白名单内既有笔记，与直接 ETAPI 的新鲜正文摘要及 blob 版本核对。
   不将正文或密钥放进聊天/日志。
4. 错误凭据、范围外笔记和超限合成请求应被拒绝；验证前后业务笔记版本及
   正文摘要不变。原服务运行状态、真实旧 API 认证读取、临时物和 /etc 均回查。
5. 若已创建但验证失败，先按固定 ID 确认实际状态，保留同一对象排查或按
   已批准恢复范围停用它；Trilium 删除是软删除，不声称永久删除。不得为了
   排查生成第二个模块或轮换现有令牌。

第一阶段不修改覆盖 1,413 篇笔记的旧变更钩子，不启用远端写入，不迁移
生产数据库，也不代表 Trilium 双向同步完成。后续有审批的单写维护窗口内
才可接管既有映射和验证人工修改回流；必须同时处置旧转发钩子的重复导入
与回写循环风险。完整同步、模型/后台任务及真实 Agent 仍是总目标门禁。

执行工具与证据：scripts/prepare_trilium_companion.py；私有
artifacts/target-validation/trilium-companion-activation/activation-review.json。
四项离线边界测试和真实副本生成均通过，来源库未变；这份文档不构成
创建代码笔记、修改配置或平滑重载的授权。

## 已执行结果

用户明确批准后新增一篇代码笔记，固定 ID 为 seraphMemorySync；代码笔记
总数从 72 到 73，没有新建其他模块或令牌。既有脚本及其上级继续复用，
没有修改旧内容变更钩子。实际模块源码与固定包资产生成结果摘要相符。

Caddy 仅增加目标路径及子路径的 2097152 字节限制；实际文件适配后，将
新增请求限制路由从 JSON 去除即可与原配置完全相等，才执行平滑重载。
运行配置回读一致，Caddy PID 未变；etckeeper 提交
45669355ea18e9e6713353614c06d916d48066f2 只有 caddy/Caddyfile，/etc 干净。

首次请求发现本地测试曾错误地给内部路径加前导斜杠；固定版本服务器实际
从 Express 5 的通配段重建无前导斜杠的路径。已修正同一模块的匹配属性，
没有修改代码或创建副本。MCP 工具将执行属性保存为 disabled: 后，用户
按工具要求手动启用；随后实际请求成功。离线 Core 组合测试也改用真实
Express 5 wildcard 结构及无前导斜杠路径，并再次通过。

真实 capabilities 返回 write_enabled=false 和原子观察能力；选定既有笔记
的观察内容摘要和 blob 与直接 ETAPI 新鲜读取一致，验证前后正文/版本不变。
错误凭据 401、范围外 root 400；实际 TLS 原站超限合成请求返回 413。
原转发脚本元数据不变；旧 API 真实认证读取 200，Hermes/API 原 PID 未变。
未修改任何既有业务笔记或记忆数据库，没有模型调用或凭据创建/轮换。

最终私有证据位于 activation-readback-verification.json、ingress-execution.json
和 postflight.json。首次 activation-execution.json 保留失败阶段，不能
覆盖它或将首次 404 称为验证成功。本阶段只是实际只读接口，不是正式
记忆迁移、L3 自动采信或双向同步验收。

## 单笔记写入验收的准备与执行

为保留现有 483 篇业务笔记的只读观察，handler 与代码生成器新增可选
`writableNoteIds`：必须是 allowedNoteIds 的无重复子集。未提供时保留旧
协议行为；显式空列表关闭写能力；非写白名单笔记在查询内容/开事务之前
返回 NOTE_READ_ONLY。显式写白名单仍不能绕过 runtimeVerified/固定构建
门禁，六字段 capabilities 契约不变。

18 项 JS 测试通过；已安装真实本地 Core 的生成模块检查证明可读业务
笔记的观察成功、条件写入返回 403，正文和 entity_changes 均未改变。
这是新源码的本地验证，当前线上 seraphMemorySync 仍为原有只读代码。

在线准备先通过现有 Trilium MCP 完整查询 Seraph（10/10 条）、同步验收
（0/0 条）及既有父目录（6 个子项），没有可复用的专用验收笔记。拟新增
唯一合成笔记 Seraph 同步验收 / seraphMemoryValidation，仍复用现有模块、
凭据和路由；只允许该笔记写入，483 篇业务笔记保持只读。候选代码摘要
7995dd75b1accdacae91f8dfb9782dfe7e3ba349a5a49ea541f20d36233e6829。

私有 review.json 约束先重新核对原模块代码摘要、属性和已有对象，再做
合成 L3→Trilium、冲突保护、外部笔记修订→L3 的端到端验收。结束时仅在
模块仍是本次候选代码时恢复原代码，核实引用后软删除合成笔记（不是永久
删除），清理临时原生库和最长 900 秒内存凭据。不改业务笔记、旧钩子、
Hermes/API，不调用模型。本阶段必须获得新增笔记及模块临时改动的明确
授权；用户随后明确批准，执行结果见下。


### 线上合成验收已完成

在 soul 以已安装 0.3.0-11 的原生模块、独立合成库和现有 ETAPI 完成：
L3 修订→持久推送队列→Trilium 条件写入/确认；保留手工 HTML；外部
ETAPI 修订后旧 CAS 返回冲突且不覆盖；观察形成 pull 待审提案，显式
应用后更新实体和已采信关系，旧事实修订保留，L3 检索与数据库重开通过。
这是原生类/连接器与真实 Trilium 的验收，不是编辑器 UI 或真实 Agent
切换验收。没有发起模型调用，也没有创建原生 HTTP 验收凭据或长期服务。

临时创建的唯一笔记 seraphMemoryValidation 已软删除；模块
seraphMemorySync 恢复原代码 SHA-256 fca116bb0f0de9b5ea47cd82e19dc9c5f0b248b31db8a13918dc90b64e6804fd，
capabilities 写开关重新为 false。代表性业务笔记的无变化写入请求被 403
拒绝，正文摘要不变，旧桥脚本摘要也不变。

初次清理因关系元数据 4,352,650 字节超过 3 MB 读取上限而停止，保留
execution.json，不把它误报成完整清理。随后在 8 MB 有界读取内完整
核对 1,855 篇含关系笔记的属性和活动原文链接，均无指向该验收笔记的
外部引用。另一项严格清理校验先误把 compose 保留的 figure 外壳当作
正文变化；只读定位后改为与相同模板生成的完整 manual_html 比较，未
忽略实际手工内容。失败记录与最终 cleanup-complete-result.json 均保留。

临时原生库已清理，原有三项服务 PID 未变，旧 API 认证读取与网关健康
均 200，/etc 干净。没有业务笔记写入、真实记忆导入或正式入口切换。
最终私有证据：trilium-write-validation-plan/final-summary.json 及引用报告。
验收执行器与新本地回归测试独立保存在 scripts/validate_trilium_roundtrip.py
和 tests/test_trilium_roundtrip_validator.py，不冒充它们已被 pacman 安装。
