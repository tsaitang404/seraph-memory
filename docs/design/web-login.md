# 账号登录与 HTTPS 入口

网页使用独立的本地账号密码登录，Agent 继续使用已有 Bearer API。
网页登录不会改变 Hermes 身份、空间授权、已有接收凭据或 Trilium ETAPI 权限。
网页登录的数据来自平台持久化数据库，不发布 prototype 中的快照或模拟编辑。

## 边界与存储

- 网页进程仅监听 127.0.0.1:8788，反向代理绑定明确的 HTTPS origin。
  Host 必须匹配；不信任客户端自报的转发头或身份。
- 账号绑定已有平台 principal 与明确的 scope 上限，每次操作仍校验实时权限。
  不从用户名推断管理员，不开放注册，不把网页登录转换为管理员 Bearer。
- 密码采用 scrypt（N=131072，r=8，p=1，独立 16 字节盐），不保存明文。
  会话为 256 位随机秘密，服务端仅保存摘要，账户数据库权限 0600。
- __Host-seraph_session 设置 Secure、HttpOnly、SameSite=Strict、Path=/，无 Domain。
  会话最长 90 天，重启后保留；退出撤销当前会话，改密撤销全部网页会话。
- 所有 POST 要求精确同源 Origin、JSON 请求体；已认证操作额外要求会话绑定的
  X-CSRF-Token。未知账号与错误密码返回相同错误，失败限额持久化，15 分钟窗口内
  单账号最多 5 次、全局最多 100 次失败。已有登录会话不受登录限额影响。
- 响应禁止缓存，拒绝被 iframe 嵌入，页面只使用包内脚本和样式，以 textContent
  展示知识内容。请求日志不记录密码、Cookie 或原文。

会话策略参考 [OWASP Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)。

## 运维

新增程序和网页资源由 pacman 安装；网页单元和 /etc/caddy/Caddyfile 分别由
chezmoi、etckeeper 跟踪。网站使用独立账号库，不改主知识库 Schema 30。
账号库位于 ~/.local/state/seraph-memory/web-accounts.db，属于私有运行状态，
不提交 Git。备份时必须作为独立的敏感数据库使用 SQLite backup 协议封存；
知识 FrozenExport 不包含它。丢失账号库需要重新设置账号，已知会话全部失效；
恢复旧账号库后应通过 password-reset 重置密码并撤销旧会话。

首次创建管理员须由主机所有者在交互终端执行，复用已有身份元数据：

```sh
seraph-memory-web user-add --username admin \
  --identity-file ~/.local/share/seraph-memory/migration/identity.json
```

命令提示输入并确认至少 12 字符的密码，不接受命令行明文密码或非终端输入。
密码恢复使用 `seraph-memory-web password-reset --username admin`，不会重建账号
或修改平台授权。网页可以修改密码；改密后需要重新登录。

网页当前提供真实工作台、L1 查看、实体分页、配置文档查看及版本化编辑、插件状态，
尚未把原型的全部图谱布局和编辑交互迁入生产网页；不能把原型功能视为已经上线。

## 上线验收（2026-11-30）

已上线 https://seraph.sadd.ing，pacman 包 0.3.0-19。管理员自行设置密码并实际登录，
浏览器刷新仍保持认证。账号复用原所有者及空间，Hermes 访问不变。
公网匿名数据请求返回 401；隔离账号库连接真实平台的只读验收通过，退出后旧会话
失效。正式账号库没有测试账号。源包 740 项 Python 测试（10 项环境跳过）、
18 项 Node 测试通过；soul 候选包 134 项测试全通过。
网页单元、反向代理及 DNS 对象的追踪记录见 production-cutover.md。
