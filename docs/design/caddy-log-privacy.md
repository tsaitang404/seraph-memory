# OAuth 回调的 Caddy 日志隐私

应用关闭请求日志、返回 no-store/no-referrer，并在回调页面发请求前清除地址栏，
不能替代理层的日志处理。Caddy 的正常访问日志和代理错误日志都可能包含请求
URI、Referer、授权头或响应 Location。以下仅为本地验证过的候选编码器，
不是线上配置已安全或可以部署的声明。

## 可复用的编码器片段

先定义片段，再复用实际已有 logger，在对应 `log` 块中 `import seraph_oauth_log_privacy`。
不改变转发的 URI、请求头、Cookie、正文或响应，只改变日志编码。

<!-- seraph-oauth-log-privacy:start -->
```caddyfile
(seraph_oauth_log_privacy) {
	format filter {
		wrap json {
			message_key ""
		}
		fields {
			request delete
			resp_headers delete
			headers delete
			error delete
			err_trace delete
			uri delete
			url delete
			config delete
			body delete
			request_body delete
			response_body delete
		}
	}
}
```
<!-- seraph-oauth-log-privacy:end -->

Caddy 的 `msg` 不能通过普通字段过滤器删除；这里给 JSON 编码器设置空的
message_key，不输出可能包含自由文本的消息。保留时间、等级、logger、响应
状态、耗时、字节数和错误 ID 等结构字段。请求对象与响应头整块删除，覆盖
未知参数名、重复参数、Referer、Location 及默认头脱敏之外的字段。不是只
按 `code`、`state` 等几个参数名替换，也不会把秘密变成哈希留在日志里。

代价是相应日志不再提供 URI、请求头和错误正文。必须在正式变更前评估排障
影响，使用保留的错误 ID、时间和状态定位问题；不能临时把原请求重新记下来。

## 正式使用前的范围核实

先读取并核实已有 Caddy 配置的全部 logger、writer、include/exclude、服务器
及域名映射，复用原名称和输出位置。访问 logger 与 `http.log.error` 的运行时
出口都必须覆盖；不能只给域名的 access logger 加编码器后宣称错误日志也安全。
默认 logger、额外文件、stderr、journal、集中日志、CDN/WAF 和已有自定义模块
均需单独检查。不要为绕过这一核实而创建备用站点、logger 或服务。

本地验证器在独立临时 Caddy 中同时处理默认和访问 logger，仅用于演练。
它的全局配置不是可直接替换生产配置的模板。若生产默认 logger 同时服务
其他站点，先明确影响范围和授权，再做最小修改；保持已有权限、Hermes 路径
及其他路由不变。配置变更按既有 etckeeper 流程审核，不直接复制本例上线。

这不是任意 Caddy 插件或任意版本的日志白名单保证。第三方编码器、请求正文
捕获、外部错误包装及额外自定义字段可能另有输出，必须核实。正式配置不得
启用未经验证的 debug、log_credentials、额外请求/正文日志。历史日志不自动
清除，需先核实引用、保留与处置要求；本轮不删除线上日志、不轮换现有凭据。

## 本地实际代理验证

使用 pacman 已管理的 Caddy，或在项目私有验证目录内解包且验签的官方 Arch
包。不安装另一份系统服务，不使用未核实下载的二进制。例：

```sh
python scripts/validate_caddy_privacy.py \
  --caddy /usr/bin/caddy \
  --work-dir /absolute/project/artifacts/caddy-privacy
```

验证器只监听 127.0.0.1，关闭管理 API、自动 HTTPS 和配置持久化，把 XDG 数据
及临时文件限制在指定私有目录。生成的授权码、state、Cookie、Bearer、正文、
Location 与未知头均为合成标记，不读取线上配置或凭据、不访问真实供应商。
正常转发的 URI、Bearer、Cookie、普通头、正文及响应 Location/Set-Cookie 必须原样保留；不要求保留 HTTP 代理按协议移除的逐跳头。日志必须不包含任何标记。代理故障必须生成
真实 502 和结构化错误日志，并满足同样检查。未加编码器的对照运行必须能
捕获标记，否则不能将“没有日志”当作脱敏通过。进程退出、临时目录清理后
仅输出计数与布尔验收结果，不输出标记或日志正文。

依据：[Caddy log 的过滤器与编码器配置](https://caddyserver.com/docs/caddyfile/directives/log)。
正式目标版本、全部实际日志出口和部署验收仍待核实；本轮不修改线上服务。

2026-12-01 本地验证使用官方 Arch extra 的 Caddy 2.11.7-1，先以本机 pacman
提供的 Arch 公钥材料核对包签名，再只在项目目录解包运行。对照和保护运行
各 7 次请求、6 次完整转发和 1 次真实代理错误；对照同时在访问/错误记录中
发现合成标记，保护日志均无标记且保留全部 7 条访问记录及 502 错误记录。
这是该版本、这份候选配置和合成路径的结果，不代表线上版本或所有出口已覆盖。

实际平台接口的可选集成验收：设置 `SERAPH_CADDY_BINARY` 为同一个已核实的
二进制，运行 `python -m unittest discover -s tests -p 'test_callback_proxy_privacy.py'`。
该测试使用真实网页适配器和合成账号，验证回调 GET 的 no-store/no-referrer、
无效完成请求的拒绝、代理 502、原授权状态未变，以及两个日志出口不含标记。
默认构建不自动发现或运行系统 Caddy，需由操作者显式提供。
