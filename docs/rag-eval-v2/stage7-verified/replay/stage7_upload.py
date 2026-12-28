"""Stage7 isolated uploader. No automatic provider retry; plan is credential-free."""
from pathlib import Path
import argparse, hashlib, json, csv, re, time, unicodedata, secrets, sys
ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument("--group",action="append",metavar="NAME=CORPUS_PATH",help="Separate group manifest.json corpus")
ap.add_argument("--corpus",type=Path,help="Combined rag-eval-v2 manifest; source_set selects group")
ap.add_argument("--plan",action="store_true")
ap.add_argument("--confirm-isolated",action="store_true")
ap.add_argument("--max-docs",type=int,default=0,help="Explicit upper limit of new POSTs")
ap.add_argument("--resume",action="store_true")
args=ap.parse_args()
work=Path(__file__).resolve().parent
allowed={".csv":"text/csv",".txt":"text/plain",".md":"text/markdown",".pdf":"application/pdf",".docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document",".png":"image/png",".jpg":"image/jpeg",".jpeg":"image/jpeg"}
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def norm(v):return re.sub(r"\s+","",unicodedata.normalize("NFKC",str(v))).lower()
def find_file(root,rel):
    rel=Path(rel)
    if rel.is_absolute() or ".." in rel.parts:raise ValueError("Unsafe manifest path")
    for p in (root/"upload"/rel,root/rel):
        if p.is_file() and p.resolve().is_relative_to(root) and not p.is_symlink():return p.resolve()
    raise FileNotFoundError(str(rel))
def entries(root):
    data=json.loads((root/"manifest.json").read_text(encoding="utf-8-sig"))
    files=data.get("files") if isinstance(data,dict) else data
    if isinstance(files,dict):return [(k,v) for k,v in files.items()]
    if isinstance(files,list):return [(v.get("path") or v.get("relative_path") or v.get("filename") or v.get("file"),v) for v in files]
    raise ValueError("Manifest files dictionary/list required")
plan=[]; groups=set()
if bool(args.group)==bool(args.corpus):raise SystemExit("Use exactly one of --corpus or --group")
inputs=[(None,args.corpus.resolve())] if args.corpus else []
for item in args.group or []:
    g,sep,r=item.partition("=")
    if not sep or not re.fullmatch(r"[A-Za-z0-9_-]{1,24}",g) or any(a==g for a,_ in inputs):raise ValueError("Invalid/duplicate group")
    inputs.append((g,Path(r).resolve()))
for fixed_group,root in inputs:
    for rel,m in entries(root):
        group=fixed_group or str(m.get("source_set") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}",group):raise ValueError("Invalid source_set")
        groups.add(group)
        if not rel or not isinstance(m,dict):raise ValueError("Invalid manifest row")
        p=find_file(root,rel);h=digest(p)
        expected=m.get("sha256") or m.get("checksum")
        if not expected or h.lower()!=str(expected).lower():raise ValueError("Manifest checksum mismatch: "+p.name)
        sid=str(m.get("source_id") or m.get("id") or Path(rel).as_posix())
        # Stable ID independent of server-assigned did. Group names prevent collisions.
        stable=group+"/"+sid
        supported=p.suffix.lower() in allowed and m.get("ingestion_expectation")!="unsupported_negative"
        upload=p.name if args.corpus or group=="original" else f"{group}__{p.name}"
        if "/" in upload or "\\" in upload or len(upload)>180:raise ValueError("Unsafe upload name")
        facts=m.get("unique_facts") or m.get("expected_facts") or []
        if isinstance(facts,str):facts=[facts]
        plan.append({"group":group,"stable_source_id":stable,"manifest_path":str(rel),"file":p.name,"upload_name":upload,"source_path":str(p),"sha256":h,"bytes":p.stat().st_size,"format":p.suffix.lower(),"supported":supported,"unique_facts":facts})
if len({a["stable_source_id"] for a in plan})!=len(plan) or len({a["upload_name"].lower() for a in plan if a["supported"]})!=sum(a["supported"] for a in plan):raise ValueError("Duplicate stable ID or upload filename")
if args.plan:
    print(json.dumps({"groups":sorted(groups),"supported":sum(a["supported"] for a in plan),"skipped_unsupported":sum(not a["supported"] for a in plan),"files":[{k:v for k,v in a.items() if k not in ("source_path","unique_facts")} for a in plan]},ensure_ascii=False))
    raise SystemExit(0)
if not args.confirm_isolated or args.max_docs<1:raise SystemExit("Explicit --confirm-isolated and --max-docs required; use --plan first")
marker=json.loads((work/"demo-workspace.json").read_text(encoding="utf-8-sig"))
assert marker["kind"]=="agentcraft-isolated-demo-v1" and Path(marker["work"]).resolve()==work
root=Path(marker["project"]).resolve()
assert not work.is_relative_to(root) and not root.is_relative_to(work)
assert not (work/"python-service/.env").exists()
for p in (work/"mysql-data",work/"faiss",work/"java-uploads"):
    assert p.resolve().is_relative_to(work) and not p.is_symlink()
import mysql.connector, requests, faiss, pickle
c=mysql.connector.connect(host="127.0.0.1",port=33319,database="agentcraft_demo",user="demo_test",password="demo-isolated-db-fixture",autocommit=True,connection_timeout=5)
q=c.cursor()
q.execute("SELECT @@port,@@datadir,DATABASE()");port,datadir,schema=q.fetchone()
assert port==33319 and Path(datadir).resolve()==work/"mysql-data" and schema=="agentcraft_demo"
s=requests.Session();s.trust_env=False
base="http://127.0.0.1:13000"
out=work/"stage7-upload-results.json"; index_path=work/"faiss/index.faiss"; pickle_path=work/"faiss/index.pkl"
def idxdocs():
    if not index_path.exists() and not pickle_path.exists():return 0,[]
    assert index_path.is_file() and pickle_path.is_file() and index_path.resolve().is_relative_to(work/"faiss") and pickle_path.resolve().is_relative_to(work/"faiss")
    # Local pickle written by verified synthetic isolated FAISS only.
    ix=faiss.read_index(str(index_path))
    with pickle_path.open("rb") as f:store,ids=pickle.load(f)
    docs=[store.search(v) for _,v in sorted(ids.items())]
    assert len(docs)==ix.ntotal
    return ix.ntotal,docs
if out.exists() and not args.resume:raise SystemExit("Existing Stage7 results; explicit --resume required")
results=json.loads(out.read_text(encoding="utf8")) if out.exists() else []
done={r["stable_source_id"]:r for r in results}
def count(table):
    assert table in ("knowledge_doc","knowledge_chunk")
    q.execute(f"SELECT COUNT(*) FROM {table}");return q.fetchone()[0]
def save():
    tmp=out.with_suffix(".tmp");tmp.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf8");tmp.replace(out)
    cols=["group","stable_source_id","file","upload_name","sha256","doc_id","http","terminal_status","sql_chunks","vector_chunks","vector_total","elapsed_ms","matched_fact_count","expected_fact_count","outcome","error_class"]
    with (work/"stage7-upload-results.csv").open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=cols,extrasaction="ignore");writer.writeheader();writer.writerows(results)
def req(method,path,token=None,**kw):
    headers={"Origin":"http://127.0.0.1:3000","Referer":"http://127.0.0.1:3000/admin/knowledge"}
    if token:headers["Authorization"]="Bearer "+token
    return s.request(method,base+path,headers=headers,timeout=40,allow_redirects=False,**kw)
def body(r):
    assert r.status_code==200
    d=r.json();assert d["code"]==200
    return d["data"]
def listing(token):return body(req("GET","/api/admin/knowledge/list",token))
def get_doc(token,did):
    found=[d for d in listing(token) if int(d["id"])==did];assert len(found)==1
    return found[0]
def metadata(doc):
    return {k:doc.metadata.get(k) for k in ("doc_id","source","page","page_label","chunk_index")}
def error_class(error):
    x=str(error or "").lower()
    for match,name in (("unsupported","unsupported"),("不支持","unsupported"),("quota","provider_quota"),("timeout","timeout"),("超时","timeout"),("ocr","ocr"),("401","auth"),("403","auth")):
        if match in x:return name
    return "parse_or_provider_error" if x else ""
def base_row(p):return {k:v for k,v in p.items() if k not in ("source_path","unique_facts","supported")}
try:
    new=[p for p in plan if p["supported"] and p["stable_source_id"] not in done]
    if len(new)>args.max_docs:raise RuntimeError("Planned new uploads exceed explicit --max-docs")
    if not results:
        assert count("knowledge_doc")==0 and count("knowledge_chunk")==0 and idxdocs()[0]==0
    for p in plan:
        prior=done.get(p["stable_source_id"])
        if prior:
            assert prior["sha256"]==p["sha256"] and prior["upload_name"]==p["upload_name"]
            if prior["outcome"] not in ("parsed_indexed","skipped_unsupported"):raise RuntimeError("Prior unverified record; no automatic retries")
            if prior.get("doc_id") is not None:
                q.execute("SELECT doc_name,status FROM knowledge_doc WHERE id=%s",(prior["doc_id"],))
                assert q.fetchone()==(p["upload_name"],"COMPLETED")
    # Ensure no unknown active parse or unknown docs exist; resume only from a complete recorded mapping.
    q.execute("SELECT id,status FROM knowledge_doc")
    observed={int(i):status for i,status in q.fetchall()}
    known={int(r["doc_id"]):"COMPLETED" for r in results if r.get("doc_id") is not None}
    assert observed==known
    assert idxdocs()[0]==sum(r.get("vector_chunks",0) for r in results)
    admin="stage7-ingest-"+secrets.token_hex(6);pw=secrets.token_urlsafe(24)
    q.execute("INSERT INTO admin(username,password,role) VALUES(%s,%s,'ADMIN')",(admin,pw));aid=q.lastrowid
    login=body(req("POST","/api/admin/login",data={"username":admin,"password":pw}))
    assert int(login["admin"]["id"])==aid
    token=login["accessToken"]
    assert {int(d["id"]) for d in listing(token)}==set(observed)
    for p in plan:
        if p["stable_source_id"] in done:continue
        row=base_row(p)
        if not p["supported"]:
            row.update(doc_id=None,http=None,terminal_status="SKIPPED_UNSUPPORTED",sql_chunks=0,vector_chunks=0,vector_total=idxdocs()[0],outcome="skipped_unsupported",error_class="unsupported_format")
            results.append(row);save();continue
        before_docs=count("knowledge_doc");before_chunks=count("knowledge_chunk");before_vector=idxdocs()[0]
        start=time.perf_counter();did=None
        try:
            path=Path(p["source_path"])
            assert digest(path)==p["sha256"]
            with path.open("rb") as f:r=req("POST","/api/admin/knowledge/upload",token,files={"file":(p["upload_name"],f,allowed[p["format"]])})
            row["http"]=r.status_code
            doc=body(r);did=int(doc["id"]);row["doc_id"]=did
            saved=Path(doc["filePath"]).resolve()
            assert saved.is_relative_to((work/"java-uploads").resolve()) and saved.is_file() and digest(saved)==p["sha256"]
            row["uploaded_path"]=str(saved.relative_to(work))
            sequence=[doc["status"]];deadline=time.monotonic()+115
            while doc["status"] not in ("COMPLETED","FAILED") and time.monotonic()<deadline:
                time.sleep(.5);doc=get_doc(token,did)
                if doc["status"]!=sequence[-1]:sequence.append(doc["status"])
            terminal=doc["status"];row.update(terminal_status=terminal,status_sequence=sequence)
            q.execute("SELECT doc_name,status FROM knowledge_doc WHERE id=%s",(did,));assert q.fetchone()==(p["upload_name"],terminal)
            q.execute("SELECT id,chunk_index,chunk_text FROM knowledge_chunk WHERE doc_id=%s ORDER BY chunk_index,id",(did,));chunks=q.fetchall()
            total,docs=idxdocs();vdocs=[d for d in docs if str(d.metadata.get("doc_id"))==str(did)]
            for d in vdocs:
                assert Path(d.metadata["source"]).resolve()==saved
            sqltexts=[x[2] for x in chunks];vtexts=[d.page_content for d in vdocs]
            matched=[f for f in p["unique_facts"] if norm(f) in norm("\n".join(sqltexts)) and norm(f) in norm("\n".join(vtexts))]
            row.update(sql_chunks=len(chunks),vector_chunks=len(vdocs),vector_total=total,matched_facts=matched,matched_fact_count=len(matched),expected_fact_count=len(p["unique_facts"]),error_class=error_class(doc.get("errorMessage")),parsed_chunks=[{"id":x[0],"chunk_index":x[1],"text":x[2],"text_sha256":hashlib.sha256(x[2].encode("utf8")).hexdigest()} for x in chunks],vector_metadata=[metadata(d) for d in vdocs])
            verified=(terminal=="COMPLETED" and len(chunks)>0 and len(chunks)==len(vdocs) and count("knowledge_doc")==before_docs+1 and count("knowledge_chunk")==before_chunks+len(chunks) and total==before_vector+len(vdocs) and sorted(sqltexts)==sorted(vtexts) and (not p["unique_facts"] or bool(matched)))
            # OCR's critical probe facts must be present, not merely error placeholder text.
            if p["file"] in ("11_ocr_notice.png","12_ocr_notice.jpg"):
                code,days=("cc-ocr-71","23days") if p["format"]==".png" else ("cc-ocr-72","31days")
                verified=verified and all(code in norm(t) and days in norm(t) for t in ("\n".join(sqltexts),"\n".join(vtexts)))
            row["outcome"]="parsed_indexed" if verified else "unverified_ingestion"
            row["elapsed_ms"]=int((time.perf_counter()-start)*1000)
            results.append(row);save()
            print(json.dumps({k:row.get(k) for k in ("stable_source_id","upload_name","doc_id","terminal_status","sql_chunks","vector_chunks","matched_fact_count","outcome")},ensure_ascii=False),flush=True)
            if not verified:raise RuntimeError("Unverified document; stop before further provider calls")
        except Exception as e:
            if not any(z["stable_source_id"]==p["stable_source_id"] for z in results):
                row.update(doc_id=did,outcome="unverified_ingestion",terminal_status=row.get("terminal_status","UNKNOWN"),error_class=type(e).__name__,elapsed_ms=int((time.perf_counter()-start)*1000))
                results.append(row);save()
            raise
    print(json.dumps({"complete":True,"groups":sorted(groups),"verified_docs":sum(r["outcome"]=="parsed_indexed" for r in results),"vectors":idxdocs()[0]},ensure_ascii=False),flush=True)
except Exception as e:
    print("STAGE7_UPLOAD_BLOCKED",type(e).__name__,__import__("traceback").extract_tb(e.__traceback__)[-1].lineno,flush=True)
    sys.exit(1)
finally:
    save();q.close();c.close();s.close()
