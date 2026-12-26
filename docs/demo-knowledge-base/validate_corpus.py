from pathlib import Path
import json,csv,zipfile,hashlib
from pypdf import PdfReader
from docx import Document
p=Path(__file__).parent
m=json.loads((p/"canonical_sources.json").read_text(encoding="utf8"))
qs=json.loads((p/"benchmark_questions.json").read_text(encoding="utf8"))
assert len(m)==12 and len(qs)==24
for f,v in m.items():
    target=p/"upload"/f
    assert hashlib.sha256(target.read_bytes()).hexdigest()==v["sha256"]
    if target.suffix==".pdf":
        t=" ".join(x.extract_text() for x in PdfReader(target).pages)
        assert "Gold support: P1 initial response 15 minutes" in t and "Silver support" in t
    elif target.suffix==".docx":
        t=" ".join(x.text for x in Document(target).paragraphs)
        assert "420" in t and "560" in t
    elif target.suffix in (".md",".txt"):
        t=target.read_text(encoding="utf8"); assert v["title"] in t
    elif target.suffix==".csv":
        with target.open(encoding="utf-8-sig",newline="") as r:assert len(list(csv.reader(r)))==7
    elif target.suffix in (".xlsx",".pptx"):
        with zipfile.ZipFile(target) as z:assert z.testzip() is None
    elif target.suffix==".png":assert target.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    elif target.suffix==".jpg":assert target.read_bytes().startswith(b"\xff\xd8\xff")
    v["ingestion_expectation"]="unsupported_negative" if target.suffix in (".xlsx",".pptx",".csv") else "conditional_OCR" if target.suffix in (".png",".jpg") else "supported_positive"
    v["unique_facts"]=v["blocks"]+([v.get("headers",[])]+v["rows"] if "rows" in v else [])
    print(f, v["ingestion_expectation"], target.stat().st_size)
assert all(all(x in m and m[x]["ingestion_expectation"]=="supported_positive" for x in q["expected_sources"]) for q in qs)
out={"files":m,"ocr_probe":{"question":"CC-OCR-71 的检测间隔是几天？","expected_answer":"23 days","expected_source":"11_ocr_notice.png","conditional":True},"ocr_jpg_probe":{"question":"CC-OCR-72 的检测间隔是几天？","expected_answer":"31 days","expected_source":"12_ocr_notice.jpg","conditional":True},"questions_count":len(qs)}
(p/"manifest.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf8")
print("VALIDATED",len(m),"files",len(qs),"questions")
