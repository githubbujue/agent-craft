# 第八阶段多知识库：隔离验收与部署边界

状态：多知识库/Auto/权限边界已通过隔离验收并在正式本机部署。原默认共享库保留；企业演示共享库已创建但因网络安全门禁拒绝仍为空，未声称23份已进入正式库。

## 验收环境及重要限制

- 使用独立 Windows 本地端口 MySQL 33418、Redis 36418、Java 18188、Python 18189、Vite 13188，真实独立 MySQL、Redis、FAISS 与实际 React/Vite 代理、Java SSE、Python路由和数据库持久化；合成普通用户 A/B、同数字 ID 的合成管理员验证角色分离。
- Python 载入明确离线 MockEmbeddings（4维，故意令全部文档向量相同以压力测试 ACL，非语义质量评估）、固定问题分类/改写与模拟生成，限制网络到本地测试实例，保留真实 L1/L2/L3 代码、检索、向量索引、鉴权、SSE 状态机、缓存/日志和 DB 事务。未产生真实模型/搜索/embedding 请求；此前正式 RAG 测评数据不被此次安全测试替代。
- Java 最终 **164/164**，0 失败、0 跳过，其中 MySQL/Redis 摘要集成6项实际在独立服务执行；Python **497/497** 完整 DNS/socket 阻断回归，0失败/跳过（3现有依赖警告）；前端 **15/15** Node回归并完成 Vite production build。实际HTTP通过 Vite proxy，Windows headless浏览器进程启动失败，未声明完整视觉/手动交互验收。最终发布包清理纯空白后重新离线编译，158项通过、6项真实基础设施测试因已清理独立设施显式跳过；此前同逻辑164/164含6项实测均通过。正式上传路径修复新增2项回归后，最终离线全量166项（160通过、6项明确隔离基础设施跳过，无失败），专项45/45通过。
- 真实 HTTP 验收分两次执行，首轮41项与继续30项（其中登录、前端路由、内网401共3项重复）；Python实际停止/重启后又11项（前3项重复），即总82次PASS检查实例，扣除跨轮重复的3项×2后76次独立检查实例。不同账号的拒绝案例分别计数。失败诊断不计PASS：首轮脚本的MySQL旧事务快照未看到新会话标记，以新连接实际验证；管理轨迹SQL曾因混合字符集返回500，改为二进制精确ID谓词后重建Java、完整回归、实际原入口复验；缓存权限为既有业务4030+HTTP200且data为null，不误称HTTP403。
- 一次旧摘要集成测试探测到默认数据库而运行了合成专用夹具，因尚无第八阶段列失败，随后执行了精确只读清理核验：该固定合成所有者+标题会话0、合成上下文0、测试消息0、候选ID孤儿消息0、对应精确Redis缓存键0，原数据库仍无新隐私列。测试自带清理已完成，无额外清除或读取业务正文；已知临时合成插入/删除和自增序号推进。后续所有构建明确禁用真实基础设施或通过独立端口/datadir preflight 后才启用。不得依赖默认探测隔离。

## 实际功能结果

| 验收 | 结果 |
| --- | --- |
| 历史迁移 | 5条合成旧文档/块/会话/QA/运行记录指纹不变；重复2遍，默认ID1、FK、旧私有标记false |
| ACL | A/B各仅可见共享+自己的个人库；同ID管理员仅共享；篡改kbId/owner、默认库改名、共享写权限、跨账户查看/下载/删除/重试拒绝 |
| 默认兼容 | 旧调用不传模式只引用默认库ID1和历史索引 |
| AUTO | A/B实际同步/SSE L1引用仅对应3个授权库；L1/L2均1次query embedding（跨3库复用），L3两子题各1次；管理员AUTO仅共享 |
| 手动/并发 | 手动外人ID在embedding前HTTP403；并行A/B实际SSE各仅引用自身选择的私库，唯一end/saved |
| 私有上下文 | 普通旧会话false、A/B AUTO触及私库标记true；Admin QA / agent trace / eval / dashboard 不返回私人证据；直接私有轨迹隐藏；会话删后仍隐藏 |
| Cache与公网 | 管理员只看已知缓存聚合，原始key/值/逐key和批量查删禁止；内置Bailian私有会话强制禁用，独立公网搜索仅当前经隐私门禁公开query，不带私有历史；全量断网回归 |
| 入库重试/删除 | 人为设置一个合成文档FAILED，所有者实际retry转COMPLETED，DB块数与FAISS向量数不增加；删除后该文档和块不存在，另一个账户保留 |
| 持久化 | 实际重启隔离Python，重新加载B私库、企业演示库58向量、已删私库无命中；原旧index.faiss仍在原位置 |
| 企业演示语料 | 冻结合成23/23文件成功实际HTTP上传解析、58块、23唯一文档；不改变原库/现存资料，只用4维模拟向量，非质量提升或真实API账单 |

隔离语料源 `docs/rag-eval-v2/manifest.json` SHA256 `cd36b9d0c6d01c1cdbf36c57399db4a4444f3a852e685affd4866f45708660d6`，23份（TXT/MD/PDF/DOCX/PNG/JPG），58个文本块总12,125 UTF-8字节，最大块923字节，单文档最多12块。当前SDK text-embedding-v1 batch=25，正式导入预计一文档一批共23次请求（不含失败重试），不会调用生成LLM或Search。按此前核实的0.7元/百万输入token、保守以UTF8字节+320/请求折算估约0.01364元，非真实账单。建议单独审批最多0.10元、实际HTTP尝试≤50、总门禁预留≤0.08元，超过即停止；不得自动扩大预算。

## 正式部署实际结果与实时网络限制

- 短停三应用，通过ACL受限本机完整备份（21张应用表、原FAISS、上传资料和原源/JAR），独立MySQL以官方 `--binary-mode=1 --default-character-set=utf8mb4` 恢复成功并确认21张表逐行指纹和对象清单完全一致；临时恢复实例与数据目录已清理。两份DDL重复执行2遍；历史21张表原列/行计数/SHA指纹全保留、旧FAISS文件两个SHA不变、所有已有文档默认库ID1、历史私有标记false。保持原MySQL/Redis/JWT，无旧资料重嵌入。
- 正式默认相对 `./uploads` 在 Servlet multipart transferTo 时暴露路径错误：首次上传尚未入DB、未触发任何供应商请求。修复为先 canonical 化服务端配置根，再严格约束个人子目录和UUID文件目标为绝对路径，写入/DB插入失败仅清理本次新文件；相对/绝对路径、格式/路径穿越、ACL、精确失败清理 **45/45** 专项通过。实际本地上传然后顺利进入向量化环节。此为独立环境使用绝对路径配置未覆盖的真实工程差异。
- 正式已创建独立 **企业演示共享库ID2**。用户批准上限0.10元，硬门禁预留0.08元、最多50实际尝试、精确23份SHA/58文本块、仅text-embedding-v1、无生成/Search/失败重试。按照实际SDK mock及断网测试，预期23批次保守计量0.011860元；正式首批保守计量443微元（0.000443元）后，官方主机DNS返回至少一个非全局可路由地址，网络门禁在 `getaddrinfo` 阶段拒绝，未建立供应商TCP/HTTP连接，status=0无供应商响应。实际账单未核验，不称实际消费0.000443元。无重试，账本封闭。精确清理仅该失败合成文档与文件，块0、无demo manifest、企业演示库保留空；原知识文档与块行指纹、旧索引SHA再核验完全一致。正常可公网解析后另行批准真实导入，不降低网络门禁。
- 正式已恢复正常Java/Python/Vite（不是旧无ACL版本）。HTTP `/login` 与 `/admin/login` 200、Python health200/private未授权401，Java→Python私有认证桥200。用短期两普通和一管理员合成账号实际验证13项非付费权限及生命周期：本人创建/改名个人空库、另一用户和管理员不可见/改名/上传、普通用户不能上传共享/非法ID、未认证及原始缓存禁止。精确清理合成账号/空私库/令牌，业务资料与原账号未修改。未向正式系统提交正向模型问答（隔离mock测试为RAG线路证据）。正式导入目标仍待完成，不将隔离Mock结果当生产效果。

## 正式迁移方案（已完成本机升级，以下为通用安全流程）

1. 暂停用户写入，核实所有服务及工作树当前状态、待部署补丁的 before/after SHA。保留/验证可恢复的完整应用数据库一致备份（至少涉及表和已有数据），现有FAISS `index.faiss/index.pkl` 及整个索引根目录、原源文件、已可运行的Java JAR和前端版本。配置/密钥留在原本地ACL/忽略文件，不复制进Git或报告。不得执行会强杀Redis的旧全启动脚本。
2. 正式 Java/Python/Vite 三者协调短停防HMR前后不一致；保持 MySQL/Redis 和签名密钥稳定。**迁移两个专用脚本，不得把历史带seed/drop的 `sql/init.sql` 当生产升级脚本运行。**
3. `sql/migration_knowledge_base.sql`：新增 `knowledge_base`（id/name/description/visibility/owner_id/status/create_time/update_time，visibility-owner-status索引和检查约束）；默认 ID1 SHARED ACTIVE/owner NULL；`knowledge_doc.kb_id BIGINT NOT NULL DEFAULT 1`，既有行默认回填1（不改doc/chunkID/原文），新增 `idx_knowledge_doc_kb_id` 与 `fk_knowledge_doc_kb`。`sql/migration_knowledge_base_privacy.sql`：`conversation.private_context`、`qa_log.private_context`、`agent_run.private_context` 均新增 BOOLEAN NOT NULL DEFAULT FALSE，旧行false。DDL增量幂等，存在短暂表锁；验证所有历史文档仍属于ID1，原行数与索引文件摘要不变（不读取真实正文）。
4. 同时加载 Java/Python/前端已验证版，真实健康与认证、权限负例、费用门禁启动验收。默认共享库保持原FAISS文件原位读兼容；新库物理目录位于同根 `_libraries/<id>`、manifest绑定模型/维度，写入为代际原子切换，原默认文件保留。正式不重建旧库、不迁移/导入其原文。旧 `rebuild_index.py` 和在服务内的全局索引删除/迁移在多库 schema 下拒绝；当前仅支持单Python工作进程与FAISS，不能声称分布式或Milvus多租户。未实现库删除/归档界面，避免误删非空资料。
5. 经费用审批后创建企业演示共享库再导入这23份已校验合成文件，原默认库独立保留；验证58块附近结果、manifest、失败状态（环境不同OCR可导致提取变化，不强行报相同结果）。不进行额外真实LLM测试；若需实际生成问答另需小额明确授权。
6. 回滚边界：未发生任何新模式/索引写入/私有资料之前，停服务后可恢复上线前源/JAR并保留兼容新增字段，核实原索引。**一旦产生新代际或个人库、私有会话，旧版本不理解新范围、会丢失新索引或泄漏隐私，不能直接回滚旧程序加载升级后的DB/FAISS。** 保留业务状态、先停止服务，优先向前修复；若用户明确接受新数据损失，恢复已经验证的完整上线前DB/FAISS/构建快照。不能擅自清空或混合库。

## 可复验入口

`python-service/tests/test_stage8_multikb.py`、`test_stage7_rag_policy.py`、原486项回归；Java `KnowledgeBaseAclTest`、`ChatKnowledgeScopeRegressionTest`、`CachePrivacyRegressionTest`、`SummaryTaskIntegrationTest`；前端 `frontend/tests/knowledgeLibraries.test.mjs`。实际隔离HTTP夹具的报告、迁移/持久化/导入聚合结果与测试用脚本保留在本机临时验收工作区，严禁把临时DB、模型缓存、日志、fixture签名等作为提交内容。

后续见 `docs/stage8-multi-knowledge-base-roadmap.md`：论文阅读/Markdown链接/原文定位，再GraphRAG混合检索。均未提前实现。
