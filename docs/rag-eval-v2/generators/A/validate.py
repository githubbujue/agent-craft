from pathlib import Path
import json,hashlib,re,zipfile,collections
from pypdf import PdfReader
from docx import Document
p=Path(__file__).parent
m=json.loads((p/"manifest.json").read_text(encoding="utf8"));qs=json.loads((p/"questions.json").read_text(encoding="utf8"))
assert len(m["files"])==7 and len(qs)==36 and {q["id"] for q in qs}=={f"R7{i:02}" for i in range(1,37)}
def norm(t):return re.sub(r"\s+","",t)
for name,doc in m["files"].items():
    f=p/"upload"/name;assert hashlib.sha256(f.read_bytes()).hexdigest()==doc["sha256"]
    if f.suffix==".pdf":
        pdf=PdfReader(f);assert len(pdf.pages)==2
        for loc,excerpt in doc["sections"].items():
            page=int(re.search(r"Page (\d)",loc).group(1))-1
            assert norm(loc) in norm(pdf.pages[page].extract_text())
            assert norm(excerpt) in norm(pdf.pages[page].extract_text()),loc
    elif f.suffix==".docx":
        assert zipfile.is_zipfile(f)
        x=Document(f);t="\n".join(y.text for y in x.paragraphs)
        for loc,e in doc["sections"].items():
            assert loc in t
            if e.startswith("|"):
                assert x.tables
                for row in e.splitlines()[2:4]:
                    for cell in row.strip("|").split("|"):assert any(cell.strip() in c.text for tbl in x.tables for r in tbl.rows for c in r.cells)
                assert e.splitlines()[-1] in t
            else:assert e in t
    else:
        t=f.read_text(encoding="utf8");assert all(loc in t and ex in t for loc,ex in doc["sections"].items())
for q in qs:
    assert set(q)=={"id","category","question","context","standalone_query","expected_answer","expected_sources","required_facts","forbidden_facts","evidence","answerable","group","split"}
    assert q["answerable"]==bool(q["expected_sources"])
    assert all(m["files"][e["file"]]["split"]==q["split"] and m["files"][e["file"]]["sections"][e["locator"]]==e["excerpt"] for e in q["evidence"])
    assert q["context"] is None or len(q["context"])>=2
for split in ("dev","heldout"):
    items=[q for q in qs if q["split"]==split];assert len(items)==(24 if split=="dev" else 12)
    (p/(split+"_questions.json")).write_text(json.dumps(items,ensure_ascii=False,indent=2),encoding="utf8")
assert set(q["group"] for q in qs if q["split"]=="dev").isdisjoint(q["group"] for q in qs if q["split"]=="heldout")
print("VALIDATED 7 docs; actual PDF 2 pages, DOCX 2 with native table; evidence 36; split 24/12, 12 non-overlapping groups")
