# 本机真实 Trilium Core 验证

2026-11-29 只读确认本机已安装 pacman 管理的 triliumnext-bin 0.107.0-1
与 electron45-bin 45.3.3-1，复用原包，未安装新软件或修改包文件。
测试从 /usr/lib/triliumnext/app.asar 加载原生 Core、BackendScriptApi、
BNote、表结构、SQLite native binding 和 Becca loader。构建为
d83d7151f1c6d4292be88d8d34008f409b252f7f，与已读取的线上版本一致。

`integrations/trilium/installed-runtime.cjs` 仅允许项目 artifacts 内已有
0700 当前用户私有目录，并拒绝覆盖既有 runtime.db。新建的独立 SQLite
测试库使用 WAL，不加载任何已有用户库或启动桌面窗口。HTTP 组件测试
仅临时监听 127.0.0.1 随机端口，验证后关闭，不访问远端。
异步上下文及密码学由 Node 标准库适配，备份调度与外部平台功能未启动；
数据库事务、笔记、附件、缓存与脚本 API 使用实际安装包实现，不是这些
业务对象的模拟。没有验证密码加密、Trilium 服务器路由或消息广播。

测试覆盖：

- 默认写开关关闭；核实同版 Core 后，仅对合成目标临时启用测试工厂。
- 原生 BackendScriptApi 中执行条件写入，正文与 blobId 同时检查。
- 使用独立测试库中的合成 ETAPI 凭据，通过真实 BackendScriptApi 查询
  校验现代 id_secret 与旧式 secret；调用原生 markAsDeletedSimple 后，
  下一次认证拒绝。测试中恢复合成记录仅用于继续条件写入测试。
- 写后丢响应再提交，不新增 entity_changes 记录。
- 观察后人工改动正文时冲突，人工追加保留。
- 故障注入发生在实际 setContent 写入之后，真实 SQLite 事务回滚；
  按原生宿主回滚回调重载 Becca，确认数据库及缓存 blobId/正文都恢复。
- 附件实体及实际附件内容不变，原始 root 没有被目标写入影响。
- 表格协议经过真实 BNote 存取后仍可解码，人工富文本/附件引用保留。
- 退出进程后新进程只读重开同一测试库，重载原生缓存并读取正文、附件。
- 实际回环 HTTP 串联认证适配器、原生 BackendScriptApi 和 SQLite：
  错误凭据不新增写事件，正确凭据条件更新，重放不新增事件，原生撤销后
  下一次 HTTP 请求拒绝。请求上下文使用宿主适配的 AsyncLocalStorage。
- `script-module.mjs` 生成模块写入合成 backend code-note，经原生
  executeNote 加载，验证默认写入关闭、显式本机测试开关及认证；HTTP
  更新使用该实际加载模块。Web Crypto 来自运行时全局，不扩大 require
  白名单。后端脚本仅在隔离 Core 的内存配置启用，未改任何配置文件。
- 用安装包捆绑的 Express text/json 中间件重现正文解析顺序，经
  `parsed-handler.mjs` 导出的 request 处理 text/plain 内的 JSON；验证
  重放、重复键拒绝、application/json 拒绝、错误凭据拒绝。
- 隔离库的合成脚本设置 customRequestHandler 标签，经原生
  handleCustomRequest 匹配及 executeNote 执行，api.req/api.res 封装
  实际 HTTP 更新与恢复、拒绝旧版本覆盖。不是手工调用导出函数代替路由。
- 独立 Python 平台子进程使用已导入的合成身份/映射，原生库仅接收该
  合成 note 的初始正文；平台连接直接指向原生回环路由，不经过模拟响应。
  实际执行原子观察、持久计划、写意图、管理员队列、条件更新、观察账本
  和基线确认。原生 mutation 后刻意断开首次写响应，验证平台保存
  TRILIUM_TRANSPORT_ERROR 后以重新观察确认成功，发写调用仅一次。
  重开平台库核对任务成功和确认回执重放，原生正文 SHA256 与平台一致。
  这是双库/真实原生路由组合验证；没有启动完整 Trilium 服务器页面。
- 随后通过原生 BNote 直接修改同一合成 note 的实体说明及已采信关系，
  重新读取后只生成 pull proposal，未接受前平台仍保持旧值。显式 apply
  后原始 HTML 成为证据，旧关系修订保留，L3 召回转为新内容且 confidence
  仍为 None；平台重开后正文证据及召回一致。采信后注入中断，验证实体、
  关系、来源和基线整体回滚，然后同操作键重试成功。此修改是原生 API
  模拟人工编辑，不是完整 CKEditor 页面保存的证明。

测试专用 alias 针对本机已安装打包格式，入口前固定以下 SHA256，
版本或分块内容改变直接失败，不动态猜测新生产版本接口：

- chunk-BGX44GYP.mjs: 144a88adcb182b1289f49f02b12defc33c598de67ba0768d9eebf5f89712008e
- chunk-JT7SVQEP.mjs: 4f66718bbb854dc71aa1dd8cfdb2b74a26343abe110b038cd2b8d9de79078581
- chunk-P3M4PK4N.mjs: 6fd2cf5859b3282ff7266237d42d54819b3a4a59e9b0e6d64310f9928dcf2b78

与[官方 Core 初始化源码](https://github.com/TriliumNext/Trilium/blob/d83d7151f1c6d4292be88d8d34008f409b252f7f/packages/trilium-core/src/index.ts)
及[后端脚本 API](https://github.com/TriliumNext/Trilium/blob/d83d7151f1c6d4292be88d8d34008f409b252f7f/packages/trilium-core/src/services/backend_script_api.ts)
对应。包内私有 alias 只用于隔离测试，不属于计划部署的插件接口。

显式运行：

```sh
SERAPH_TRILIUM_RUNTIME=1 PYTHONPATH=tests:. python3 -m unittest test_trilium_installed_runtime -q
```

未设置该变量时测试跳过，不能据此声称运行时已验证。输出只有结果、
版本和摘要，完整结果 HTML 仅写临时私有目录并随测试清理。预期故障会
触发原生错误日志，由子进程测试捕获，不输出笔记内容。

这是实际安装版本的 Core 与本地 HTTP 组件集成验证，已覆盖原生自定义
路由匹配及脚本调用。它没有经过线上 HTTP 凭据认证、完整服务器启动、
实际 CKEditor 保存或跨实例同步。条件写入测试现使用 etapi-auth.mjs
认证适配器，真实令牌查询及撤销已在隔离 Core 和回环 HTTP 验证；没有读取线上凭据。
适配器仅接受 Bearer，逐请求查询、不创建令牌，拒绝重复认证头。
原始 HTTP 适配器要求正文未解析。已确认自带服务器先按 text/json
中间件解析，故另导出 request，要求 text/plain 保存 JSON 原文后再校验。
customRequestHandler 标签、路由匹配与 api.req/api.res 封装均已在隔离库
验证，未在任何已有用户库注册。服务器默认解析上限 500mb，
模块的 2 MiB 检查发生在解析之后；正式启用须在入口先限制请求大小，
不能把该模块当作提前阻止服务器内存分配的措施。解码前的 UTF-8 原始
字节校验亦未由此证明。
远端接口尚不存在，生产 runtimeVerified
和合并计划器 remote_cas_verified 均未开启；不能把本验证当作线上部署
或最终双向同步验收。

## 隔离编辑器验证及阻塞项

`SERAPH_TRILIUM_EDITOR=1 PYTHONPATH=tests:. python3 -m unittest test_trilium_editor_runtime -q`
通过现有 electron45 的 headless renderer 加载安装包中的真实 CKEditor 构建，
使用全新项目私有 profile、回环静态服务和无网络访问的独立 session。
没有打开已有 Trilium 窗口或笔记库。构建 src-DuxYjzQP.js 固定 SHA256
8a4500d4e6f123d6ddc24b341e9d7a93bbf5897e9b3e70afebf100c509b550cc。

最小配置（GPL、空工具栏）的 setData/getData 已验证实体与关系稳定 ID、
中文、多行文本、布尔 JSON 限定条件、空时间字段、人工粗体和附件链接。
这不是完整 Trilium 编辑器配置或实际页面保存的验收。

发现末尾换行会被编辑器转为末尾换行加未标记 NBSP。无法确定已有正文的
此字符是填充还是人工输入，仍报 TRILIUM_HTML_AMBIGUOUS_TEXT，不擅自
删除空白。新生成模板采用[明确 JSON 文本行](trilium-rich-text.md)保存
特殊空白，真实 renderer 已覆盖末尾换行、首尾/连续空格、制表符、NBSP
及 JSON 字符串空白的无损往返。完整页面配置及实际保存仍是开放验收项，
不能以该配置的样例通过宣称所有富文本无损同步完成。
