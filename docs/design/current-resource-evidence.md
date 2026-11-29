# 当前只读观察与旧快照的身份核对

本轮复用现有 Cloudflare 连接，仅 GET 读取账户、Zone、DNS 元数据和已知
Worker 的 settings 访问状态。没有新增资源、调整权限、重新认证、取得新令牌
或修改现有连接；Hermes 访问路径不变。读取 settings 的响应正文不保留。

## 当前证据范围

账户和 Zone 列表核对完整分页：1 个可见账户、5 个可见 Zone。每个 Zone
的 DNS 完整分页读取共 82 条，仅保留记录 ID、名称、类型、Zone ID、账户 ID，
不保存 DNS content（可能包含验证材料）、配置、凭据或 Worker 代码。
当前观察的范围是此连接可见的资源，不声称覆盖不可见账户。

快照中的 80 条 DNS 记录均按记录 ID、名称和类型在可见范围内唯一匹配。
其中 56 篇原先没有足够的快照内 Zone 证据，现在增加当前观察来源的范围
候选键。原 snapshot_status、原始正文、盘点 JSON 和旧资源键均保留，不把
当前观察伪装成旧快照当时已知的事实，也不自动批准绑定。

加上当前匹配的 1 个 Zone 和 1 个 Account，249 篇中得到 82 条当前范围
证据。161 篇尚未在此实现中支持。所有身份决定仍 pending，登记和合并为零。

## 访问拒绝不是删除

Worker 列表返回空，但 6 个已知脚本的 settings 读取均返回 HTTP 403。
因此 Worker 的状态明确为 WORKER_ACCESS_DENIED，不推断它们已删除、无用
或不存在。保留既有权限；不重连扩大范围，不改用其他身份绕过拒绝。
旧快照中已经声明的 Worker 范围仍可追溯，但不视为当前已核实资源。

## 判定边界

current_resource_evidence.py 为纯核对函数，不联网或写库：

- 检查只读标记、观察时间、账户/Zone 范围、所有分页和逐 Zone 记录总数。
- 分页不完整、账户错配、重复记录或包含 DNS content 等额外字段时拒绝。
- 未知范围的同一记录 ID 若在多个 Zone 中出现，保留歧义，不选第一项。
- ID 对应的名称/类型变化、已知快照范围与当前范围矛盾时保留冲突。
- 未观察到只意味着当前可见范围没有观察到，不等于全局不存在或授权删除。
- 不输出原始 provider payload；通过捕获摘要和记录索引回溯私有元数据。
- 不改变输入、原始来源、审核、实体、关系、L3 采信或线上资源。

观察时间使用各捕获批次记录的完成时间，并非所有请求的原子时刻。Worker、
账户/Zone、DNS 分别保留对应批次时间。重复离线复核不刷新这些时间。

## 复核已有证据

```sh
python3 scripts/reconcile_current_resource_review.py \
  --source-db artifacts/real-migration/private/source.db \
  --notes-json artifacts/real-migration/private/notes.json \
  --audit-db artifacts/real-migration/private/verified-package-0.3.0-3/target.db \
  --scopes artifacts/real-migration/private/identity-review/cloudflare-current-scopes.json \
  --resources artifacts/real-migration/private/identity-review/cloudflare-current-resources.json \
  --worker-checks artifacts/real-migration/private/identity-review/cloudflare-worker-access-checks.json \
  --output artifacts/real-migration/private/identity-review/cloudflare-scope-reconciliation.json \
  --verify-existing
```

脚本本身不联网，先验证完整源账本和目标基线，随后检查所有输入文件摘要；
verify-existing 只比较重算结果，不覆盖文件。不带该参数仅允许新建私有报告，
拒绝覆盖且输出仅限项目 artifacts。快照、元数据、报告均保持私有。

当前 82 条 DNS 中有 2 条没有对应快照内的原始盘点记录，另存
cloudflare-current-scope-drift.json，仅给出捕获索引和摘要，没有新建笔记或
自动导入。这说明最后切换仍需新鲜快照/停写或增量机制，不能拿本次静态
对账代替线上一致性保证。

8 项专项与完整 Python 459 项通过，包含本地真实 Trilium Core/编辑器及
目标 Hermes 源码。完整报告已经无写入重算验证一致；当前代码和脚本尚未
进入既有 0.3.0-3 包。源快照、旧候选包及线上配置未改，正式切换仍未授权。
