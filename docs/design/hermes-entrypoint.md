# Hermes 配置加载入口

可选配置 legacy_instance_id 将旧工具名固定到一个已导入实例，只启用
已支持的添加、读取、版本绑定修改/撤回、实体读取/类型修正与反馈；默认关闭，不具备旧实体维护等动作的完整
兼容性。详见 legacy-fact-tools.md。未知实例初始化失败，不另建连接或实例。
实体改型必须先同会话 fact_store(get_entity,entity_id)，再 update_entity_type，
详见 entity-type-history.md；不会因已知旧整数 ID 自动读取新版本后覆盖。

`seraph_platform.hermes_entrypoint.register(ctx)` 适配 Hermes 现有注册约定，
`packaging/hermes/seraph` 是保留 seraph 名称的未激活入口模板。
线上插件目录尚未切换。入口模板已包含在已安装的 0.3.0-11 中，
包安装不等于 Hermes 选用了新入口。

后续真实发现验证发现：只转发 register 的模板没有 Hermes 发现器所需的
MemoryProvider/register_memory_provider 标记，直接调用 collector 的历史测试
未覆盖这一点。模板现补充准确的 MemoryProvider 说明，真实目录发现可识别；
新增专项实际调用 find_provider_dir/load_memory_provider，启用 host 隔离并
验证代理对象、真实工具写入/召回和子进程清理。捕获的目标 0.23.1 源码上
6 项宿主测试均通过。测试子进程显式加载工作区或选定解包 site，不能据此
宣称线上 gateway 已切换。0.3.0-8 归档与线上安装不含此修正，需新候选包。

默认只读当前 Hermes profile 的 plugins.seraph.platform 配置；缺失或
非法配置直接失败，不退回旧库、不搜索其他插件、令牌或服务。
允许字段 endpoint、scope_id、credential_ref、credential_file、
archive_sessions、delivery_path、producer_id、timeout、replay_limit、file_bindings、
legacy_instance_id、legacy_retrieval_mode。
未知字段拒绝，避免把明文 token 混入配置。archive_sessions 为布尔值；
开启时必须有稳定 producer_id 和显式绝对 delivery_path；关闭时不接受
投递路径或 producer_id。timeout 为 1–300 秒，replay_limit 为 1–100 项。

`legacy_retrieval_mode` 默认 `native-structural`；有固定导入实例时可选择
`legacy-no-vector` 保留旧无向量词法回退。后者拒绝包含 HRR 向量的实例。
这一配置及检索修复已随 0.3.0-13 安装，但线上配置未启用，详见 hermes-recall-compatibility.md。

配置结构示例（路径、现有空间 ID 由操作者填入）：

```yaml
plugins:
  seraph:
    platform:
      endpoint: http://127.0.0.1:8766
      scope_id: EXISTING_SCOPE_ID
      credential_ref: secret://seraph-agent
      credential_file: /absolute/private/credentials.json
      archive_sessions: true
      producer_id: hermes-primary
      delivery_path: /absolute/private/delivery.db
      timeout: 30
      replay_limit: 20
```

凭据 JSON 文件通过已有 private-file loader 验证，只允许受保护的普通
文件。文件中用 credential_ref 作为键；实际令牌不放配置、日志或版本库。
每次请求只重新读取指定文件，失败不缓存旧令牌、不自动认证。投递文件
所在目录须已有、当前用户所有且 0700，数据库 0600；不自动建系统目录。
同一引用不得改指其他主体；身份变化需另行处置旧队列，避免错投。

可选 file_bindings 只允许 memory 和 user，分别对应当前 profile 的
memories/MEMORY.md 与 memories/USER.md；不接受任意源路径。每项配置
cache_id（已有缓存 UUID）、state_path（绝对私有状态文件）；首次建立
基线需成对给 initial_hash 和 initial_revision，且两边原文必须一致。
已有状态只验证绑定，不自动覆盖内容，也不会反复按初始版本重置基线。
没有匹配的初始元数据则拒绝绑定；不自动创建同名缓存。

```yaml
      file_bindings:
        memory:
          cache_id: EXISTING_CACHE_UUID
          state_path: /absolute/private/memory-binding.json
          initial_hash: VERIFIED_LOCAL_SHA256
          initial_revision: 1
```

首次加载完成后，已提交的内置 memory add/replace/patch/remove 通知会触发
完整文件同步，不把 content 片段当成整份文件。失败/待批准的写入由真实
MemoryManager 筛掉；绑定使用同一 MemoryStore._file_lock。冲突与网络
失败不会回滚已提交的本地写入，也不覆盖另一边。平台新增本地工具
seraph_file_sync / seraph_file_status，参数只允许已配置的 target，状态不
含原文。宿主常规通知可能吞掉异常，Agent 应查询状态并处理冲突。
同步不改变 Hermes 已冻结的会话系统提示词；最新缓存可经原生工具读取，
刷新内置提示词的安全生命周期仍需完整 Agent 验证。当前没有后台轮询。

入口绑定注册时的 profile home，initialize 拒绝绑定不同 home。
每个 register 创建独立 provider，identity_signature 包含目标绑定、
producer 和配置路径散列。队列首次初始化时打开并重放至多 replay_limit
项；失败保留原文，recovery_status 返回数量。限制是项数而非总耗时，
大量历史积压仍需调度恢复，不能保证一次启动清空所有积压。
shutdown 关闭自有队列；关闭后不可重新使用该实例，重新 register 获取
新实例。初始化投递失败会清除已加载工具描述，防止半初始化继续服务。

2026-11-29 在本机 pacman 管理的 Hermes 0.23.2-1 中，用真实
plugins.memory._ProviderCollector.collect 加载该模板的 register，
由真实 MemoryManager 注册与初始化。测试使用临时 profile、合成凭据，
验证读取配置、完成检查点、拒绝另一 profile、凭据失效保留待投递原文、
凭据恢复后重新加载自动补发。另验证文件初始基线、提交成功才同步、
完整内容保留、工具参数边界和两边变化冲突状态。未验证完整隔离插件进程发现、真实网关
轮询、线上 Hermes 或正式 pacman 安装，因此仍不满足线上切换验收。
