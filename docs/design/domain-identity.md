# 域名强标识的核心规范化

状态：本地源码实现，Core schema 46 不变。仅扩展既有 entity_create，不建立替代实体库、名称索引或远端资源。尚未构建包含此增量的安装包、未部署。

## 精确适用范围

命名空间必须是大小写精确的 `domain`，不按显示名称或 type_key 猜测命名空间，也不把其他供应商资源、Zone、主机、DNS 记录或文件键归入域名。其他 namespace 保留适配器规范化后精确匹配的原有语义，路径大小写不被改写。提取器仍只能引用提供的实体 ID，未开放模型自行生成或合并实体。

域名键使用 python-idna 的 IDNA2008 与非过渡 UTS46、STD3 规则，转为小写 ASCII A-label，去除一个 DNS 根末尾点。Unicode 输入和相应 punycode 对应同一个键；例如 `faß.de` 与 `fass.de` 保持不同，不使用 Python 标准库旧 IDNA2003 编码替代。URL、通配符、账号形式、实际 IP 地址、非法标签及上下文不合法的 Unicode 被拒绝。不进行 DNS/注册商查询，不据此认证所有权、证据真实性或来源独立性。实现依据：[python-idna 维护者文档](https://pypi.org/project/idna/)。

规范化新键最多 253 个 ASCII 字符，允许原输入末尾根点；单标签长度等 IDNA 约束由库校验。实体名称仍由原显示名称保留，不随复用请求改名。

运行依赖为 Arch 官方 extra 的 python-idna；本机已有 pacman 管理版本 3.20-1，本次未安装软件。缺少依赖时 domain 创建明确返回 IDENTITY_NORMALIZER_UNAVAILABLE，不回退到另一套可能合并不同域名的规范。下一候选包须声明此运行依赖。

## 旧键、唯一性与事务

创建或复用在原 entity_create 的写事务、授权及冻结检查内执行。完整扫描本 scope 的 domain 键，对旧非规范键做同样规范化比较；原键字节、实体 ID、名称和修订均不改写。不跨 namespace 或 scope 推断别名。

规范键只对应一个已有 entity_id 且类型兼容时复用，多个键同属一个实体仍只计一个身份。若规范后对应多个 entity_id，即使其中有完全相同的标准键，也返回 IDENTITY_AMBIGUOUS，保留冲突供显式审核，不抢先返回第一个、不自动迁移关系或合并历史。类型不兼容同样拒绝。无匹配才创建规范键；SQLite 原写事务及唯一索引使并发请求最终只注册一个新身份。

扫描最多 5000 个键，超过预算明确返回 IDENTITY_NAMESPACE_LIMIT，不能依靠局部扫描断言无冲突。既有非法 domain 键不重写也不当成合法键的匹配证据。大规模持久规范键索引、旧非法键审核以及身份合并/拆分仍待实现，不把有界扫描当作已完成容量目标。

原始请求 payload 的幂等指纹不改成规范键指纹，因此原版本成功请求精确重试仍返回原回执，即使其旧键现在发现歧义。回执只证明原操作，不重新证明当前唯一性；使用同一 operation_id 改写输入则 OPERATION_REUSED。新请求会执行当前完整冲突检查。失败不新增 operation、实体、修订或事件。

## 证据与限制

本地专项覆盖 IDNA 差异、大小写/根点/Unicode/punycode、旧键复用与多身份冲突、类型与私有范围、并发连接、重开、扫描截断、缺依赖、原回执和现有 ToolService 边界。另以旧封存 0.3.0-70 包实际创建大小写变体，确认新版拒绝歧义、复用唯一旧键、保留全部实体/键/修订及原请求回执。

证据：artifacts/packaging/entity-identity-tests.txt、entity-identity-regression.txt、entity-identity-old-package.json。数据均为本地虚构对象，没有读取线上库、连接 soul、调用模型/Trilium、修改 Hermes 或权限。尚不提供全命名空间消歧、弱名称自动复用、L1 未解析引用自动注册、身份合并/拆分或向量语义唯一性保证。
