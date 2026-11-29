# Seraph Memory

**炽天使记忆** — fork 自 Holographic 记忆插件，增加 **LLM 实体提取层**。

## 为什么有 Seraph

Holographic 的实体提取只用**正则**（大写短语/引号/AKA），对以下场景完全失效：
- **中文名称**（如云存储服务名）
- **小写主机名**（如 `host-a`、`host-b`）
- **域名**（如 `example.com`）

Seraph 保留 Holographic 的全部优点（本地 SQLite、FTS5、HRR 向量、信任评分），
额外增加 **LLM 实体提取**：写入事实时调用 LLM 识别实体，正则识别不到的
中文/域名/小写名称也能正确建立实体关系。

## 安装

```bash
# 1. 克隆到 Hermes 插件目录
git clone https://github.com/your-name/seraph-memory ~/.hermes/plugins/seraph

# 2. 启用（替换 holographic）
hermes memory setup   # 选择 seraph

# 3. 启用 LLM 提取
# 在 ~/.hermes/config.yaml:
plugins:
  seraph:
    db_path: $HERMES_HOME/memory_store.db
    llm_extract: true
```

## 配置项

| 键 | 默认 | 说明 |
|---|---|---|
| `db_path` | `$HERMES_HOME/memory_store.db` | SQLite 数据库路径 |
| `auto_extract` | `false` | 会话结束自动提取事实 |
| `default_trust` | `0.5` | 新事实默认信任分 |
| `hrr_dim` | `1024` | HRR 向量维度 |
| `llm_extract` | `false` | 启用 LLM 实体提取 |

**LLM 提取复用 Hermes 模型配置**（`model.default` + `model.provider` + provider API key），
无需额外配置。聚合类 provider 会自动回退到可用的 OpenAI 兼容 provider。

## 与 Holographic 的差异

| | Holographic | Seraph |
|---|---|---|
| 实体提取 | 正则（大写/引号）| 正则 + **LLM**（中文/域名/小写）|
| 实体类型 | 无（unknown）| LLM 分类（server/domain/service/...）|
| 实体关系 | 无 | LLM 提取三元组（A -rel-> B）|
| 实体描述 | 无 | LLM 生成结构化描述 |
| 标题 | 无（content 截断）| title 字段（Trilium 友好）|
| 存储 | SQLite | SQLite（同构，自动迁移）|
| 检索 | FTS5 + HRR | FTS5 + HRR（同构）|
| 信任评分 | 固定增量（+0.05/-0.10）| **递减制**（见下）|

## 置信度机制

**Seraph 用递减制信任评分**（diminishing returns），区别于 Holographic 的固定增量：

```
helpful   → trust += 0.05 * (1 - old_trust)    # 越接近 1 加得越少
unhelpful → trust -= 0.10 * old_trust           # 越接近 1 减得越狠
```

- **收益递减**：低置信事实快速爬升（0.5 → 0.7），高置信事实需要多次确认才微动
- **不会饱和到 100%**：数学上逼近 1.0 但达不到——事实永远保留"可被证伪"的空间
- **证伪惩罚重**：一条"确认过"的高置信事实被推翻，跌幅大，符合直觉
- **可信度可比较**：trust 0.9 vs 0.6 有实际区分度（固定增量会一堆事实卡在 1.0）
- 通过 `fact_feedback` 工具（helpful/unhelpful）或 `fact_store update`（trust_delta）调整

## 记忆服务（可选组件）

Seraph 除了作为 Hermes 插件，还可以作为**独立 HTTP 服务**运行（`api_server.py`），
让外部工具（笔记应用、脚本、其他 agent）把内容异步写入记忆引擎：

| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/v1/memories` | 入队：`{note_id, title, content, tags}`，**202 即回** |
| GET | `/v1/queue/status` | 队列深度 / worker 状态 |
| GET | `/health` | 探活 |

**异步队列**：`pending_extractions` 表（与 facts 同库，WAL），`note_id UNIQUE` = 天然防抖
（重复编辑冲突 UPDATE，队列永远只有最新一条）；worker 线程后台消化 → LLM 实体/关系提取 → 写库。
重启自动恢复中断任务（processing → pending）；LLM 失败指数退避重试（3 次标 failed 留查）。
`note_map` 表存 note_id → fact_id 映射，同一笔记再编辑 = 更新原 fact（重建实体边）。

**Trilium 集成示例**（`trilium_memory_bridge.js`）：Trilium 事件脚本
（JS backend code note，mime 必须 `application/javascript;env=backend`），
`~runOnNoteContentChange`（isInheritable）挂图谱根，子树内笔记内容变化触发：
- 过滤：跳过 `#syncKey` 镜像节点（防回流循环）、`#memoryIgnore`（手动排除）
- 范围判定：祖先链含 `#hermesKnowledgeGraph` 标签（属性驱动，不硬编码 noteId）
- 事件语义：`api.currentNote` = 脚本自身，**被修改的笔记在 `api.originEntity`**

运行（需 Hermes venv：llm_extract 惰性 import hermes_cli 的 provider 配置）：

```bash
SERAPH_API_TOKEN=<token> /opt/hermes-agent/venv/bin/python3.12 api_server.py
# 默认监听 127.0.0.1:8787
```

依赖：fastapi + uvicorn（Hermes venv 安装）。鉴权 Bearer token 由环境变量提供，代码无硬编码密钥。

## 跟随上游

本仓库 fork 自 `NousResearch/hermes-agent` 的 `plugins/memory/holographic/`。
上游更新时同步：

```bash
git remote add upstream https://github.com/NousResearch/hermes-agent.git
git fetch upstream
git checkout upstream/main -- plugins/memory/holographic/  # 手动合并
```

## 许可证

同上游（MIT）。

## 检索和维护行为

中文及中英混合查询会在现有 FTS5 候选之外，补充基于中文双字片段的子串候选，
无需迁移数据库或新增依赖。包含英文标识的混合查询要求候选匹配至少一个英文
标识，避免仅凭“配置”等泛词召回无关事实。候选集保留分类与信任分过滤。
该补充通道需要扫描符合条件的事实，适合当前小规模个人记忆库；扩容后应评测
索引化分词或语义检索方案。它不提供同义词语义召回。

更新事实正文会失效旧实体关系并重建实体链接；启用 `llm_extract` 时，工具更新
也会重新抽取实体和关系。LLM 失败时保留新正文与正则实体，不恢复已失效的旧关系。
删除事实会清理其关系及存在的笔记映射。修改分类会同时刷新新旧分类的 HRR bank。

自检默认使用 SQLite 只读连接；`--report-only` 优先于 `--apply`，不会迁移数据库或
写入审查标记。只有 apply 模式才会确认 LLM 判定保留的实体，有引用的疑似噪音仍待人工审查。
报告模式仍可能调用配置的 LLM 进行分类；“只读”是指记忆数据库不被修改。

离线回归测试（不需要 Hermes、NumPy 或模型凭据）：

```bash
python3 -m unittest discover -s tests -p 'test_regressions.py' -v
```

## 代码与部署来源

本仓库是 Seraph 代码的统一来源。线上临时修复应回收到这里，经测试和提交后同步，
避免只凭部署目录的提交号判断文件已经一致。

- `llm_extract.py` 支持 Codex Responses 的完整 JSON 与 SSE 输出；不完整的流式结果不作为最终答案。
- `scripts/hermes-memory-sync.py` 纳入现有 Trilium 同步脚本，保留人工维护实体正文的保护。
  soul 当前运行路径仍为 `/home/joy/.hermes/scripts/hermes-memory-sync.py`，该文件是部署副本；
  后续修改以仓库文件为准，并核对部署副本的 SHA-256。
- 数据库、凭据、运行配置及本地 `artifacts/` 盘点资料不属于发布源码，不随源码同步覆盖。

完整离线检查：`python3 -m unittest discover -s tests -p 'test_*.py' -v`。

## 独立平台原型

三层共同记忆、统一纠错、Agent 共享范围与技能版本管理的本地交互原型见
[设计与使用说明](docs/platform-prototype.md)。
运行 `python3 -m http.server 8765 --bind 127.0.0.1 --directory prototype` 后打开本地页面。
原型支持演示资料或本机脱敏快照，页面操作仅修改内存，不回写线上记忆或技能。
只读导入现有资料：`python3 scripts/export_prototype.py`；生成的 `prototype/data/` 不纳入 Git。
原型行为验证：`node --test prototype/model.test.mjs`。

## 独立平台详细设计

[详细设计与实施顺序](docs/design/seraph-platform-detail.md) 定义三层持久化、自动策略、唯一性、证据评分、Agent 工具、插件和迁移边界。
[模型知识提案 Schema](docs/design/contracts/knowledge-proposal.schema.json) 为目标 v2 契约，尚未接入现有运行服务；当前原型仍使用 v1。

## 本地持久化核心

`seraph_platform/` 提供显式路径的 SQLite 核心库：稳定身份、不可变修订、独立 L3 接受版本、scope 授权、幂等事务、outbox 和带租约/fencing 的任务队列。无需新增依赖，不导入 Hermes provider，也不启动网络服务。

[第一阶段验收与调用方式](docs/design/persistence-acceptance.md)。该核心拒绝自动迁移旧 Hermes 数据库；现有插件及线上调用入口保持不变。

离线验收：`python3 -m unittest discover -s tests -p 'test_platform_core.py' -v`。

[迁移可行性与放行条件](docs/design/migration-feasibility.md) 包含已有脱敏快照的隔离试导入结果；未执行线上迁移。

## 本地离线迁移器

[离线迁移器与验收](docs/design/offline-importer.md) 支持旧 ID 和 Trilium noteId 持久映射、幂等导入、逐项对账及独立导入范围撤回。通过 `scripts/migrate_offline.py plan` 可先使用临时库验证；不连接线上，当前不支持增量批次或服务切换。当前持久化核心 schema 29，按版本追加升级，保留旧记录。

## Arch Linux 包

[PKGBUILD 与包验收说明](docs/design/arch-package.md)。`python3 scripts/build_arch_package.py` 构建包含持久化核心、离线迁移、认证工具接口与处理/同步组件的 pacman 预览包；`scripts/verify_arch_package.py` 可在项目目录解包验证，无需系统安装。包命令为 `seraph-memory-migrate`。

## 本地身份核查清单

[只读身份与失效引用核查](docs/design/identity-review.md)：生成笔记候选、类型/关系依据、失效引用和历史导出背景，不自动创建、合并、绑定或恢复知识。私有明细只写入项目 artifacts。

## 线上迁移总目标

[阶段计划与最终放行条件](docs/design/online-migration-goal.md)。总目标持续到真实 Agent 线上切换和恢复验收通过；离线工具、安装包及候选清单完成不代表迁移完成。

## 本机认证工具服务

[接口与检索边界](docs/design/local-tool-service.md)：以已有平台库运行 `python3 -m seraph_platform.service`，只监听本机；提供受凭据及 scope 双重约束的读写工具和当前版本关键词检索。已提供本机 MCP JSON 响应传输；已实现向量接口与 Hermes 本地适配；真实模型服务和线上接入仍待验收，未部署线上。

## 自动处理工作进程

[归档、提取与向量流水线](docs/design/pipeline-worker.md) 提供独立前台 worker 与单次处理工具，按事件归档 L1、提取候选知识并构建向量，支持重启续跑和模型变更后的分页重建。模型网络默认关闭；本地测试通过，不代表线上已部署。
