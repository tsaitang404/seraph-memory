# 原生 Hermes / Trilium 插件与配置同步

本方案由独立 Seraph 平台持有配置文档、同步基线、冲突和发送记录。Hermes
提供实际文件适配器，Trilium 提供现有 ETAPI 身份下的笔记观察/CAS；两端不
直接互相覆盖。原生后台和三层记忆流水线分开运行，不再由旧 Hermes 脚本维护。

## 插件框架与权限

`PluginRegistry` 提供稳定 ID `hermes`、`trilium`，清单、API 版本、能力、界面
扩展点声明及启停/配置的不可变修订。服务工具提供 list/get/configure，启停
不新建令牌、连接或笔记。只有随 pacman 包提供的可信代码会被执行，不读取
用户任意 Python 模块；能力检查不等于操作系统沙箱。未来新增内置插件须定义
清单、配置校验、受控宿主适配器和持久任务通道，不得绕过核心权限/事务接口。

插件有 `files.read/write`、`notes.read/write`、`graph.sync` 显式授权，和平台
身份的 scope 权限同时检查。网络凭据只通过私有 secret-reference map 解析。
Agent 不获得管理员令牌；后台复用既有本地管理身份。插件停用后禁止后续调用，
已发出的远端请求无法撤销，仍须按原有意图对账。

`NativePluginWorker` 是统一宿主，按持久游标公平扫描绑定，错误码留在
plugin_runtime_state。旧 hermes-trillium-sync.service 可改用此已打包入口，
继续复用既有用户单元；不另建替代同步服务。

## 文档身份与双向处理

每份配置按 `(scope, profile_id, relative_path)` 唯一，对应一个明确存在的
Trilium noteId，禁止靠标题、同名文本或相似度合并。SOUL 与 SKILL.md 使用
agent.config/1 来源修订，不当作 L2 事实，也不自动提取其中的指令。
MEMORY/USER 必须显式复用已有 L1 cache_id、完整内容和修订历史，禁止重复建缓存。

平台、Hermes 文件及 Trilium 笔记共享同步基线。单边修改，或多边做了相同
修改时传播同一目标；不同内容同时变化则保留各方完整内容并进入冲突。
管理员可用 document_resolve 选择保留的一方，发送前仍重新核对两端；不以
更新时间较新、模型判断或置信度自动覆盖另一方。普通 Agent 可列出/读取文档，
并用 expected_revision 和 reason 修改平台内容；其权限来自现有 scope grant。

Hermes 文件适配使用其真实 MemoryStore._file_lock，与 Agent 写入协同；
拒绝路径穿越、符号链接、非普通文件、非本人文件及组/其他用户可写的文件。
文件锁不能约束不遵守它的第三方编辑器。写入采用 fsync + 同目录原子替换，
保留原权限；首次绑定、重启和后续操作均检查明确的 home/profile。

Trilium 中配置以原生 pre/code 文本块编辑，保留 Unicode、CRLF 和空白；普通
旧 Markdown 可读取，不将无法识别的富文本静默压平成文本。初始采用 Hermes
原文须是明确的 adopt_local 操作，完整旧正文留在基线及意图中。删除文件/笔记
只报异常，不传播删除，也不因找不到目标而自行新建。

### 已迁入 Magpie 的 Hermes 技能

`python -m seraph_platform.plugin_worker` 默认从注册的 Hermes home 读取文档。
旧 0.3.0-94 本地包使用的 `--skill-routes /absolute/path/routes.json` 可显式启用
Magpie 路由。清单须为工作器用户拥有且仅该用户可访问的普通文件。示例使用合成标识：

```json
{
  "schema": "seraph.magpie-skills/1",
  "home": "/example/hermes-home",
  "profile_id": "fixture-profile",
  "scope_id": "fixture-scope-id",
  "instance_id": null,
  "root": "/example/private-magpie-root",
  "documents": {
    "skills/category/example/SKILL.md": {
      "document_id": "fixture-document-id",
      "note_id": "fixture-note-id"
    }
  }
}
```

旧单实例入口使用 `instance_id: null`。使用 `--instance-id` 时，清单须填写同一个
已注册实例 ID。工作器核对每项的现有文档与笔记绑定，并从 Magpie 根目录的
`library.json` 验证技能路由已启用、该名称唯一、只注册到 Hermes，且来源目录与
绑定原路径一致。原路径须空出，规范文件须已存在于根目录下的
`library/skills/<name>/SKILL.md`。未列出的文档继续使用 Hermes 原路径。

清单无效时文档同步周期报告 `PLUGIN_SKILL_ROUTE`。单个技能的注册或路径冲突
在对应文档项中报告同一错误码。规范文件沿用原有文件锁、三方冲突处理和同步重试。

## 事务、队列与恢复

Schema 30 增加插件修订、文档绑定/基线、发送意图、结果及调度状态。任务复用
JobQueue，固定绑定、插件双方修订、平台来源修订、原文件内容、完整远端正文和
blobId；只有原宿主身份及匹配任务可执行。远端先 CAS，再核验并交付本地文件，
最后平台内容、共同基线、结果及任务完成在一个数据库事务内提交。

跨网络/文件系统没有总事务或恰好一次保证。成功丢响应按同一意图恢复，只有
原状态或精确目标状态可继续，不另造发送操作。租约过期、撤权、版本变化或
并发修改阻止覆盖；未决远端结果会阻止冻结导出。已知冲突和失败记录不删除。

## 图谱同步及回声抑制

Trilium 插件复用既有 TriliumMapping、受认证观察、三方规划、WriteIntents
和 PushQueue。只自动应用无冲突的纯 pull 或纯 push，状态修改、缺块、身份
冲突等保留复核。初始 adoption 保留完整原始富文本/附件，不隐式解决待核实
身份。尚无映射时不自动创建笔记或实体；按已核对 noteId 显式接管。

已有旧接收钩子保留认证。已绑定配置/图谱笔记的通知交由插件处理，不把
平台写出的模板再作为新记忆提取；保留原始通知修订和插件状态，`delegated`
不能被表述成提取成功。人工图谱区的修改仍通过已认证观察和核心修订处理。

## 盘点与上线边界

2026-11-30 只读盘点：复用 Hermes配置(KjvFuGPGuD54)、SOUL(BOmElv0WKNL2)、
skills(AaWicTLMi496)；SOUL 两端原文完全一致。全量磁盘扫描有 193 份 SKILL.md，但按已安装 Hermes 的真实索引核实，目前技能是
56 份；其余 137 份归档内容不自动同步或创建目标。56 份中，53 份有对应路径，
3 份缺少目标。31 份通过现有保守凭据检查（28 份有目标、3 份缺目标）；
其余 25 份含需复核的凭据标记，可能是文档示例，未核实前不自动复制。
一份已匹配技能的远端是不同富文本格式，另行保留复核。符号链接不跟随到
外部目录，当前真实索引没有这类文件。最终操作前重新盘点与验证摘要。

缺少的当前技能为 ai-model-release-research、delegation-lessons、
software-development/database-migration-validation。沿用既有路径结构时，
需新建这 3 个技能目录和 3 个 SKILL 笔记；USER.md 还需 1 个明确用途的目标。
这些是待确认的新增外部资源，不因“接入”或一次查找失败自动创建。

本文件描述实现契约与只读盘点，不代表代码已安装或业务双向同步已经验收。


## 发送回声和调度优先级

已由旧 HTTP 接收的 L1 来源在接管图谱后保持原修订不变；后续通知使用独立的
trilium.notification/1 来源，避免平台追加模板时使旧知识证据被错误判为过期。
接管前先登记明确的 managed_note_ids，不能等回写完成后才识别自身通知。
图谱快照水位排除纯传输通知/回声，实体与真实知识变更仍会使旧意图失效。

宿主持久保存事件游标、FIFO 待处理及中断中的 ID。平台修改和 Trilium 的受控
通知优先处理；本地文件使用 Agent 文件锁检查变更，避免只靠大图谱的整轮扫描。
普通分批轮询继续作为事件遗漏后的修复路径；错误与冲突可见，不能把通知已收
当作同步已完成。调度只请求已存在且已授权的绑定，不相信通知正文中的知识。
