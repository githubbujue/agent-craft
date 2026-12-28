from pathlib import Path
import json,hashlib,collections,re,zipfile,os
p=Path(os.environ.get("AGENTCRAFT_EVAL_ROOT",Path(__file__).resolve().parents[2])).resolve()
legacy=p.parent/"demo-knowledge-base"
load=lambda f:json.loads(f.read_text(encoding="utf-8-sig"))
sha=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
m=load(p/"manifest.json");files={x["file"]:x for x in m["files"]}
assert len(files)==23 and len(list((p/"upload").iterdir()))==23
assert {x.name for x in (p/"upload").iterdir()}==set(files)
for name,obj in files.items():
    f=p/"upload"/name
    assert sha(f)==obj["sha256"] and f.stat().st_size==obj["bytes"]
    assert f.suffix.lower() in [".md",".txt",".pdf",".docx",".png",".jpg",".jpeg"]
    if f.suffix==".docx":
        assert zipfile.is_zipfile(f)
        with zipfile.ZipFile(f) as z:assert z.testzip() is None
    elif f.suffix==".pdf":assert f.read_bytes().startswith(b"%PDF")
    elif f.suffix==".png":assert f.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    elif f.suffix in (".jpg",".jpeg"):assert f.read_bytes().startswith(b"\xff\xd8\xff")
    elif f.suffix in (".txt",".md"):assert f.read_text(encoding="utf8")
for n,h in m["question_files_sha256"].items():assert sha(p/n)==h,n
allq=load(p/"benchmark_questions.json");dev=load(p/"dev_questions.json");hold=load(p/"heldout_questions.json");old=load(p/"legacy_questions.json")
assert len(allq)==96 and len(dev)==48 and len(hold)==24 and len(old)==24
assert len({x["id"] for x in allq})==96
byid={x["id"]:x for x in allq}
assert all(byid[x["id"]]==x for x in dev+hold+old)
assert len({x["id"] for x in dev+hold+old})==96
grp=lambda q:{x["group"] for x in q}
src=lambda q:{f for x in q for f in x["expected_sources"]}|{e["file"] for x in q for e in x.get("evidence",[])}
assert not grp(dev)&grp(hold)
assert not src(dev)&src(hold)
assert src(dev)|src(hold)<=set(files)
required={"id","category","question","context","standalone_query","expected_answer","expected_sources","required_facts","forbidden_facts","evidence","answerable","group","split"}
# shape and counts only: do not print or semantically inspect heldout gold.
assert all(required<=set(x) and x["split"]=="heldout" and isinstance(x["answerable"],bool) and isinstance(x["evidence"],list) for x in hold)
original=load(legacy/"benchmark_questions.json")
assert len(original)==24
orig_by_id={x["id"]:x for x in original}
old_by_id={x["id"]:x for x in old}
assert set(orig_by_id)==set(old_by_id)
changed=[]
for k,a in orig_by_id.items():
    for field,value in a.items():
        if old_by_id[k].get(field)!=value:changed.append((k,field))
legacy_file_count=0
for name,x in files.items():
    f=legacy/"upload"/name
    if f.is_file():assert sha(f)==x["sha256"];legacy_file_count+=1
assert legacy_file_count==9
# Static metadata scan: no credentials or actual account records expected.
# Check only syntax signatures; does not prove authorship or comprehensive privacy.
allmeta=load(p/"canonical_sources.json")
assert len(allmeta)==23
pat=re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|(?i:sk-[a-z0-9]{25,})|(?i:Bearer\s+eyJ[A-Za-z0-9_.-]{30,})|\b1[3-9]\d{9}\b|[a-zA-Z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
suspects=0
for name,data in allmeta.items():
    suspects+=len(pat.findall(json.dumps(data,ensure_ascii=False)))
print(json.dumps({"manifest_sha256":sha(p/"manifest.json"),"files":len(files),"file_format_counts":dict(collections.Counter(Path(x).suffix.lower() for x in files)),"source_set_counts":dict(collections.Counter(x["source_set"] for x in files.values())),"question_counts":{"all":96,"dev":48,"heldout":24,"legacy":24},"group_counts":{"dev":len(grp(dev)),"heldout":len(grp(hold))},"group_overlap":0,"physical_source_overlap":0,"legacy_same_file_hashes":legacy_file_count,"legacy_question_original_field_change_count":len(changed),"legacy_changed_field_counts":dict(collections.Counter(k for _,k in changed)),"signature_scan_suspects":suspects,"all_manifest_hashes_match":True},ensure_ascii=False))
