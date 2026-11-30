# Git Skill 仓库设置与原生 HTTPS 读取

本阶段在既有原生插件注册表新增唯一 git 插件，默认关闭；复用每个空间的
plugin_revisions/heads，不创建外部仓库、令牌或连接。原 Hermes、Trilium
manifest 与授权不变。设置页提供仓库逻辑名、HTTPS 地址、完整 refs/heads/
分支、认证方式、公开用户名和已有 secret:// 引用；保存只产生配置修订。

## 凭据与传输

支持匿名读取或 Basic 用户名加已有令牌。禁止 URL 中用户名/密码、查询授权参数、
原始令牌作为引用，以及非 HTTPS 地址。实际秘密由原生 worker 的明确
--git-secrets 文件加载；不回退到 Trilium 凭据，也不由页面创建、导出或轮换。
沿用受保护文件读取器，按请求重新读取现有引用。

认证头只短暂存在于请求进程内存和子进程环境，不写命令参数、仓库配置或日志。
服务账户与系统管理员仍属于进程环境的信任边界。Git 禁用继承的凭据助手、
交互提示、全局配置、钩子、递归子模块和 HTTP 重定向；HTTPS 证书校验始终开启。
测试仅向注入的本地合成 CA 发起连接，生产默认使用系统信任链，设置不提供
关闭 TLS 校验的字段。

原生读取在私有 scratch 下建立临时裸仓库，fetch 配置分支后核对预期完整
提交 ID，再以既有 Git 对象链读取非可执行 Skill JSON。没有 checkout、push
或仓库代码执行。单次 Git 命令限时 60 秒，超时停止自有进程组；临时仓库在
成功、失败或异常后清理。blob 过滤与原有 128 KiB 证明/对象读取限制不等同于
整次仓库下载的硬磁盘配额；当前尚未实现整仓配额或 SSH 传输。

## 队列与来源信任

管理员显式调用 git_repository_request，固定配置修订、提交、路径和原生宿主
身份；同一输入复用同一任务。不可变 git_repository_requests 是可信请求账本，
普通队列伪造同名任务不能发起读取。当前仅处理与 worker 管理身份相同的请求；
跨管理员委托仍未实现。后台原有 NativePluginWorker 增加 git 步骤，无请求时
不建立 scratch，也不发起网络。

每次网络前后及本地提交前重新鉴权、核对租约、配置和已启用读取能力。配置变化
或撤权拒绝旧请求，分支与预期提交不符则 GIT_REF_CHANGED；不会悄悄采用新 tip。
一次失败不会自动重试。git_repository_retry 在当前配置不变、无观察结果、终态
及 fence 匹配时明确重试原任务，保留累计尝试，最多 100 次显式尝试。

任务完成与不可变 git_repository_observations 在一个事务内提交，故障完整回滚。
配置保存、实际仓库读取、Skill 草稿导入、发布和文件固定版本是不同状态。
get 只在当前配置有真实观察时报告 repository_observed；即使使用了凭据，也不
据公开仓库返回成功认定令牌本身已被验证。协调器与 --once 输出仅状态元数据，
完整证明仅留在受权限保护的任务结果；status/list 只允许请求所属身份读取。

SkillGit 仅在证明摘要匹配本机观察且配置修订仍为当前时，将预览标记为该时间点
已观察仓库分支。skill_git_link_observations 不可变关联已导入/已发布修订和观察，
保留历史时间和分支；它不是当前 ref 新鲜度、提交签名或发布审批证明。原先离线
导入收据不回填为已验证。页面来源记录区分两者，signature_verified 始终为 false。

## 页面与接口

设置页先审查完整配置，再确认保存；排队读取固定已经保存的配置。持久化读取
记录分页展示，刷新可恢复查询；失败可明确重试。成功后先看当前/仓库提示词
差异，另行确认保存草稿。保存回执显示在弹窗内，重复点击复用原操作且不会
重复导入。读取成功的措辞只说明读取动作本身，不错误推断后续是否已导入。

Agent 工具：git_repository_get/configure/request/status/list/retry，以及原有
skill_git_preview/import/export/bind_release/links。管理员配置/读取、scope 授权、
历史版本和发布权限均由核心检查，模板内容不能改权限。

## 本地验收与剩余工作

7 项仓库专项使用实际 TLS HTTP smart-Git 服务、Git 和内存中的合成凭据，覆盖
认证读取、错误凭据、未受信 TLS、提交变化、伪造队列、配置变化、事务故障、
明确重试、观察来源以及协调器不输出正文。4 项页面专项验证配置审查、拒绝原始
令牌、固定已保存配置及读取后仍需明确导入；浏览器完成实际设置、排队、TLS
读取、差异预览、保存草稿及来源回读。另复验弹窗内回执和准确状态措辞。

离线 Schema 33→34 保留既有业务数据/ID，画像可重开、完整性和外键通过，
原备份仍可由旧包打开。没有连接真实 Git、模型或 Trilium，没有安装候选、
修改服务配置或操作线上 Hermes。

尚未实现：仓库写入/提交/推送、周期自动读取、SSH、签名校验、完整 Git 下载
配额及跨管理员委托。当前不等于完整 Git 自动同步或线上认证已完成。

候选 0.3.0-38 / Schema 34：891 项 Python（11 项可选环境跳过）、18 项
Trilium Node、109 项界面 Node 通过；解包候选再执行 180 项 Git/Skill/缓存/
画像/HTTP/知识/显式 Hermes 专项，零失败、错误或跳过。MCP 读写、幂等、权限
边界、过期凭据拒绝、完整 L1 导入与重开通过；运行代码和资源与候选及仓库一致。
临时服务、仓库、证书、内存凭据、数据库和解包目录均已收尾。

SHA-256：fea6de82bca454fb7d66a3d3bcdacb4c8f348f52134d0d568a9426f8309ccf41。
收据 artifacts/plugin-migration/checks/profile-candidate38.json；合成截图
artifacts/git-repository-observed.jpg、artifacts/git-repository-draft-saved.jpg。
未安装候选或变更线上。整体原型目标继续保持。

0.3.0-39 补齐[插件声明审核与配置历史](plugin-manifest-review.md)，为未来扩展
Git 写能力提供显式审核门槛。当前 Git 声明仍为只读，实际权限没有扩大；不会
因一项待审核插件令整个插件列表失败，也不能通过旧配置接口跳过升级检查。


0.3.0-41 / Schema 35 adds [explicit native publication](git-publication.md).
The preceding read-only limitations describe the earlier candidates. Git manifest
2.0.0 now declares a separately approved write capability; existing grants are
preserved behind upgrade review and writes remain disabled unless explicitly
approved. Empty-path branch observations support the first Skill in an existing
repository. No production service or real Git repository was changed.
