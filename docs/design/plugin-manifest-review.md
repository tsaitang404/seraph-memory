# 原生插件声明升级审核与配置历史

原先声明摘要变化会阻止 PluginRegistry.get/require 执行，但普通 configure 也
调用同一 get，因此管理员没有升级审核通道；list 还会因一项插件待审核而整体
失败。本阶段增加独立、只读检查与精确审核路径，执行路径继续拒绝未审核版本。

## 检查和执行分离

inspect/list 返回配置修订、当前软件声明摘要、原批准摘要、已保存的启用意图、
实际批准的 grants、effective_grants 和 review_required。声明不匹配时有效启用
为 false、有效权限为空，原配置与授权记录不改写；其他原生插件仍可检查和执行。
get/require 仍拒绝不匹配声明。宿主目前只支持 api_version=1，不兼容接口版本
即使管理员也不能批准或执行；列表会显示不兼容原因，而不阻断其他插件。

旧数据保存的是声明摘要与实际配置/授权，没有完整旧软件声明。因此界面展示
旧实际批准权限和当前软件版本，不把“当前未授权能力”误称为旧版从未声明过
的新增能力；不杜撰历史软件版本。当前内置 git/hermes/trilium 声明、稳定 ID
和已有授权没有改变，此次安装不会仅因增加审核界面而强制它们重新授权。

## 审核协议

plugin_review_preview 是只读的精确计划，包含旧启用意图、授权、配置、当前
声明与摘要、拟启用状态/授权/配置，以及新增请求授权和拟撤下授权。配置沿用
原来的原生校验器：只接受既有路径、端点和 secret reference，不创建凭据或
安装任意代码，也不发起网络请求。

plugin_review_apply 要求管理员、当前配置修订、相同计划摘要、原因与稳定
操作 ID。保存前重读当前声明与配置，再追加一个不可变修订并更新原 head，
复用同一个 plugin_id。计划后软件或配置变化拒绝；事务故障完整回滚；同一
操作重放返回原收据。原收据不代表之后的当前状态，仍应重新检查 list/get。
普通 plugin_configure 不能绕过声明变化的审核门槛。

新能力不会默认选中。页面初始只选择当前仍声明、且此前实际批准过的权限；
确认页分别列出确认后授权、新增授权、撤下授权和配置字段前后值。用户可以
保持旧授权完成软件声明审核；想新增能力则必须明确勾选，再确认精确计划。
审核只更新平台内的插件配置，后台对每个任务仍需重新验证权限、配置版本、
租约和端点；不会据审核结果直接认定一次业务调用成功。

## 只读历史

plugin_configuration_history 按修订分页返回旧启用意图、配置、实际授权、原因、
身份、操作 ID、时间和原声明摘要。已不再随软件打包的已知 plugin_id 也能按
scope 权限审计历史，packaged=false；这不能安装或重新启用已移除插件。
历史不提供直接执行或就地恢复，旧授权不能绕过当前声明和接口版本检查。

页面替换原来的整段 JSON 展示，提供状态、配置与授权编辑、明确审核确认和
分页历史。退出登录/切换页面会丢弃晚到响应并关闭对话框，避免在新上下文
渲染原配置。MCP 的 config、grants 和初始 revision=0 均有正确的输入类型；
无客户端身份字段，权限依旧由服务端身份和即时 scope 授权决定。

## 本地验证

8 项核心专项覆盖声明变化可检查但不可执行、其他 Hermes 授权保持、精确计划/
CAS、默认不增加权限、明确新增权限、能力移除、接口不兼容、事务故障、重开、
HTTP/描述类型、非管理员/跨 scope 拒绝及历史分页/不可变。6 项页面专项覆盖
默认选择、明确确认、新增授权展示、不兼容版本无批准入口、晚到响应和只读历史。

浏览器在临时合成空间模拟 Git 从 1.0.0 升到声明写能力的 2.0.0，确认审核前
Git 不可执行，Hermes/Trilium 仍可通过原授权检查；审核后只保留 repository.read，
repository.write 仍不可用。该 2.0.0 仅为夹具内的模拟，不是实际发布的 Git 写入
功能。另回读新旧配置历史，旧行不匹配当前声明时明确不能直接执行。
截图 artifacts/plugin-upgrade-preserved-grants.jpg、plugin-configuration-history.jpg。

候选 0.3.0-39 / Schema 34：899 项 Python（11 项可选环境跳过）、18 项
Trilium Node、115 项界面 Node 通过；解包候选另有 188 项插件/Git/Skill/缓存/
画像/HTTP/知识/显式 Hermes 专项，零失败、错误或跳过。MCP 读写、幂等、权限
边界、过期凭据拒绝、完整 L1 导入与持久化重开通过；代码/资源与候选及仓库一致。
临时夹具、数据库和解包目录已清理，没有真实外部服务或线上变更。

包 SHA-256：a1d735801f14c4402e6f2ebf0b33f0cf00bf8d6926f65304554310597718fa13。
收据 artifacts/plugin-migration/checks/profile-candidate39.json。
未安装候选，未升级线上插件或调整线上权限；Git 写入/推送及完整插件开发 SDK
等原型目标仍未完成，不据本阶段验收标记整体目标完成。


0.3.0-41 packages the real Git 2.0.0 manifest and [explicit publication flow](git-publication.md).
Existing 1.0.0 configurations must be reviewed; new write capability is unchecked
by default, prior read access can be preserved, and the candidate still requires
its own publication approval. Hermes and Trilium manifests and existing grants
are unchanged. This is local package validation, not production deployment.
