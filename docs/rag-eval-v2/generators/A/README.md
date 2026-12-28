# 云岬智造第七阶段独立扩展集

独立合成数据，绝不覆盖原第六阶段24题或文档。upload/ 内7份真实格式文件，36条金标题 A01—A12，每组三题；A01—A08 为开发24题，A09—A12 为留出12题。开发与留出使用不同物理文档与事实领域。优先把 dev_questions.json 给调参流程，不读取、不比较、不调节 heldout_questions.json；最终仅在方案冻结后独立评估留出。questions.json 为完整归档，仅数据集所有者和最终评估者使用。

文件清单/哈希/事实文本见 manifest.json、canonical_sources.json。七份文档均为虚构，无真实资料。MD含真实Markdown表格，DOCX含原生表格，PDF两页带真实可提取文本层。生成：python generate.py [输出目录]（需要 python-docx）；验证：python validate.py（需 pypdf 和 python-docx，仅静态抽取）。不要上传题库或答案文件，仅上传 upload/。所有 evidence.locator 是精确段落标题或PDF页码，excerpt 对应原文；证据数组空表示无答案。事实及禁止事实是语义评分约束，不应用机械字符串判断。