# 旧 HTTP 接收接口与持久化 L1

Schema 28 与可选 LegacyHTTP 适配器提供 POST /v1/memories、
GET /v1/queue/status、GET /health。入口默认关闭，未配置时不会把旧端口
或凭据自动解释成新范围。没有替换旧 api_server.py、安装服务或读取线上令牌。

## 启用与权限

CLI 在原 database/credentials/port 参数上增加 --legacy-http-bindings，指向
私有普通文件。文件必须归当前用户或 root、权限不允许组/其他人访问，
拒绝符号链接及超过 1 MiB 的文件。内容只允许 bindings 数组，例如：

```json
{"bindings":[{"credential_sha256":"<existing-credential-digest>","scope_id":"<existing-scope>","instance_id":"<existing-import-instance>"}]}
```

摘要必须已出现在服务凭据中，范围必须在该凭据的上限内，实例必须已导入
该范围且调用身份可读。未知或重复绑定、跨范围和缺失实例均拒绝启动。
不创建账户、实例或凭据，不读取 SERAPH_API_TOKEN 自动生成其他身份。
实际部署优先核实并安全复用已有认证，值不进入命令行、日志或版本库。

绑定为旧 HTTP 入口的凭据只用于其接收和状态查询，不能由此获得原生
/v1/tools/* 或 /mcp 权限；直接 ToolService 调用也有同样边界。
原生 Agent 使用经明确配置的原生凭据。每次重新检查现有身份/授权、范围、
期限和维护屏障；只读凭据可查询状态，不能写入。

## 接收与顺序

POST 保留 note_id/title/content/tags 包络和 202 响应核心字段
accepted、inserted、note_id。默认空标题/正文/标签；ID 必须无首尾空白。
请求总限 256 KiB、正文 UTF-8 限 200,000 字节，标题/标签各限 1,000/4,000
字符，拒绝非字符串、未知字段、无效 Unicode、已识别凭据内容和重复 JSON
字段。沿用 Host/Origin、单 Content-Length、禁止分块、连接超时与无正文日志。

accepted=true 仅表示来源和接收历史已在同一事务持久化到 L1，不表示事实
生成、实体创建、模型成功或 L3 采信。响应额外给出 revision、stored_as=L1、
processed=false 和 processing_status_requires_poll=true。202 具有 JSON 正文；
MCP 通知仍为 202 空正文，两者不能混淆。

legacy_http_revisions 以 scope/instance/note_id/revision 保存不可变接收历史、
标题/标签、来源版本、上游笔记来源引用和操作身份；heads 保持最新版本。
不把 note_id 当成 fact/entity ID，不根据标题建对象或修改共享旧事实。
原生 generic source_record 不能覆盖这些接收器管理的来源。

无幂等键时，当前内容包络相同不新增版本，首次返回 inserted=true，之后
同 ID 返回 false。新内容按到达顺序更新；元数据变化复用正文来源版本。
无版本的 A→B→A 无法区分真实恢复与延迟重试，保持旧入口到达顺序语义，
不声称解决乱序。上游需要可靠重试时应携带稳定 Idempotency-Key：原收据
跨后续更新和重启仍可重放，同键不同输入拒绝，不能把旧请求变成新的修改。

## 处理、查实和统计

正文进入 memory.l1/1 来源事件；已配置且明确运行的原生 dispatcher/worker
才会归档并调用版本绑定提取流程。空/空白正文保留来源、按 skipped-empty
计完成，不调用模型。该 HTTP 请求不会启动后台进程或调用模型。

新版本正文使旧接收来源及派生归档失去当前召回资格，历史保留；标题/标签
变化不使正文证据失效。已导入同 note_id 的来源建立谱系引用，待核实项、
无效祖先和其衍生输入不能通过旧接口绕过隔离。与 Trilium 同步来源使用
同一 note 根身份，不能仅因经过 HTTP 再算作独立证据。

状态查询只统计当前绑定实例的最新 note 版本，返回旧 queue 包络：pending、
processing、done、failed。状态来自实际原生提取任务；未配置模型或来源
待核实时仍为 pending，blocked 说明原因。done 表示任务完成或空正文跳过，
不代表 L3 采信。超过 10,000 项的兼容统计明确拒绝，需管理员检查。
旧快照的 138 条 done 历史仍在原始归档，没有伪造成新平台任务或显示为新
任务统计；返回 legacy_history_imported_as_tasks=false。

GET /health 在明确启用兼容入口时保留公开 status=ok，仍检查本地 Host/Origin，
不返回数据库路径。它只证明传输服务存在，不证明处理、同步或迁移成功。
旧健康检查若依赖 db 字段，实际调用方须调整和验证，不能假称完全字段等价。

## 本地验收与剩余边界

15 项专项（资源警告为错误）通过，包括真实 HTTP 202 JSON、去重、元数据
复用、到达顺序恢复、显式键重放与重开、旧证据失效、输入/来源/权限与停写、
绑定文件、隔离继承、模型夹具下 pending→processing→done、空正文零模型
调用、两次真实 CLI 进程 SIGTERM 重启，以及旧令牌不能获得原生管理权限。
跨连接同 note 并发仅保留一个来源和接收修订。
启用本地真实 Trilium Core/编辑器与目标 Hermes 源码的完整 Python 592 项
全部通过，无跳过，见 artifacts/packaging/legacy-http-full-regression.log。

仅使用合成模型验证流水线，真实 provider 未接入。尚未在 soul 启用绑定、
复用实际令牌或切换 8787；现有 0.3.0-6 不含 Schema 28。本轮完成传输与
持久化接收，不宣称已复刻旧模型实体抽取、旧 note_map 事实更新或完整运行
历史。正式替换仍须核对实际调用方、认证引用、Host/正文边界、常驻 worker
及端到端处理；继续保留 Hermes 和 Trilium 的现有访问。
