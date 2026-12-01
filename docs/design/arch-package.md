# Arch Linux 本地预览包验收

本次候选：seraph-memory 0.3.0-3。包内容为独立平台核心、离线命令及可选接入资产，不自动替换旧 Hermes 插件，不包含浏览器原型或业务数据。使用 makepkg 构建，以 pacman 管理正式安装文件。

## 包内容与边界

- `/usr/bin/seraph-memory-migrate`：离线管理命令。
- `/usr/lib/python3.14/site-packages/seraph_platform/`：Python 模块、schema.sql 和 migration_v2.sql 至 migration_v23.sql。
- `/usr/share/seraph-memory/integrations/trilium/` 与 `templates/hermes/seraph/`：可选模块及未激活模板。
- `/usr/share/doc/seraph-memory/`：使用说明、设计文档及逐文件源码摘要清单。
- `/usr/share/licenses/seraph-memory/LICENSE`：与仓库既有 MIT 声明一致的许可证。

没有 systemd 单元、安装钩子、配置文件、服务账户、默认数据库或凭据。安装过程不初始化数据、不迁移旧库、不启动进程，不改变现有 Hermes/Trilium 访问。

当前构建使用 Python 3.14，依赖限定为 `python>=3.14` 且 `python<3.15`；纯 Python 的 any 包仍受安装目录对应的 Python 次版本约束。其他 Python 次版本的 Arch 环境应在对应环境重建，不能强行忽略依赖安装。

## 构建与来源

PKGBUILD 和 .SRCINFO 位于 `packaging/arch/`；`scripts/build_arch_package.py` 生成本地源码归档、固定 SHA-256 并调用 makepkg，不执行依赖安装、pacman 安装或线上部署。

```sh
python3 scripts/build_arch_package.py
```

相同版本已有本次构建产物时，明确替换使用 `--force`；源码准备检查可使用 `--prepare-only`。构建目录、日志、源码缓存和包均在 `artifacts/packaging/`。来源使用本地归档，无远程下载，不跳过校验。

源码归档包含包模块、SQL、离线入口、验收测试和其显式依赖的旧引擎兼容源码、许可证与产品文档；旧引擎只参与回归，不安装到系统。不包含 `prototype/data`、业务数据库、运行日志、截图、令牌、整个工作区或旧 Hermes 运行环境。

`RELEASE-MANIFEST.json` 保存逐文件摘要、基线提交及工作区是否修改。本次是包含尚未提交实现的工作区快照，不是远端 f7d3edf 的精确源码构建。最终包摘要记录在构建产物旁的 `seraph-memory-0.3.0-3.verification.json`，不将包摘要写回包内文档而形成循环。

## 验收方式

```sh
python3 scripts/verify_arch_package.py \
  artifacts/packaging/packages/seraph-memory-0.3.0-3-any.pkg.tar.zst
```

验证包括：

1. pacman 能读取包元数据，归档路径没有越界、安装钩子或运行数据。
2. 全部 Python 模块、入口、可选接入资产和 SQL 的内容符合源码清单；必需文件没有漏装。
3. 在项目临时目录解包，离开源码工作目录，通过包内 launcher 和 `python -m seraph_platform` 运行。
4. 确认导入模块来自解包目录，不是误用仓库源码或用户 site-packages。
5. 使用合成旧 SQLite 和 Trilium JSON 做 plan/import/reconcile/rollback 往返；重复导入和回滚幂等。
6. 对账及外键检查通过，源库文件字节未变，临时目录结束后清理。

makepkg check() 运行包内全部 Python 测试及 Trilium JavaScript 测试；依赖本机 Hermes/Trilium/编辑器的集成测试默认跳过，另行显式验证。以上是构建、包内容和解包运行验收，未执行系统级 pacman 安装/卸载、目标服务器安装或生产迁移，不能代替这些验证。

## 正式安装与下一步

安装需通过 pacman，不手工复制模块到 /usr。本次未执行下列命令：

```sh
sudo pacman -U artifacts/packaging/packages/seraph-memory-0.3.0-3-any.pkg.tar.zst
```

该命令只说明后续正式安装方式，不应在本阶段自动运行。安装前先核对目标机器 Python 次版本及已有包；数据迁移另需明确目标库和一致性源快照。

真实副本离线试验已另行完成，但身份处置、完整服务切换、目标机器安装/升级/卸载及生产新写入回滚仍待验收。候选包和解包验证不代替这些门槛。

0.3.0-1 源码构建因测试依赖漏项未生成安装包，其源码归档保留；修订 2 补齐后重新构建，不跳过失败测试。旧 0.2.0-2 为 schema 2 预览包；当前 0.3.0-2 单独构建，不覆盖旧包或原始源快照。新包支持已实现的服务/任务/模型/三层记忆/同步模块，但没有服务安装钩子或默认激活。

## 解包后的真实宿主验证

```sh
python3 scripts/verify_package_runtime.py \
  artifacts/packaging/packages/seraph-memory-0.3.0-3-any.pkg.tar.zst \
  --hermes-source /opt/hermes-agent \
  --hermes-python /opt/hermes-agent/venv/bin/python
```

验证器先核对包及全部生产模块/资产摘要，再强制父进程和宿主子进程从
解包 site-packages 加载平台代码；原生 Trilium 模块也从包内资产加载。
测试支架来自工作区并单独记摘要，不假装它是包里原始测试支架。
现有本机 Hermes/Trilium/编辑器的 7 项集成测试通过、无跳过，25 个已加载
平台模块的来源均核实。报告在 artifacts/packaging 下的该包 runtime-verification.json。
没有 pacman 安装或线上访问。

目标只读盘点确认 Arch/Python 次版本兼容，但目标 Hermes 包版本与本机
宿主不同，还须针对目标版本验证。旧插件关键源码字节与本地相同，不能
只凭 Git 提交号不同判定业务代码漂移。详细目标服务状态仅保存在私有
artifacts/migration-readiness/target-preflight.json；发现旧同步失败状态，
本次未重启、修复或删除任何服务。

目标 Hermes 0.23.1 的 pacman 所属 Python 源码已通过只读 SSH 捕获，
仅含已安装 .py 文件，不含用户配置/记忆/数据库；两遍摘要核对后保存在
私有 artifacts/target-host-source。候选包与该源码快照的 7 项宿主测试
全部通过、无跳过，平台模块仍从解包目录加载；测试前后重新核对快照。
这些测试使用本机现有 Hermes 虚拟环境提供依赖，不宣称已验证目标机
全部依赖、实际服务加载或影子流量。带 soul-0.23.1 标签的报告与本机
宿主报告分别保存，不覆盖已有记录。捕获命令拒绝覆盖旧快照。


## 修订 3

0.3.0-3 源码准备纳入 Schema 21–23，以及旧事实读取、添加、修改、撤回、
反馈和目标 Hermes 原名工具适配。保留原始来源和整数 ID，正文修正不改
共享断言，旧来源/依赖关系失效；事实版本和原生版本共同防止并发覆盖。

修订 2 的既有包与报告保留；修订 3 使用独立文件，拒绝覆盖同版本构建。
本节仅说明构建范围，实际结果以新包旁 verification.json 和带目标版本
标记的 runtime-verification.json 为准。旧修订的测试数字和结果不能代表
新包；即使这些验证通过，也不能替代目标机器 pacman 安装、真实服务加载、
影子流量和最终切换验收。工作区源码依然含未提交修改，见包内逐文件清单。

## 修订 4 本地候选

0.3.0-4 已构建，实际 Schema 24；包 SHA-256 为
63d8b14891f9ef9e724e646e22d29e3b46250934b91098271dbccd9cb1665233。
纳入身份登记、范围证据、维护停写、封存、恢复和差异对账，不替换修订 3。
makepkg 的 509 项 Python 中 8 项宿主测试跳过，15 项 Node 通过；后续从
包内加载生产代码、显式启用本地真实宿主和目标 Hermes 源码的 88 项验证
全部通过且无跳过，40 个已加载平台模块来源核实。支架来自工作区并保存摘要。

旧 0.3.0-2 实际代码创建 Schema 20 数据库，再由新包升级至 24，62 表/94 行
原有内容及权限摘要保留，旧整数 ID、待执行任务、更新/撤回、重新打开及
旧代码拒绝降级均验证。仅合成副本，无系统安装、线上调用或服务变化。

发现候选包 README 首段仍写 Schema 23，代码/清单/数据库实际为 24。
源说明已修正，既有候选包与报告不覆盖；正式部署前必须发布含勘误的后续包。
这次包仍含未提交工作区源码，不能宣称对应远端精确提交。

## 修订 5 本地候选

0.3.0-5 已构建，实际 Schema 25，包说明与清单/运行代码版本一致。
SHA-256：d26c8d7d64004d911cee246acaf135ea53fa3f4a19b9cc1d2626d8fbda131508。
纳入实体类型历史、旧整数实体读取/版本绑定改型、一跳结构关联、结构
冲突候选及旧 HRR 缺失诊断；修订 4 的说明勘误已纳入新包，旧产物不覆盖。
新的包验证器核对说明 Schema，既有验证报告只允许内容一致时复核，不覆盖。

makepkg 完成 Python 549 项（8 项宿主跳过）及 Node 15 项。包内代码的
127 项迁移核心/新增兼容/真实本地宿主测试全部通过且无跳过，44 个已加载
平台模块来源核实。Hermes 使用捕获的目标 0.23.1 源码和本地依赖，Trilium
使用本地真实 Core/编辑器；不等于目标机器安装或正在运行的线上服务验证。

用旧 0.3.0-4 实际代码生成 Schema 24 库后由新包升级到 25，71 张既有表/
94 行摘要及权限保留，原整数 ID、任务继续执行、更新/撤回、重新打开、
类型历史基线与改型后外部键/实体身份均验证；旧代码拒绝新库且不改库。
这是合成升级副本，不是切换后新写入的旧引擎语义回迁。

新包对真实捕获快照再次完成计划、导入、重复、对账、回滚、重复回滚与
最终重查：11,393 输入/11,366 导入/27 待审，全部对账，无外键错误，源文件
未变，回滚保留历史。私有报告位于 verified-package-0.3.0-5，不覆盖旧演练。
249 篇身份决策和 27 条失效引用没有因打包而获准自动处置。

没有系统安装、服务启用、自动建库或线上写入；源快照尚非最终停写水位。
工作区仍未提交，包按逐文件摘要固定，不能宣称已经与远端统一。

## 修订 6 本地候选

0.3.0-6/Schema 27 已构建，包说明、清单及实际代码一致；SHA-256：
f6bc2965681d1e8003209fcf938765408264fcb05deaf32738e18de950fa22ee。
纳入 SIGINT/SIGTERM 请求排空、迁移隔离、精简单项审核及管理员原子处置。
构建 Python 577 项（8 项宿主跳过）和 Node 15 项通过；解包后的 155 项
迁移核心、真实本地 Trilium/编辑器及目标 Hermes 源码测试通过、无跳过，
46 个已加载生产模块来源核实。请求排空专项的子进程也明确从包内加载。

旧 0.3.0-5 实际代码生成的 Schema 25 合成库升级到 27：72 张既有表/96 行、
权限、原整数 ID、类型历史、任务恢复、新修改/撤回及重新打开均验证；旧
代码拒绝打开新库且未改变副本。三次独立服务进程 SIGKILL/SIGINT 恢复
验收再次通过；具体 SIGTERM 在途事务排空由包内专项另行验证。

新增 verify_package_quarantine_upgrade.py，先核对包，再只复制现有真实
Schema 26 隔离库，由包内代码升级副本到 27。所有 74 张既有表/136,851 行
内容摘要及原元数据保留，276 项隔离/273 个运行时来源和身份视图全部核对；
精简模板仍 pending、真实处置为零，策略重放无写入，旧事实符合召回资格
总数保持 297。原库、上下文、报告和包摘要未变，临时真实数据副本清理。
其私有数据不进入公共报告，报告仅含统计/断言及摘要。

新包也在原捕获快照重新完成计划、导入、重复、对账、回滚、重复回滚及
最终重查：11,393/11,366/27，源文件未改、历史保留，无外键错误。
这项是导入器回滚，不是切换后新增记忆回迁旧引擎。

所有结果分别保存在 artifacts/packaging 的修订 6 verification/runtime/
upgrade/quarantine-upgrade/service-lifecycle 报告及私有 verified-package-0.3.0-6。
旧包和旧报告不覆盖。没有系统安装、线上调用、服务/认证变更；仍是未提交
工作区的逐文件摘要构建，目标环境安装、影子流量和最终切换尚未验收。

## 修订 73 本地候选（Core 48）

0.3.0-73 已完成本地 makepkg 构建与解包验收，未安装或部署。封存源码基线为 `094deac8470be8028c6e43fe9d46ac3bfb10ac99`，生成时工作树干净；随后更新的配方摘要和本验收记录不冒充封存源码内容。旧 72 安装包及 71/72 源码均保持原样，73 源码和包也不覆盖重建。

- 包：artifacts/packaging/packages/seraph-memory-0.3.0-73-any.pkg.tar.zst；SHA-256 `2c308da83b5f2fc05dd82451092cf2e6f59ed08c25046bbb3760fbe208fabe1f`。
- 源码：artifacts/packaging/sources/seraph-memory-0.3.0-73.tar.gz；SHA-256 `0cad433974d27539a0c13d8c79d80db78a02fd8e265d6372bc518717b9641d0e`。
- 构建：Python 1402 项中 1390 项通过、12 项既有宿主条件跳过；Trilium 18 项、前端 221 项全部通过。
- 通用解包：清单/源码/字节码/依赖/入口/Core 48 校验及合成导入、幂等、对账、回滚通过。
- 解包专项：使用封存源码测试树、实际包内运行时执行 153 项，无跳过，90 个平台模块来源核实；涵盖规则、冲突、查实、Hermes/HTTP、Web、受保护恢复及实体身份。
- 实际旧 72 包（Core 46）创建合成库后升级至包内 Core 48，原 inode、知识与来源身份保留，恢复读取闸门及剩余来源阻止有效，外键和完整性检查通过；旧 46 包拒绝新打开且数据库摘要不变。该专项不是全量真实数据迁移或保留新写入的降级演练。

汇总：artifacts/packaging/package73-acceptance.json；分项证据见其中摘要引用。未连接 soul、真实模型或 Trilium，未改系统/线上权限及 Hermes 访问。真实 Agent 自主查实质量、容量目标、全部旧活跃读者退出及线上安装/切换均仍需独立验收。安装成功也不能替代这些目标。
