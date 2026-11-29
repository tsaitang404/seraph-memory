# Trilium 三方合并计划

`trilium_merge.plan` 是纯计划器，不连接 ETAPI、创建笔记、修改图谱或确认
同步成功。输入为共同基线、平台当前结构区、笔记当前结构区，以及独立
人工 HTML。尚无富文本编解码器、持久映射或真实笔记双向执行，不应把
内部 JSON 格式当作最终面向用户的笔记模板。

内部结构区 seraph.trilium/1 固定一个实体 UUID，字段 name、description、
type_key，及按稳定 assertion UUID 索引的 body/status。修订与原始 noteId
将由外部映射维护；计划器不靠标题或正文猜身份。实体身份改变拒绝，
实体类型更改标记冲突。结构校验不等于实体端点、证据和权限已校验，
实际回写仍须通过核心命令与当前修订检查。

普通字段递归比较共同基线：一边变化采用该边；两边同改但结果相同可
推进基线；不同字段可合并；同一字段两边变化结果不同时标记精确 JSON
Pointer 路径冲突。列表按整体值处理，不擅自做集合运算。布尔值与数字
严格区分。输入不被改动，人工 HTML 原样返回，包含富文本与附件链接。

笔记新出现而平台未知的 assertion UUID 需核实，不自动创建；原有结构块
缺失不等于删除平台知识；笔记单独改变状态需要人工裁决，不能凭改文本
自我采信。冲突计划中的 merged 仅是未提交预览，保留平台冲突值，不能
自动应用。所有结果 applied=False，即使两边一致也需宿主确认并保存基线。
baseline_advance_required 提示共同内容相对旧基线发生变化，防止重复冲突。

## 远端并发边界

2026-11-29 核对 [Trilium 官方 ETAPI OpenAPI](https://github.com/TriliumNext/Trilium/blob/main/apps/server/src/assets/etapi.openapi.yaml)：
正文更新接口定义未声明版本条件参数。不能把先 GET 再 PUT 当作原子
CAS，或假定 If-Match 会被旧版本验证。需要核实线上版本，并验证具备
原子比较写入能力的 Trilium 服务端伴随插件；或在明确停写范围内运行。
本轮未新增伴随插件、令牌、笔记或服务，也未安排线上停写。

未验证远端 CAS 时，只要计划需要推送，即返回 blocked 和
REMOTE_COMPARE_AND_SET_REQUIRED；纯回流仍只是 proposal。参数
remote_cas_verified 仅为可信宿主将来传入的能力证明结果，不是 Agent
可用来绕过检查的公开工具参数，更不表示本轮已经实现远端原子写入。

五项纯函数测试覆盖不同字段合并、同字段冲突、人工区保留、不修改输入、
严格类型比较、身份和类型更改、新 ID、块缺失、状态修改与无 CAS 推送
阻断。已接[持久映射](trilium-persistent-mapping.md)及[显式 L3 修正事务](trilium-l3-pull.md)；
真实导入核实清单、普通叙述进入 L2、笔记删除 tombstone、富文本往返
和完整远端失败恢复仍待实现。
