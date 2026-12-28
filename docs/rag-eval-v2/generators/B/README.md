# 云岬智造 Stage7 B 合成知识库

独立虚构资料，非真实业务数据；7 个文件、36 个问题 R737–R772。B01–B08 dev；B09–B12 heldout，不用 heldout 调参。文件类型仅使用当前支持格式；DOCX 含两个原生表，PDF 有两页文本，PNG 高对比英文标签，已用 Tesseract OCR 实测。questions.json 为评测真值，各条证据均核对实际提取结果。空答案题不要求引用，不编造。不同 split 事实及文件完全分离；组内共享事实不拆分。generate.py 可重新生成并验证（DOCX ZIP 元数据导致哈希随生成时间变化；每次 manifest 重算）。