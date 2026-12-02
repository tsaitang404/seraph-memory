# 持久化核心第一阶段验收

日期：2026-11-29。实现入口为 `seraph_platform/`，数据库 schema v1。本阶段是可离线调用的后端核心库，不启动服务，不修改既有 Python 插件入口或浏览器原型的数据源。

## 验收目标

### 数据持久化与身份

- [x] 显式指定本地数据库；重新打开以及新 Python 进程均能读取已提交的完整来源正文。
- [x] 新库默认权限 0600；SQLite 启用外键、WAL、FULL 同步和 busy timeout。
- [x] 初始化 schema 在事务内完成，并发首次打开不会重复初始化；记录 schema 版本与定义摘要，拒绝未知版本、摘要不一致及缺失核心表；注入迁移语句不完整后，所有建表回滚。
- [x] 拒绝既有 Hermes/其他数据库，不自动迁移；用模拟旧库检查拒绝前后文件字节不变。
- [x] 实体、断言、来源使用稳定 UUID；强外部键/规范断言键由唯一索引约束。
- [x] 同名但不同强键的实体不合并；相同强键类型不一致返回身份冲突。
- [x] 历史修订追加保存，SQL 触发器阻止来源、实体、断言、接受历史与 outbox 的原地修改/删除。
- [x] L2 当前候选与 L3 接受指针独立；接受/争议/撤回均有独立历史。新候选不覆盖已接受正文。

### 事务与权限

- [x] 每次请求重查 principal 及 scope 权限；撤销授权后幂等回放和 worker 提交同样被拒绝。
- [x] 跨 scope 来源/实体引用拒绝；不以去重结果泄露其他 scope 对象。
- [x] 同一 principal 的 operation_id 与输入摘要绑定；重复输入返回原结果，不同输入拒绝复用。
- [x] expected_revision 做并发比较更新；竞争同一版本只有一个成功。
- [x] 业务写入、操作结果和 outbox 同一事务提交；注入异常后全部回滚；当前修订指针另受延迟外键约束，指向不存在的历史版本时提交失败并回滚。
- [x] 支持嵌套本地事务，使用 SAVEPOINT；外层失败回滚多个已执行的内部命令和任务。
- [x] 实际子进程在未提交事务中退出后，数据库没有半写入记录且完整性检查通过。

### 队列与恢复

- [x] scope 内 dedupe_key 唯一，相同任务不重复创建，不同输入复用相同键会被拒绝。
- [x] 任务保存输入版本、到期时间、次数、租约 owner、lease_until 和 fencing_token。
- [x] 多连接同时领取同一任务，只有一个 worker 成功。
- [x] 支持续租、指数退避、最大尝试次数、终止失败和取消；重试回执可安全回放。
- [x] 进程退出后，未过期租约不被抢占；到期后可由其他 worker 领取，fencing_token 增长。
- [x] 过期或旧 fencing token 不能续租、提交或重试；没有新 worker 接手时，过期 owner 仍不能提交；处理 effect 中途租约过期时也回滚该次业务和任务完成记录。
- [x] 输入版本落后则任务 superseded，不执行提交 effect。
- [x] L3 acceptance 单独作为任务版本引用，L2 新候选不错误作废仍有效的 L3 任务。
- [x] 完成任务及其本地业务 effect 原子提交；effect 抛错则业务、operation、事件和完成状态一起回滚。
- [x] outbox 转任务与 delivery 标记同事务提交；重复 dispatcher 不重复投递。

## 本次验证结果

执行：

```sh
python3 -m unittest discover -s tests -p 'test_platform_core.py' -v
python3 -m unittest discover -s tests -p 'test_*.py' -q
node --test --test-reporter=dot prototype/*.test.mjs
git diff --check
```

最终验收结果：新增核心验收 47 项通过，Python 总计 67 项通过，浏览器原型模型 78 项通过，共 145 项。测试使用仓库 `artifacts/platform-core-tests/` 下的独立临时数据库，结束后自动清理。并发检查使用独立连接；崩溃检查实际启动子进程并异常退出，不仅是 mock 健康检查。

## 使用方式

无需安装新依赖，使用 Python 标准库。仅由可信本地调用者初始化一个新的独立数据库：

```python
from pathlib import Path
from seraph_platform import PlatformStore, Session, JobQueue

# 示例路径；真实运行由本地管理员明确选定，不能指向 Hermes 原库。
path = Path('artifacts/local-platform.db')
store = PlatformStore(path)
try:
    # bootstrap 仅允许空平台首次运行。后续复用既有 principal ID，不再 bootstrap。
    owner = store.bootstrap('个人空间', '本地管理员')
    session = Session(owner['principal_id'])
    scope_id = store.create_scope(session, '共同记忆')
    with store.transaction():
        source = store.record_source(
            session, scope_id, system='local-example', external_id='observation-1',
            content='仅用于本地验证的观察。', operation_id='example-source-1')
        assertion = store.create_assertion(
            session, scope_id, body={'text': '仅用于本地验证的观察。'},
            source_id=source['source_id'], source_revision=source['revision'],
            operation_id='example-assertion-1')
    queue = JobQueue(store)
    jobs = queue.dispatch(session, scope_id, consumer='extract.v1',
                          event_types=['source.recorded'])
finally:
    store.close()
```

此示例仅说明调用方式，不作为反复初始化脚本。bootstrap 返回的 principal ID 是本地身份标识，不是 API Token。

## 调用约束

- `Session` 是可信进程内身份，不是 HTTP/MCP 认证。不得直接把客户端传入的 principal_id 包装为 Session。
- admin 在其 workspace 内有管理权限；普通身份使用 `read / write / accept / work` 显式授权。没有普通 Agent 默认 accept 权限。
- `accept()` 仅为策略引擎/授权人工编辑提供原子接受原语，本阶段不计算证据分、不自动批准模型结论。
- `create_entity()` 首阶段接收适配器已规范化的强键；后续 domain 命名空间已增加核心规范化和有界旧键冲突检查，并提供只读 entity_identity_lookup，见 domain-identity.md。其他命名空间仍由可信适配器提供精确键；名称消歧、自动合并或拆分尚未实现。
- `assertion_evidence` 当前仅绑定同 scope 的完整来源修订，不代表来源已被查实，也没有 strong 或可信度字段。
- 来源正文首期保存在 SQLite 的不可变修订中，以保证归档与事务一致；后续再接外部内容寻址 blob。未实现附件存储。
- 当前跨 scope 实体引用全部拒绝；公共身份目录与跨范围授权解析待后续实现。
- 队列版本引用支持 source、entity、assertion、acceptance；策略、Skill 和模型版本可放在不可变 payload 中，但专用配置版本校验尚未接入。
- `complete(..., effect=...)` 只接收可信应用层本地数据库回调，须使用同一个 store 和正常授权命令。模型输出、插件脚本和网络请求不能作为 effect 执行。重试完成提交必须提供相同的 result 输入摘要。
- 队列为至少一次领取和幂等提交，不承诺外部网络操作 exactly-once。worker 应在数据库事务外计算、在完成事务中检查版本并应用本地结果。
- 当前仅初始化 schema v1；未来 schema 更新须添加明确版本化迁移，不允许修改旧定义后直接覆盖已有数据库。

## 未纳入本阶段

真实模型与 Embedding、证据评级和阈值评估、自动晋升策略、L1 客户端文件投递、HTTP/MCP 认证与服务、常驻 worker 调度器、Trilium/Git 插件运行、画像/Skill/图谱布局后端持久化、旧库数据迁移、备份恢复工具及线上部署均未启用。

现有 `store.py / api_server.py / retrieval.py / llm_extract.py / plugin.yaml` 未修改。第一阶段核心验证通过不等于真实 Agent 接入或生产迁移完成。

## 当前源码完整回归（2026-12-02，521acbc）

在已提交且干净的源码 521acbcb3c3a807d727fd13c8c9f6b339ce89d64 上重新执行 Python 全量发现，2016 项运行、2003 通过、13 跳过，无失败或错误，耗时 397.117 秒。本次覆盖此前身份状态投影、结构缺席证明以及报告回执与本地交付日志类型校验，不能再以旧版本 1994 项结果替代本次证据。

13 项实际跳过的测试 ID 和原因与 read-authority-snapshot-declared-skips.json 完全一致，要求显式 Hermes/Trilium/Caddy 宿主环境，未当作通过。原型 JavaScript 349 项通过、无跳过。日志 core60-current-full-regression.txt、core60-current-js-summary.txt 与绑定源码提交及日志 SHA-256 的 core60-current-regression-receipt.json 均位于 artifacts/retrieval-capacity/。

该结果仅证明当前本地回归集合通过，不证明完整产品目标完成。容量门槛继续未通过；十万断言、HTTP 并发、真实模型质量和当前版本宿主验收仍需单独核实。本轮未打包、安装、推送、修改线上/Hermes或调用真实模型。


## 十万条首次请求分段诊断（本地实验，未启用）

验收工具新增首次请求独立的阶段墙钟/线程CPU统计，14项工具测试通过，确保
不混入预热与后续请求；阶段是嵌套的，不能直接相加。静态合成十万断言、一万
实体、单HTTP客户端，使用现有候选索引、预处理与结果投影，首次约2779.58 ms：
事实检查1567.53 ms（内含候选查询2.93 ms），结果投影构建980.60 ms；身份
校验三次合计2.08 ms，认证0.13 ms。返回完整结果、与原路径一致、读取零写入，
全部表清单不变。开启探针有测量开销，不与此前无探针运行作受控性能比较。
报告 `deferred-http-100000-cold-phases.json` 的脚本及平台源码摘要已回读匹配。

针对这次定位的投影开销，另用真正经过原生门禁的十万条合成返回记录，进行
列式存储离线探针。未改运行时缓存格式；所有记录经过压缩往返后，规范结果
字节及全量结果摘要均一致。使用当前实际投影字典，列式编码约250.75 ms，
级别1字典压缩约200.82 ms、估算占8,351,202字节，仅余37,406字节；级别3
字典压缩约234.51 ms、估算占8,196,061字节。无字典级别1超过8 MiB限额。
当前原生投影占8,019,561字节。上述时间不包含全部事实检查与规范结果摘要
生成，不能作为端到端提速或真实缓存准入证明；尤其级别1容量余量很小，不能
直接替换现有格式。报告 `actual-body-columns-100000-probe.json` 保存源码/探针
摘要与往返证明，位于 `artifacts/retrieval-capacity/`，已回读核对。

本次只增加本地诊断和形成格式实验依据。冷查询容量目标仍未达到；未打包、
安装、推送、部署或改变Hermes访问，正式缓存格式和默认开关保持不变。


## 同格式压缩初始化复用（本地实现，默认关闭）

保持原有zlib级别6、字典、64条分块、摘要和缓存格式不变。仅在一次投影构建
开始压缩时创建初始压缩器，各块复制其未写入正文的字典状态，再独立压缩并
结束流；模板不进入缓存条目或跨调用状态，复制失败回退原有逐块新建方式。
8 MiB仍为缓存条目计量限额，不是构建期间进程总内存上限。

十万条代表性合成记录/1563块的纯压缩实验，三轮交替顺序计时：逐块新建为
408.46/411.27/395.01 ms，复制初始状态为360.14/363.19/348.25 ms；每个压缩
字节均一致，全部块解码回原文。该离线实验不等于HTTP容量验收，记录在
`compressor-template-probe.json`。接入后136项相关回归通过，涵盖仅初始化一次、
不保留压缩器、字节/分页一致、复制失败回退及原有权限/时效/损坏保护。

实际十万断言/一万实体/十客户端带认证环回HTTP，执行槽1、使用原有候选
索引/预处理/结果投影：首次广泛查询2705.32 ms，30次计时请求均正确、
无预热失败，后续样本p95为19.54 ms，结果总量100000。结果投影计量
8,020,996字节，低于8 MiB，无准入或解码失败；读取零写入，全部表清单
不变。报告 `compressor-template-http-100000.json` 的脚本和平台源码摘要已
回读匹配。此运行与此前独立语料不能作为受控A/B，未证明总体显著提速。

上述日志/探针均位于 `artifacts/retrieval-capacity/`。首次查询仍约2.7秒，容量
门槛未通过。未构建新包、部署或改变Hermes访问，实验选项继续默认关闭。


## 准备结果的整批编码（本地实现，默认关闭）

先前线程内cProfile记录混入selector/poll等待帧，父子累计时间不一致，已在
`native-eligible-100000-profile-receipt.json` 标记拒绝用于归因，保留原始记录。
重新在HTTP线程启动前，以单线程原生只读连接分析同样十万断言/一万实体。
`native-eligible-direct-100000-profile.txt` 无上述等待帧，父子调用关系一致，
收据逐文件绑定并核对d37f22e基线源码；完整结果、HTTP核对和读取零写入均通过。
分析期间来源检查约63 ms，更多时间在取数、证据整理和结果编码。分析器有
开销，不将这些时间或随后HTTP预热条件当容量成绩。

准备结果全部同类型时，先整批编码正文占位元数据，再用严格占位符个数证明
一一对应后插入原有规范正文。JSON字符串转义引号，元数据中的额外body:null
会增加计数，此时回退既有逐条安全编码；混合/普通结果保持原路径。正文自身
的嵌套字段在证明之后插入，未知字段、Unicode、NUL、摘要/游标及压缩格式不变。
139项相关回归通过，含随机嵌套元数据、占位符歧义回退、整批仅调用一次编码、
缓存损坏/限额及来源/权限/时效等原有门禁。

同一十万条合成记录、64条分批、每批交替先后顺序的三轮纯编码对比，d37f22e
基线为349.38/375.39/391.17 ms，新路径213.75/232.72/242.75 ms；每批输出
字节和解码记录全部一致。该受控对比仅证明编码环节收益，不是HTTP容量结果。
记录在 `batched-encoding-ab.json`，含两版源码和探针摘要。

随后实际十万断言/一万实体/十客户端的带认证HTTP验收，执行槽1、现有候选
索引/预处理/结果投影开启：首次广泛查询2596.43 ms，30次计时请求均正确，
无预热失败；后续样本p95为18.05 ms，完整总量100000。投影占8,019,817字节，
低于8 MiB，无准入或解码失败；读取零写入，全部表清单不变。
`batched-encoding-http-100000.json` 的脚本及平台源码摘要已回读核对。与此前
独立生成语料的HTTP结果不构成受控A/B；冷查询门槛仍未通过。

以上文件位于 `artifacts/retrieval-capacity/`。未打包、部署或改变Hermes访问，
实验选项保持默认关闭；未删减来源检查或返回内容来满足性能目标。


## 预处理取数减负（本地实现，默认关闭）

仅预处理L2普通词法读取省略未使用的accepted_revision、review_revision和managed
三列；输出所需的当前修订、采信修订、状态、审核和置信度字段不变。L3/晋升
冲突查询保留原形状。同一次授权读取内规范化实体名称一次，供SQL保守筛选与
匹配评分共用，不跨请求缓存。PreparedResultBody的导入移出逐事实热循环。
141项相关回归通过，含字段差集/同名字段值核对、30条共用实体仅规范化一次、
改名后重新读取及原有权限、时效、分页、来源和缓存损坏保护。

先运行十万断言/一万实体/十客户端的带认证HTTP：首次2596.29 ms，30次计时
请求全正确、无预热失败，后续样本p95为18.79 ms，结果总量100000。投影计量
8,022,271字节，低于8 MiB，无准入或解码失败，读取零写入、全部表清单不变。
`slim-prepared-http-100000.json` 已回读匹配脚本/平台源码摘要；此次独立语料的
HTTP没有可确认的整体性能改善，不将与此前不同运行的数字作受控A/B。

随后在HTTP线程启动前，同一十万断言/一万实体数据库、同一原生只读连接上，
对f3dc85c基线与新路径预热后交替先后顺序测量四轮，双方均关闭结果投影，
完整读取包含原有结果摘要生成。基线1895.66/1914.08/1960.05/1883.66 ms，
新路径1875.37/1845.87/1846.24/1804.90 ms，中位数1904.87→1846.05 ms，
约3.1%的原生读取收益。每轮完整响应一致、读取零写入，后续HTTP和全表清单
核对也通过。`slim-native-controlled-ab.json` 保存同库/交替顺序证明和源码/探针
摘要；它不是首次HTTP容量成绩，不能外推显著的总体提速。

上述报告位于 `artifacts/retrieval-capacity/`。冷查询容量目标仍未达到；未打包、
部署或改变Hermes访问，缓存限额、返回内容及默认关闭状态保持不变。


## 原生拒绝条件提前筛选（本地实现，默认关闭）

仅在已认证预处理的普通L2词法路径，把既有采信状态、当前修订审核状态与
可选min_confidence判断复制为SQL保守条件，使已被原逻辑排除的正文不跨越
SQLite取数边界。原Python判断、实时来源/血缘与时效门禁继续保留，不增加
采信能力，不改L3、晋升冲突或无预处理的回退路径。阈值仍使用绑定参数。
143项相关回归通过，包含verified/rejected/needs_review、retracted/disputed、
阈值边界、无审核行、旧修订审核不继承，以及只取实际合格正文的运行核对。
首轮有一处新测试误以为低分verified会一直保留：实际既有自动策略已将其转回
needs_review。新旧路径原本已一致，修正预期后复验通过，未降低默认回查策略。

同一原生只读数据库十万断言/一万实体、全部未审核，min_confidence=0.5，
双方关闭结果投影、预热后交替顺序测四轮：e06d1b8基线571.38/553.02/
563.20/558.82 ms，新路径11.18/11.17/11.07/10.81 ms，中位数561.01→11.12 ms。
每轮响应一致、合格总量均为0、读取零写入。后续未带阈值的HTTP结果核对及
全表清单检查也通过，但该探针不提供新的十客户端容量成绩。

`sql-gates-native-controlled-ab.json` 保存同库/交替顺序和源码/探针摘要，已回读
匹配，位于 `artifacts/retrieval-capacity/`。这是特定置信度筛选、零命中场景的
收益，不证明无阈值的全量广泛查询提速；不得用它替代原冷查询容量要求。
未打包、部署或改变Hermes访问，实验选项保持默认关闭，整体容量门槛仍未通过。
