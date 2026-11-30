# 处理 Skill 的离线 Git 交换

Schema 33 增加不可变 skill_git_links，将确切处理 Skill 修订关联到 Git 对象
包含关系。当前阶段仅支持处理提示词的 JSON 包，不执行 Agent 的 SKILL.md、
资源脚本或仓库钩子；Git 仓库认证、凭据配置、受信拉取/推送与评测流水线仍待接入。

## 包与证明

skill_git_export 只导出已发布版或内置模板，格式 seraph.processing-skill/1：
skill_id、source_revision、release_version、固定 manifest 与 content_digest。
manifest 仅包含 purpose、instructions 和核心固定输入输出契约。导出没有写入
仓库或创建提交；真实记忆、向量和私有画像不在导出模型中。

本地读取器明确指定既有仓库、完整提交 ID 和相对 JSON 路径；只读取 Git 对象，
不读取工作区替代提交，不 checkout、不 fetch、不运行过滤器或钩子、不写仓库。
禁用全局配置、替换对象、可选锁、延迟拉取和传输协议。以对象大小和总证明
128 KiB 限制拒绝过大对象，子进程设超时。Git 为可选宿主依赖，不安装软件。

```sh
python -m seraph_platform.skill_git_reader \
  --repository /absolute/existing/repository \
  --commit COMPLETE_COMMIT_ID \
  --path skills/memory.extract/skill.json \
  --output /absolute/new/private-proof.json
```

输出文件为 0600，已存在时拒绝覆盖；终端只显示证明摘要和边界元数据。
读取器和平台均校验 SHA-1 或 SHA-256 commit/tree/blob 链，拒绝摘要不符、
目录穿越、符号链接、子模块、可执行文件、重复 JSON 键、非 Skill JSON、
凭据样值及试图改变核心契约的 manifest。仓库脚本不会作为指令执行。

## 导入与提交关联

skill_git_preview 是只读的当前头与内容差异预览，返回精确 plan_digest。
skill_git_import 要求同一证明、计划摘要、预期头、原因与稳定操作 ID；在同一
事务内追加草稿和来源收据。并发修改拒绝；收据失败时草稿也回滚。相同逻辑
仓库/提交/路径重复导入返回既有修订，不重复创建对象，不回退新头。导入不会
发布、改动固定缓存或已排队任务。原发布流程仍单独审批。

skill_git_bind_release 仅管理员使用，关联已经发布、且 manifest 摘要和版本标签
完全相同的修订；预期头 CAS 防止核对期间变化。它不创建提交、不发布或推送。
skill_git_links 分页展示不可变历史。页面提供证明预览、草稿导入、明确发布
关联、导出正文和来源记录；同步菜单的 Agent 可执行技能暂不纳入该协议。

## 信任边界

对象哈希只证明这些字节位于所给提交和路径内。任何人都能创建相同内容的提交，
因此 repository_label 只是非秘密逻辑名称，不是仓库 URL 或身份凭据。
repository_membership_verified 与 signature_verified 始终为 false；本阶段
没有验证提交属于用户认可的上游、分支、签名者或审核流程，不据此自动发布。
未来受信 Git 插件必须复用既有仓库与独立 secret reference，经授权后拉取并
记录实际仓库/引用观察；不得把本阶段对象证明包装成真实仓库认证成功。

## 本地验证

10 项 Git 专项覆盖实际 SHA-1/SHA-256 仓库、精确提交、脏工作区不替代提交、
钩子不执行、类型/摘要/路径拒绝、权限与头版本、幂等、事务回滚、重开、HTTP
和已发布修订关联。页面专项验证导入固定计划且不发布、导出精确发布版。
真实浏览器用合成 Git 仓库完成校验预览、草稿导入和来源回读，活动内置模板
保持；截图 artifacts/skills-git-import.jpg。

离线 Schema 32→33 验证旧数据/ID保留、画像重开、完整性/外键及旧包打开原备份。
没有连接真实 Git 仓库、模型或 Trilium，没有安装候选或变更线上服务。

### 候选 0.3.0-36 / Schema 33

884 项 Python（11 项可选环境跳过）、18 项 Trilium Node、105 项界面 Node
通过。解包候选再执行 173 项 Git/Skill/缓存/画像/HTTP/知识/显式 Hermes 专项，
零失败、错误或跳过；MCP 读写、幂等、权限边界、过期凭据拒绝、完整 L1 导入
及重开检查通过。运行代码和界面资源与候选清单、当前仓库一致。

包 SHA-256：db544513d3739221f4a111c962b5ac93e2969c1930040c3826566b91aed4a172。
元数据收据 artifacts/plugin-migration/checks/profile-candidate36.json。
未安装该候选，未连接真实 Git/模型/Trilium；临时合成服务、仓库、数据库、证明
和解包目录已清理。仓库认证、凭据设置、受信自动拉取/推送仍未实现，整体原型
目标继续保持，不把本阶段完成当作完整 Git 插件已上线。

0.3.0-38 增加[仓库设置与原生 HTTPS 读取](git-repository-reader.md)。只有原生
后台实际观察且证明匹配时，新增来源才记录历史分支观察；原离线来源不回填
信任，签名与当前 ref 新鲜度仍未验证。配置和明确读取已实现，写入/推送和
周期自动同步仍未实现，未操作真实仓库或线上服务。
