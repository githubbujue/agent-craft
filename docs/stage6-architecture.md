# AgentCraft 系统架构与运行说明

## 架构

AgentCraft 是企业知识库 Agent 问答原型。React/Vite 负责管理端、问答和 SSE 展示；Java/Spring Boot 处理业务权限、生命周期、消息与反馈；Python/FastAPI 负责解析、检索、Agent 和模型。MySQL 保存权威业务数据、Redis 提供缓存和短期记忆、FAISS 存储向量。当前本地 DeepSeek 生成、百炼 Embedding/Rerank，具体以运行配置为准。

```mermaid
flowchart LR
  U["用户 / 管理员"] --> FE["React / Vite :3000"]
  FE -->|"JWT / 聊天 / SSE"| J["Spring Boot :8080"]
  FE -->|"JWT / 记忆"| P["FastAPI :8000"]
  J -->|"X-Internal-Token / 私有 HTTP、SSE"| P
  J --> M[("MySQL")]
  J --> R[("Redis")]
  P --> M
  P --> R
  P --> F[("FAISS 向量索引")]
  P --> L["DeepSeek 生成 / 独立联网工具"]
  P --> E["百炼 Embedding / Rerank"]
  J --> D["文档上传目录"]
  D -->|"文件路径"| P
  P -->|"agent_run / agent_step"| M
```

## 上传与 RAG 链路

```mermaid
flowchart TD
  A["管理员 multipart 上传"] --> B["KnowledgeServiceImpl.uploadDoc"]
  B --> C["保存文件 / KnowledgeDoc"]
  C --> D["Python /api/parse"]
  D --> E["DocumentParser.parse / 切片"]
  E --> V["Embedding / FAISS / 元数据"]
  Q["用户问答"] --> I["RouterAgent 意图分类"]
  I -->|"知识问答"| K{"复杂度"}
  I -->|"其它意图"| O["闲聊 / 管理 / 巡检 Agent"]
  K -->|"L1"| R1["原问句检索 Top5"]
  K -->|"L2"| R2["上下文改写 / Top15 召回 / Rerank Top5"]
  K -->|"L3"| S["子问题分解 / 各自检索 Top3 / 分步推理"]
  V --> R1
  V --> R2
  V --> S
  R1 --> EV["充分性评估"]
  R2 --> EV
  EV -->|"证据不足或明确请求，且联网开启"| W["搜索补充"]
  EV --> G["生成 / 引用"]
  W --> G
  S --> G
  G --> T["routed / token / sources / end"]
  T --> J["Java 持久化 / saved"]
  I -.-> LOG["EventBus / agent_run / agent_step"]
  EV -.-> LOG
  G -.-> LOG
```

- 上传：Java `AdminController.uploadDoc`（/api/admin/knowledge/upload）、`KnowledgeController.upload`、`KnowledgeServiceImpl.uploadDoc` 保存文件与元数据，`AiServiceImpl.parseDocument` 调用 Python；`python-service/api/routes.py` 的 /parse 写入 doc_id、source 等元数据，`core/parser.py:DocumentParser.parse` 选择解析器，`core/text_splitter.py`、`core/vector_store.py:VectorStoreManager.add_documents/search` 完成切片及索引。
- 实际解析分支：PDF（PyPDFLoader）、DOCX（Docx2txtLoader）、TXT/MD（UTF-8 TextLoader）、PNG/JPG/JPEG/GIF/BMP/TIFF/TIF 图片依赖 Tesseract OCR。第六阶段实测 TXT/MD/PDF/DOCX/PNG/JPG 上传解析；PPTX/XLSX/CSV 不支持（415，未创建记录），前端已移除 .doc；空白 OCR 不建索引。HTTP 上传成功不等于解析或向量写入成功。
- `workflows/router_agent.py:classify_task/classify_complexity` 先识别意图，再按关键词和长度作启发式复杂度分类：比较/分析等且长度>15 → L3；指代词或.strip()长度<10 → L2；否则 L1。不是训练后的通用复杂度分类器，实际路由需看 trace。
- `workflows/knowledge_qa_agent.py:_prepare_retrieval/ask_stream` 统一同步与 SSE 检索路径：L1 Top5 无重排；L2 `RetrievalAgent.retrieve` 改写、以3×top_k扩大召回、再重排；检索阈值默认0.45，改写或重排失败保留原查询或召回结果，分别记录降级。
- `workflows/reasoning_agent.py:reason` 分解后子问题检索 k=3、逐项充分性评价与推理、汇总；L3 在同步完成推理后才发整段 token/end，不能宣称逐 token 实时生成。
- `core/retrieval_evaluator.py` 发布各阶段事件，`core/run_recorder.py` 写入 agent_run、agent_step（step_type/status/duration_ms/input/output）。引用由 doc_id 去重，保留来源、页码/chunk_index/score；引用存在不代表事实必然正确。
- Java `ChatStreamServiceImpl.streamAnswer` 与 `AdminChatServiceImpl.doStream` 通过共享 `SseAnswerCompletion` 守卫，仅在唯一有效非空 end 与正常 EOF（含合法 end→sources）后保存；错误、缺结束、重复结束、传输异常不保存部分回答。客户端断开仍继续消费上游，完整成功后可以保存。Python 闲聊/L3 错误路径亦收紧；`ChatPersistenceServiceImpl.saveAssistantMessage` 同一事务关联实际 message_id 与 QA log，成功后追加 saved/persistedMessageId。
- FAISS 为进程共享单例，向量文件路径/可选 Milvus collection 是运行级配置。category_id 可分类展示，不是检索授权过滤。合成数据应在独立 MySQL、Redis、FAISS、上传与临时目录验收，不向正式全局索引写入。当前 Docker 配置经过静态检查，但 Windows 本机无 Docker CLI，未实际启动容器。

## 安全运行与重启

1. 用户 JWT 与 Java/Python 内网令牌分离；用户记忆接口仍使用 JWT 及当前账号校验。JWT 本地共享文件 .secrets/jwt-secret.local，禁止提交、打印或打包到镜像；显式外部环境覆盖须两端一致。缺失或不合规即拒绝启动，不回退到公开默认。
2. 已有数据的库不得重新导入 init.sql，迁移需独立验证和备份。保持 MySQL/Redis 运行。Java 从项目根或其子目录启动，Python 从 python-service 目录使用 uvicorn main:app --host 127.0.0.1 --port 8000；前端从 frontend 启动。统一优先使用项目根目录的 [start-native-safe.ps1](../start-native-safe.ps1)，详见 [安全原生启动](native-start-safe.md)，不要为普通升级执行会强制停止基础设施的旧一键脚本。
3. 更新前检查有无活跃请求，仅优雅重启必要服务；健康探测、Java→Python 桥接与前端登录验证通过才算完成。JWT 轮换要同步重启 Java/Python，旧 access/refresh 令牌失效，原账号密码与数据库数据不变。
4. 正式本地端口为前端3000、Java8080、Python8000（回环地址），MySQL3306、Redis6379。公网部署另需网络隔离、TLS、密钥权限、备份与监控。

## 验证边界

第六阶段最终回归通过 Java 138/138、Python 289/289、前端 Node 9/9，Vite 构建成功。此前 JWT 阶段的 82/251/7 是历史回归，不是当前总数。此前真实验证 L1/L2/联网、会话删除及迟到写入、相同答案反馈和账号改密，不能据此声称生产吞吐、普遍检索增益或多租户隔离。

第六阶段以 [合成知识库与实验目录](demo-knowledge-base/) 的实际报告为准；基线和增强需同语料、同查询、同阈值/k 配对。区分候选召回扩展、改写与重排，报告 Hit@k、Recall@k、MRR、引用/事实正确率及实测延迟。小样本结果不能泛化，SSE delta 数不代表模型 token 数。

## 第六阶段实际验证证据（合成企业知识库）

|项目|实测结果与边界|
|---|---|
|格式|TXT、MD、PDF、DOCX、PNG、JPG 实际上传并验证；PPTX/XLSX/CSV 在创建记录前正确返回415，前端移除 .doc；空白 OCR 不写索引。另有超限请求观察到 HTTP 413 响应头，但响应体未完整读取，不能声称完整错误体验收。|
|端到端问答|14/14 流程结束；12道有标准答案问题中7道完全正确、3道部分正确、2道未获标准依据；2道无答案题均适当处理。完成事件不等于回答正确。|
|同题检索配对|同6题、阈值0.45、Top5：直接检索 Hit@5=1/6，改写+简单关键词重排为3/6。该重排为实际降级/简单实现，不是已验证的专用 cross-encoder 效果。|
|阈值诊断|0.45 过滤了金标准文件原本位于候选第1–3位的若干案例；独立0.35候选诊断在重排前命中6/6。这是同一小语料的候选分析，没有修改正式阈值，也不是对上线准确率提升的保证。|
|受控生成诊断|Q05、Q15 用正确证据后回答改善；Q22 没有该公司的已知事实，不能把模型的补充说法算作正确知识。|
|SSE异常恢复|Java 严格完成状态守卫（两个角色共用），Python 窄范围修复闲聊/L3 错误路径；8/8故障案例未写 assistant/QA log、2个正常恢复案例通过。合法 end→sources 仍支持，断开仅停止前端转发，若上游完整结束可以保存完整答案。|
|并发|4路并行问候输运测试通过，只说明 transport 路径在该场景正常，不是 LLM 吞吐压测。实际模型 token 用量不可可靠观测，未报告。|
|全量回归|Java 138项、Python 289项、Node 9项均通过，Vite build 成功。|

详见 [实验报告](demo-knowledge-base/benchmark-report.md)、[演示数据、标准答案、原始结果和复验脚本目录](demo-knowledge-base/)。本次只使用独立合成数据环境，不向正式共享 FAISS 写入任何文档。
