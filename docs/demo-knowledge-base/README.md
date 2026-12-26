# 云岬智造（完全虚构）演示知识库

仅上传 upload/ 内文件；canonical_sources.json、benchmark_questions.json/csv 不上传，以免答案泄漏。12 个真实结构文档，9 类扩展名。正样本 TXT/MD/PDF/DOCX，PNG/JPG 为条件 OCR 样本。PPTX/XLSX/CSV 属格式负例，不纳入已支持格式的问答检索指标；对应事实从 10_operations_reference.md 检索。生成：python generate_corpus.py [输出目录]（需要 python-docx、python-pptx、XlsxWriter、Pillow）。测试题 24 条；路由分类仅为候选，实际 route 以系统 trace 为准。context 为历史上下文，standalone_query 为配对检索对照。无答案题需关闭联网或在报告中明示联网干扰。所有公司名、型号、制度和数值均为合成，不含真实人员或秘密。旧版仅用于版本冲突测试。
