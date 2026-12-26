# AgentCraft 实习面试手册

## 60 秒介绍

我做的是企业知识库 Agent 问答原型。前端 React 负责管理、流式聊天和轨迹展示，Spring Boot 处理权限、会话、消息与反馈，Python/FastAPI 负责文档解析、FAISS 向量检索及 Agent 编排。简单问题直接检索，带指代问题改写并扩大召回重排，复杂问题分解后逐项检索推理和汇总。除了模型调用，我着重完善了 SSE 业务持久化、服务间鉴权、会话删除一致性、反馈精确关联和 JWT 改密失效，并用真实本地 API 与合成数据验收。当前不是已经部署的大规模多租户生产系统；演示使用独立合成数据环境。

## 简历表述（选择 2–4 条）

- 实现 Java/Python 分级 RAG，统一同步/SSE L1/L2 检索，实际验证 DeepSeek 生成及百炼 Embedding/Rerank；L2 改写并 Top15 召回后重排 Top5，支持独立降级。
- 为15个 Python 私有业务入口统一服务间鉴权，收紧 Docker 私有端口暴露，并建立 JWT 角色/凭据版本 HMAC 校验，实测改密旧凭证失效及跨角色刷新拒绝。
- 通过 MySQL 行锁、事务提交后缓存清理和迟到写入防护，解决会话删除与记忆生命周期问题；用真实 message_id 唯一关联 QA log，实测三条相同回答的反向反馈精准落库、跨账号隔离。
- 建立合成数据隔离与真实 API 回归流程，第六阶段 Java 138项、Python289项及前端9项测试全部通过，Vite 构建成功（这是测试数量，不是性能提升值）。

第六阶段已有小样本实测结果，严格按以下口径；不要把检索命中率等同于答案正确率，或写未经验证的线上提升。

## 高频面试问题

|问题|答案要点与源码|
|---|---|
|为什么分 Java/Python？|业务事务与权限、模型编排分开；AiServiceImpl 与 api/routes.py 用私有 HTTP/SSE 对接。不是为了微服务而微服务。|
|发送消息后发生什么？|frontend/src/pages/Chat.jsx → frontend/src/api/index.js → ChatController → ChatStreamServiceImpl.streamAnswer → /api/ask/stream → RouterAgent.route_stream → Java 持久化后发 saved。|
|为何 SSE？|主要服务端单向增量输出；POST fetch stream 支持认证和请求体，事件包括 token/sources/end/error/saved。L3 不是真正逐 token 输出。|
|L1/L2/L3 区别？|L1 原句检索 Top5；L2 改写、召回 Top15 再重排 Top5；L3 分解子问题分别检索推理并汇总。workflows/knowledge_qa_agent.py:_prepare_retrieval / retrieval_agent.py:retrieve / reasoning_agent.py:reason。|
|路由复杂度怎么判？|RouterAgent.classify_task/classify_complexity 先意图再启发式关键词、长度与指代判断，会误判，后续需标注集验证。|
|改写/重排失败如何降级？|RetrievalAgent.retrieve 分别处理异常并保留原问句或原结果，trace 记录 fallback；不能把降级视为成功。|
|向量与 rerank 分数有何区别？|Embedding 做召回，Rerank 精细排序；余弦与 rerank 分数不同。core/vector_store.py:_faiss_cosine_search/search、tools/rerank.py；0.45 不是普遍最优阈值。|
|如何评估检索改进？|同语料同查询/上下文 matched pair，按 doc_id 标签算 Hit@k、Recall@k、MRR；0.45阈值同6题直接Hit@5=1/6，改写+简单关键词重排=3/6（非cross-encoder），独立0.35候选重排前6/6；生产阈值未改，不能广泛泛化。|
|上传文档怎么处理？|KnowledgeServiceImpl.uploadDoc → AiServiceImpl.parseDocument → Python DocumentParser.parse → 切片 → Embedding → FAISS；上传HTTP成功不代表可检索。|
|支持什么格式？|TXT/MD/PDF/DOCX/PNG/JPG 实测成功；PPTX/XLSX/CSV 在建记录前返回415；.doc 已从前端移除、空白 OCR 不建索引。413 响应头已观察到但错误体不完整。|
|如何缓解幻觉？|充分性评估、引用、拒答提示及可选联网搜索；core/retrieval_evaluator.py、core/faithfulness_judge.py。工程约束不能保证无幻觉。|
|轨迹怎么记录？|core/run_recorder.py 订阅事件Bus并写入 agent_run/agent_step，可查看意图、改写、检索、重排、充分性、生成的状态和耗时；delta 数并非用量 token。|
|SSE 中断如何防脏数据？|ChatStreamServiceImpl 和 AdminChatServiceImpl 共用 SseAnswerCompletion，需要唯一非空 end 后正常 EOF（允许 end→sources）；错误、无 end、重复 end、传输异常均不写 assistant/QA log，完整成功才有 saved。客户端断开不截断上游读取；会话生命周期条件拒绝迟到写入。实际8/8故障、2个恢复通过。|
|为何删会话要清理其他数据？|消息、context、向量记忆和Redis可残留。MySQL 会话行锁、owner/version校验与提交后清理；docs/stage3-conversation-lifecycle.md。|
|Redis 清理失败怎么办？|MySQL 是权威，删会话已提交，读写必须检查存在；旧缓存TTL过期，不可重建会话。|
|反馈为何不能按答案文本？|相同答案可能是不同问题或用户，实际 message_id 唯一关联；ChatPersistenceServiceImpl、ChatServiceImpl，docs/stage4-qa-log-feedback.md。|
|服务间怎么鉴权？|用户 JWT 和内部令牌分离，Python 私有接口 X-Internal-Token；Java 统一 token source，Docker 不公开 Python 私有端口。|
|改密旧 JWT 如何失效？|JwtUtil 签发 role/tokenType/身份/credentialStamp，CredentialVerifier 与 core/auth.py 对当前账号验证 HMAC stamp；改密立即使旧 stamp 不匹配，不泄漏密码或 hash。|
|如何管理 JWT key？|JwtSecretSource/core/jwt_secret.py 读取同一受限 Git-ignored 文件，启动加载，轮换同步重启，缺失/短值 fail closed。|
|BCrypt 72 字节限制？|防止截断与编码歧义，PasswordPolicy 和前端统一验证；改密行锁下校验旧密码与凭据，历史明文仅成功登录时迁移。|
|跨账号改密如何阻止？|AuthController.updateUserInfo 取 JWT principal，校验角色和旧客户端 userId；管理员仅修改自身，不信任客户端提供的他人 ID。|
|真正多租户吗？|没有。业务会话有归属控制，但 FAISS singleton 的 category 不是检索授权边界。演示使用独立数据环境，未来强制 namespace/owner 贯穿写/搜/删，做越权测试。|
|下一步？|构建可重放 benchmark、混合检索、路由标注、明确 vector namespace、后台任务幂等与CI；Docker 当前仅静态核实，未实际容器运行；本地优先使用 start-native-safe.ps1，参考 docs/native-start-safe.md。|

## 5 分钟展示顺序

1. 架构与安全边界，不展示真实用户、密钥或 .env。
2. 专用合成知识库：文档上传状态、解析证据、索引与引用。
3. 简单事实、带上文指代、比较分析各一题，看实际 L1/L2/L3。
4. 轨迹看改写/检索/重排/充分性/生成耗时。若降级、格式不支持也直说。
5. 实验报告说明样本数、同条件配对、失败与不确定性。
6. 选择一项真实工程问题（精确反馈或改密旧令牌失效）展示测试结果。

## 第六阶段可核验的简历补充（替换上一条泛化测试描述即可）

- 编制合成企业知识库与标准问答集，真实验收 TXT/MD/PDF/DOCX/PNG/JPG 上传及检索链路；Unsupported PPTX/XLSX/CSV 在创建记录前拒绝、空白 OCR 不建索引。明确当前全局 FAISS 需独立演示环境，而非声称多租户。
- 在同6题、相同语料/阈值的配对检索中，Hit@5 从1/6到3/6（改写+简单关键词重排）；进一步诊断阈值0.45导入的漏召回，独立0.35候选检索重排前6/6命中。不得将该数字归功于 cross-encoder，正式阈值未变。
- 以共享完成状态守卫修复普通/管理员 SSE 异常落库，8/8故障验收无 assistant/QA log、2个恢复案例通过；最终138 Java、289 Python、9 Node测试通过并完成前端构建。

### 面试展示具体测量结果

14道端到端题均完成交互，但12道有标准答案题中7道完全正确、3道部分正确、2道没有获得金标准依据；另2道无答案题适当处理。Q05/Q15 的受控正确证据生成改善，Q22 不具备该公司事实。不能说“准确率100%”，也不能拿4路并行问候输运说成真实 LLM 吞吐。先展示 [benchmark-report.md](demo-knowledge-base/benchmark-report.md)，再对照同目录 raw results、ground truth 和复验脚本说明口径。