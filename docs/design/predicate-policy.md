# 谓词单值与多值规则

状态：规则表在本地 Core schema 47 实现；后续 Core 48 接入结构晋升/自动召回保护，见 promotion-structural-holds.md。尚未打包、安装或部署。已验证的候选包 0.3.0-72 保持 Core 46 原样。规则是显式配置的解释约束，不是模型判定或已核实的业务事实。

## 持久化与工具

每个 scope 独立维护 predicate_policy_revisions 和 heads，历史禁止更新/删除。
默认 revision=0、predicates={}、origin=unspecified-defaults/v1；读取默认不写库。
未声明的谓词不推断为单值。配置形如 `{"predicates":{"owner":"single","depends_on":"multiple"}}`。
谓词必须与断言中的精确名字一致，不做大小写、同义词或空白猜测；最多 100 项，每名最多 100 字符。
值只能是 single 或 multiple；本接口不接收模型、来源正文、令牌或任意代码。

- predicate_policy_get：同 scope 的 read 查询当前规则。
- predicate_policy_history：read 分页查询不可变历史，before_revision/limit，最多 100 项。
- predicate_policy_configure：管理员完整替换规则，需 write、expected_revision、非秘密 reason 和稳定 operation_id。

配置在同一事务中写历史、head、operation 回执和 outbox。重复原请求复用原回执，
不是把当前规则回退到旧版本；写后应重新 get 取得当前状态。过期 revision 拒绝。
相同值不新增规则修订，默认空值同样不隐式创建配置。配置失败全部回滚；普通身份、
委派权限上限、冻结和恢复读取限制沿用核心规则，不增加用户或权限。

## 冲突候选

knowledge_conflicts 在同一个读取事务里固定规则修订及符合当前召回条件的知识，
结果包含 predicate_policy_revision/origin、temporal_scope=current_eligible_only，
method 为 declared_cardinality_candidates/2。

原有同主张正反极性检查继续存在，不依赖单值规则。显式 single 的谓词额外比较两个
正向断言：种类、主体、谓词、qualifiers、episode_id 完全一致，而带类型目标或对象 ID 不同。
multiple 和未声明的谓词不因多值产生此类候选。数字 1 与字符串 "1" 不悄悄等价，
同值转述不生成自身冲突；负向不同值不构成单值违规。条件或 episode 不同不跨组比较。

L2 使用当前有效修订，L3 使用符合当前召回规则的接受修订，保留候选与长期知识分离。
有效时间必须同时覆盖查询时刻，不扫描历史/未来区间。按实体筛选时，保留触及该实体
的候选对及其另一侧，不因先筛掉另一目标而误报无冲突；全部涉及对象仍在同一授权 scope。

所有候选有 left/right，保留完整断言、原 ID/修订及证据。正反极性候选继续提供原有
positive/negative 字段；新单值候选不伪造 negative。reason 分别为
opposite_polarity_same_structured_claim 和 different_values_explicit_single_predicate。
verified_contradiction 始终 false，候选不是自动纠错、核实或覆盖知识的授权。

确定性排序，先列原正反候选，再列单值候选；总输出最多 limit 项，通过 limit+1 标记
truncated。count 是本次返回数，不是全量冲突总数。正文过大要求降低 limit，不静默删证据。
没有稳定快照续页或语义穷举；空结果仍不证明全部知识一致。

## 自动化边界与迁移

配置及查询均不改置信度、acceptance、关系、实体、人工锁或审核状态，不创建查实任务，
不调用模型或外部服务。predicate.policy_changed 只记录规则变更，不等于已触发全库重评。
Core 47 阶段未把新规则接入晋升/可靠召回阻断；后续 Core 48 已通过独立有界检查接入保护和事件复核，见 promotion-structural-holds.md。后台语义查实仍未完成，不能把只读候选或结构暂停称作自动矛盾裁决。

迁移 46→47 只新增空规则表和不可变约束，不给既有谓词赋默认单值，也不改旧知识。
本地旧 72 包生成的真实 Core 46 合成库验证原表内容、ID、接受版本与 inode 保留；
注入失败 DDL 会整体回滚；旧 46 代码拒绝打开 47 且文件不变。该验证不授权升级线上库，
也不代表保留迁移后新增写入的降级方案已经实现。

专项涵盖 CAS、幂等/历史、无变更、权限、冻结、回滚、类型/条件/episode 区分、
对象筛选、L2/L3 分离、截断及真实认证 MCP。证据位于 artifacts/packaging/predicate-policy-*
和 predicate-schema47-upgrade.json；仅使用虚构数据，未改 soul、Hermes、凭据或权限。

本轮验证：26 项策略/冲突专项、144 项相关回归及完整 1367 项 Python 测试通过，完整测试按既有约束跳过 12 项可选宿主测试。资源警告按错误处理。完整日志：artifacts/packaging/predicate-policy-full-tests.txt。

## 设置界面

设置页提供“关系取值规则”，按当前空间读取完整配置，支持新增、移除声明及查看分页历史。新增行默认多值，未声明仍不推断单值；名称与知识中的关系精确匹配。读取失败不展示可编辑空规则。

保存前以表格展示原有与拟保存的完整规则，要求填写原因并确认，沿用管理员权限和版本核对。已知版本冲突保留未保存表单，停止重复提交过期版本；用户可明确放弃未保存内容后重新读取。网络结果不明时保留同一操作标识和原请求，重试不随底层表单变化。切换页面后的旧响应不更新新页面。

本地验证：214 项前端测试与 27 项 Web/规则后端测试通过，后端涵盖真实 Cookie/CSRF、幂等、版本冲突及只读身份拒写。浏览器使用虚构会话和实际界面资源核对单值改为多值的保存前对照，未提交保存；该预览不替代真实认证测试。临时预览监听已关闭。没有调用模型、Trilium 或线上服务，没有改变权限或 Hermes 访问。本次未打包或部署。
