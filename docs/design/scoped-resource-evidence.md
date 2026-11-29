# 盘点 JSON 的作用范围身份线索

本模块补充 identity-review 的名称/别名/类型候选，不批准绑定，不创建实体，
不代表资源现在仍在线。输入是已导入并逐行核对的快照笔记，不是可信指令。

## 提取规则

resource_evidence.py 只解析“原始盘点记录”标题下的单个 JSON 对象代码块。
其他章节的示例代码不参与。缺失/多个代码块、重复 JSON 键、非有限数、
未结束代码块、保护笔记、类型冲突或不支持的 ID 形式均不能产生身份键。
不运行脚本，不调用模型或外部接口，不输出原始 inventory、正文、DNS 内容、
绑定配置、令牌或凭据；报告只保存摘要、来源记录摘要和范围关系的来源指针。

现阶段支持 Cloudflare DNS、Workers，以及用于范围核对的 Zone/Account：

- DNS 键包括 Zone ID 与记录 ID；[DNS Record Details](https://developers.cloudflare.com/api/resources/dns/subresources/records/methods/get/) 路径同时要求两者。
- Worker 键包括 Account ID 与脚本名；[Workers Scripts](https://developers.cloudflare.com/api/resources/workers/subresources/scripts/) 用账户路径限定脚本。
- 范围只来自同一根盘点对象的显式 zone_id/account_id，或所属域名/所属账户
  关系指向的、具备明确类型和盘点 ID 的笔记。不能凭域名或账户显示名猜测。
- 范围冲突、引用缺失或指向不支持类型时保留未决；不默认选第一项。
- 记录名称/类型和 Worker 名称必须与本笔记声明一致，不能借代码块中的其他
  对象 ID 代表当前笔记。相同 ID/名称在不同范围下不视为同一资源。

即使键一致，也只是快照中声明一致的候选证据，不证明当前 API 状态、独立性
或最终语义身份。没有匹配更不能证明旧实体不存在，因为旧实体未必有可核对
的盘点键。审批、来源核实和原生身份绑定仍走独立流程。

## 本地核查命令

```sh
python3 scripts/build_scoped_resource_review.py \
  --source-db artifacts/real-migration/private/source.db \
  --notes-json artifacts/real-migration/private/notes.json \
  --audit-db artifacts/real-migration/private/verified-package-0.3.0-3/target.db \
  --output artifacts/real-migration/private/identity-review/scoped-resource-evidence.json \
  --verify-existing
```

首次生成时不传 --verify-existing；拒绝覆盖已有证据。核查会先复用完整来源
账本和目标基线校验，拒绝带待处理 WAL 的不可变读取，然后核对所有输入文件
摘要。输出只能在项目 artifacts 下的私有目录中，文件 0600。verify-existing
重新计算并与已有报告完整比较，不写回或替换。脚本不访问线上 Cloudflare、
Trilium 或 Hermes；查询官方接口文档与查询用户资源是不同操作。

本次真实数据覆盖 249 篇：32 条 scoped inventory hints、56 条范围未决、
161 条类型暂不支持。与全部快照笔记及已有绑定比较，未发现可由这些键建立
的重复笔记/旧实体候选。所有决定仍 pending，没有登记、合并或绑定。

9 项专项覆盖作用范围隔离、来源章节限制、重复键/坏 JSON/多代码块、
标题和类型冲突、缺失和矛盾范围以及凭据不进入结果；完整 Python 回归
451 项通过，启用了本地真实 Trilium Core/编辑器及目标 Hermes 源码。
现有报告成功无写入复核，源数据/账本和旧候选包保持不变。

当前模块与生成器只在工作区实现，尚未进入 0.3.0-3 候选包。其他资源类型、
缺失范围的来源补证、实时只读核实与最终身份决定仍未完成。

## 后续当前观察

同一现有连接的只读提供方核对已为 80 条 DNS 确认当前范围，56 篇缺失的快照内范围获得单独的当前证据；6 个 Worker 的读取因 403 保留未核实。参见 [current-resource-evidence.md](current-resource-evidence.md)。原报告不覆盖，不把新的观察写成历史事实或身份审批。
