# 显式登记独立笔记身份

本地身份清单中的 independent_entity 是提案。已有 DecisionExecutor.apply
继续拒绝隐式创建；pending、候选排名和没有候选均不构成创建授权。

新的 NoteIdentityRegistration.register 是单独的管理操作，默认关闭，必须
同时具备管理权限、完整通过契约校验的独立实体决定、明确 allow_create=True、
当前决策头及稳定 operation_id。只处理指定 review_id，其他决定不会被执行。
它不是真实身份已核实的自动判定器；审核者仍需核对资源范围和与既有实体的
区别。外部云资源、令牌、连接和服务不会被这个操作创建或修改。

## 身份与证据

登记前核对实例、批次、导入行序号和完整记录摘要，以及原始笔记来源修订。
只接受完整的未保护文本笔记；类型未知、标题类别与标签冲突或重复标签矛盾
要求先核实。注册名称保留来源标题，不复制整篇 HTML 当实体描述，也不执行
笔记内容、脚本或模型指令。原文仍在原始来源和导入账本里。

实体唯一键为当前 scope 内 trilium.note/1 + digest([instance,noteId])，不是
名称，也不是旧试验库 UUID。实例为本次导入的来源实例，与现有导入/同步映射
一致，不宣称跨实例的全局物理资源身份。已有键复用，类型冲突拒绝，不覆盖
已有实体的新名称；已有导入绑定或不同的有效绑定先要求明确对账，不建立副本。

创建/复用实体及绑定解释在同一事务提交；绑定记录复用既有 decision overlay，
其有效动作为 bind_entity，decision_json 完整保留原 independent_entity
审核决定及其文档摘要。不会修改原始 trilium_bindings、legacy_refs 或导入行。
来源漂移、过期决策头和写入中断均不能留下半个实体或半份绑定。操作重放前
重新检查当前权限。

补偿只撤销绑定解释并保留实体及来源历史。再次获准登记时复用原稳定键；
不把补偿解释为物理删除，也不把实体登记当成事实核实或 L3 采信。

## 本地命令

```sh
python -m seraph_platform register-note \
  --database /absolute/local-target.db --principal <existing-admin-id> \
  --batch <existing-batch-id> --report /absolute/review.json \
  --decisions /absolute/reviewed-decisions.json --review-id note:<note-id> \
  --operation-id <stable-operation-id> --allow-create
```

初次 expected_head 为 None；再次处置时必须提供准确的 --expected-head。
没有 --allow-create 的调用明确失败。命令只接受已有本地目标文件，不初始化
新库，不自动批准清单。文件加载拒绝重复 JSON 对象键，错误不回显原文。
本命令没有远端部署步骤，也没有新增网络认证入口。

## 验证与当前限制

13 项专项覆盖默认关闭、原执行器不变、幂等/重启、补偿后复用、来源漂移、
整单回滚、撤销权限/批次、稳定键复用且不重命名、CLI、已有绑定、过期决策头、
范围隔离和未知/冲突类型；启用本地真实 Trilium Core/编辑器及目标 Hermes
源码的完整 Python 回归 442 项通过。

真实 249 篇清单的原始来源摘要均一致，结构允许进入审核登记流程，但这不
证明应创建 249 个实体。其中 132 篇有旧实体候选，必须继续比较身份；所有
决定仍 pending，登记执行数为零。结构核对详情仅保存在私有
artifacts/real-migration/private/identity-review/registration-readiness.json。
27 条失效引用不允许通过本入口恢复、重定向或假造连续身份。

当前仅工作区实现；0.3.0-3 既有候选包保持原样，不含本新增模块和命令。
上线前仍需重新打包及完整切换验收，不能套用旧包报告证明新功能已入包。
