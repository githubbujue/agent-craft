from pathlib import Path
import hashlib,json,shutil,os
w=Path(__file__).resolve().parent
p=Path(os.environ["AGENTCRAFT_P3_FIXTURE_DIR"]).resolve()
out=w/"p3-corpus";assert not out.exists();out.mkdir()
(out/"upload").mkdir()
m=json.loads((w/"stage7-corpus/manifest.json").read_text(encoding="utf8"))
g=json.loads((p/"manifest.json").read_text(encoding="utf8"))
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
assert len(m["files"])==23
for row in m["files"]:
    src=w/"stage7-corpus/upload"/row["file"];assert sha(src)==row["sha256"]
    shutil.copy2(src,out/"upload"/row["file"])
for name,facts in [
    ("p3_inventory.csv",["East, wing","17","West","29"]),
    ("p3_quality.docx",["12 min","35 min","North","South"]),
    ("p3_mixed.pdf",["CC-P3-PDF-41","18 days","CC-P3-PDF-42","37 days"])]:
    assert sha(p/name)==g[name]["sha256"]
    shutil.copy2(p/name,out/"upload"/name)
    m["files"].append({"file":name,"source_set":"P3","format":Path(name).suffix,"sha256":g[name]["sha256"],"bytes":g[name]["bytes"],"unique_facts":facts,"ingestion_expectation":"supported"})
(out/"manifest.json").write_text(json.dumps(m,ensure_ascii=False,indent=2),encoding="utf8")
orig=w/"stage7-upload-results.json";bak=w/"stage7-upload-results-p0.json";assert not bak.exists();shutil.copyfile(orig,bak)
s=w/"stage7_upload.py";txt=s.read_text(encoding="utf8")
needle='allowed={'
assert txt.count(needle)==1 and '".csv":"text/csv"' not in txt
s.write_text(txt.replace(needle,'allowed={".csv":"text/csv",'),encoding="utf8")
for n in ("p3_inventory.csv","p3_quality.docx","p3_mixed.pdf"):assert sha(out/"upload"/n)==g[n]["sha256"]
print("P3_THREE_SYNTHETIC_FIXTURES_STAGED",len(m["files"]))
