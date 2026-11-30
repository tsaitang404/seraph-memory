# 0.3.0-13 合并候选验收

本地已构建，源输入基于干净提交 0a70f22，schema 29。
候选包 SHA-256：`a8e14678968467fd6ed50db291b05d3497130244218fc8f208a792f56530ec49`。

在 12 版词法检索兼容修复基础上补齐 L1 全文件迁入，避免遗漏 MEMORY.md、
USER.md。13 版取代待批准的 12 版；构建时 soul 为 11 版。12 版未安装；13 版后续已按明确授权在 soul 安装并验收，详见下节。不覆盖旧归档。

- 构建：683 项 Python 测试通过、10 项环境跳过；18 项 JavaScript 测试通过。
- 实际解包集成：283 项、零跳过，全部平台代码来自归档，包含真实 Hermes
  宿主加载、L1 原文/事务/回执/CLI、词法召回和 Trilium 本地运行夹具。
- 从已安装的 11 版直接升级到 13 版：合成库 80 表/96 行保留，权限、旧 ID、
  历史、排队任务及重开验证通过；不是只验证中间的 12→13。
- 真实副本：81 表/141559 行内容不变，756 待核实、753 来源阻断不变；
  未执行真实审核、模型或线上操作，临时输入副本已清理，原快照摘要不变。
- 三个独立服务进程验证强制退出、持久回执/修改历史、租约栅栏、隔离认证、
  MCP 实际调用及优雅退出。临时进程已回收。
- 固定包/清单摘要的安装验收工具在解包环境运行通过，额外执行两份合成
  L1 文件完整导入、同一回执重放、重开后全文对比和原文件不变检查。
- 传输协议 4 项本地测试通过，13 版指令仅生成，execution_authorized=false。

安装提案在 artifacts/target-validation/installation-review-0.3.0-13.json。
拟在 soul 通过 pacman 从 11 升到 13 后做隔离合成验收，临时凭据最长 15 分钟，
完成清理。不调用模型或 Trilium，不导入真实记忆，不重启旧 API/Hermes。
这不是正式停写/切换批准；Embedding 429、业务同步、持久身份与实际 Hermes
端到端读写等门禁仍未完成。旧服务和 Hermes 访问须保持。

## soul 安装及隔离验收已完成

用户明确批准本版本升级及隔离合成验收后，通过 pacman 从 0.3.0-11 升至
0.3.0-13，返回 0；安装版本、包文件及安装清单摘要均核实一致，/etc 干净。
未修改配置，因此没有需要新增的 etckeeper 配置提交。

合成验收直接加载 pacman 管理的安装模块，使用环回监听和仅内存的临时凭据，
最长 15 分钟；验证 MCP 读写、幂等、私有空间权限上限、过期凭据拒绝、
检索、数据库重开及两份完整 L1 文件的导入/回执重放/重开恢复。
临时文件、数据库、监听与线程已清理；未创建持久凭据或正式服务。

验收后旧 API 的认证 GET /v1/queue/status 返回 200，Hermes 网关 /health
返回 200。原网关、控制台、API 的进程号分别仍为 1330886、581、591；
MEMORY.md、USER.md 摘要与升级前只读盘点一致。13 版候选归档保留在
既有用户软件包缓存中，分段临时文件不存在；未将缓存归档当作软件安装路径。

真实记忆未导入、旧 API/Hermes 未切换或重启，未调用模型或 Trilium。
这不是实际 Agent 全流程或正式迁移验收。Embedding 429、持久身份配置、
最终停写全量导入与业务接线等仍需完成，不标记线上迁移完成。

私有证据位于 artifacts/target-validation：package13-execution-authorization.json、
package13-install-preflight.json、package-0.3.0-13-transfer-result.json、
package-0.3.0-13-installation-result.json、soul-installed-0.3.0-13-verification.json、
package-0.3.0-13-postflight.json。原先 execution_authorized=false 的提案保留，
实际授权和执行另行记录，不改写历史提案伪装成已批准。
