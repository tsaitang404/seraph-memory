# 结构冲突候选查询

`knowledge_conflicts` 是受认证的原生核心工具。参数为 scope_id、layer
（L2/L3，默认 L2）、可选已有 entity_id、limit（1–100，默认 20）。
只读扫描当前有资格召回的结构化断言，不创建任务、不调用模型、不修改
置信度、证据、采信或审核状态。

原有正反极性候选必须具有完全一致的知识种类、主体 ID、谓词、带类型目标值或
对象 ID、qualifiers 和 episode_id，并且极性一个 positive、一个 negative。
不按名字合并实体、不猜谓词同义、不假设每个谓词只有一个值。两个不同
目标或属性值默认不算矛盾。后续 Core 47 增加显式谓词单值规则下的不同正向值候选，见 predicate-policy.md；规则不改变核实状态。文本相似、字符串否定、跨语种推理和非结构化
事实未覆盖；返回 text_only_examined=false、absence_proves_consistency=false。

L2 比较当前修订，L3 比较采信修订，可能与当前提案不同。沿用召回的
权限、审核、来源谱系、撤回/替换、有效时间和自动晋升验证规则。
两条参与断言均需当前有效，因此时间必须同时覆盖查询时刻；未来、过期
或已被隔离的记录不绕过限制参与遍历。此工具不是历史冲突审计。

原版返回 method=explicit_polarity_candidates/1；后续 Core 47 使用 declared_cardinality_candidates/2，并返回固定规则修订。所有候选支持 left/right，原正反字段保留。每项保留完整结构化主张、参与
断言内容/原生 ID/修订、来源引用、采信版本及已有置信度，明确
verified_contradiction=false。没有虚构矛盾分数或核实结论。Agent 可以
通过现有 knowledge_feedback/verification 等工具进一步查实，不能把
候选本身当作已验证证据或直接修改其他知识的授权。

输入按断言 ID/修订确定性排序后分桶，先枚举对应正反桶，再枚举显式单值桶，最多合计取 limit+1
对；truncated 表示还有候选，count 是当前返回数，不伪造全量总数。
不提供稳定快照分页，重新查询需重新核对修订。响应超过 750,000 字节
要求降低 limit，不静默裁剪正文或证据。空结果不证明语义一致。

9 项专项验证只读/完整来源与版本、上下文/类型差异不误报、来源过期/替换
和审核隔离、L3 历史采信与 L2 当前修订、范围过滤、截断与确定性、鉴权、
大正文边界及真实认证 HTTP 描述/调用，资源警告作为错误通过。
启用本地真实 Trilium Core/编辑器和目标 Hermes 源码的完整 Python 543 项
全部通过，无跳过；日志位于 artifacts/packaging/knowledge-conflicts-full-regression.log。

这与旧 contradict 的实体重叠+HRR 内容分歧算法不同；旧算法只是启发式，
也不能核实矛盾。当前未把原名 contradict 暗中映射到不等价算法；原名调用
仅提供缺失 HRR 的显式诊断，见 legacy-fact-tools.md。旧整数事实到结构候选
的映射、语义查实任务及旧接口
兼容仍待完成。既有候选包未更新，线上没有改变。

Core 47 增量尚未打包或部署。规则查询/配置、历史与迁移边界见 predicate-policy.md；后续 Core 48 已将共享结构规则接入自动晋升/自动可靠召回保护，见 promotion-structural-holds.md。本查询仍只读；后台语义查实未完成，不能据此宣称实现自动矛盾裁决。
