# AgentCraft 合成知识库 v2（阶段7）

本目录是独立冻结版本：24道原第6阶段题（legacy，仅回归）、72道新增题（开发48、留出24），共96题；23份真实有效格式的全合成文档（原9份＋新14份），禁止导入正式共享知识库。按文档/事实相关组级切分，新开发与留出文档不重叠。原24题及第6阶段原文件/结果保持原样。

- manifest.json：真实字节哈希、来源集合、问题分组和各题文件哈希。
- benchmark_questions.json/.csv：完整96题；dev_questions.json、heldout_questions.json、legacy_questions.json 独立分割。
- canonical_sources.json：可验证合成源内容。每条新题带必要/禁止事实、证据原文与定位。
- upload/：实际文件；包含PDF、DOCX原生表格、MD、TXT、PNG/JPG OCR。
- generators/A、generators/B：新资料的生成源；原9份从 ../demo-knowledge-base/upload/ 按原始哈希复制。生成Office/PDF文件的字节时间戳可能变化；本发行版以冻结原件SHA为准，重新生成须另建版本并重新核验。
- evaluation-protocol.md：调参/留出协议、指标、成本边界和论文知识库路线。

实际评测仅用隔离服务和专用DB/FAISS。在留出候选冻结之前只使用开发问题文件。无实际用户、真实企业或真实论文数据。
