"""Stage7 offline parser and lexical-only diagnostic. Network sockets disabled."""
from pathlib import Path
import os,sys,json,hashlib,time,socket,argparse
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--work",required=True)
    p.add_argument("--corpus",required=True)
    p.add_argument("--output",required=True)
    p.add_argument("--tesseract",default=None)
    a=p.parse_args()
    w=Path(a.work).resolve();c=Path(a.corpus).resolve();out=Path(a.output).resolve()
    if w.parent!=Path(os.environ["TEMP"]).resolve() or not w.name.startswith("AgentCraft-stage7-") or not (w/"demo-workspace.json").is_file():
        raise ValueError("exact isolated Temp workspace required")
    marker=json.loads((w/"demo-workspace.json").read_text(encoding="utf-8-sig"))
    assert Path(marker["work"]).resolve()==w and marker["kind"]=="agentcraft-isolated-demo-v1"
    assert not (w/"python-service/.env").exists()
    if not out.is_relative_to(w):raise ValueError("output within isolated workspace")
    def deny(*a,**k):raise RuntimeError("offline preflight: sockets disabled")
    socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
    # Exact stage6 semantic rule config, no production .env needed.
    os.environ.update({"TEMP_DIR":str(w/"py-temp"),"VECTOR_STORE_PERSIST_DIR":str(w/"faiss"),"USE_MILVUS":"false",
       "CHUNK_STRATEGY":"semantic","CHUNK_SIZE":"500","CHUNK_OVERLAP":"50","MIN_CHUNK_SIZE":"100",
       "HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1","PYTHONUTF8":"1"})
    if a.tesseract:
        ex=Path(a.tesseract).resolve();assert ex.is_file() and ex.name.lower()=="tesseract.exe"
        os.environ["TESSERACT_PATH"]=str(ex)
    os.chdir(w/"python-service");sys.path.insert(0,str(w/"python-service"))
    from core.parser import DocumentParser
    from retrieval_ablation import bm25,metrics,ev_hits
    parser=DocumentParser()
    m=json.loads((c/"manifest.json").read_text(encoding="utf8"))
    data=[];chunks=[]
    for x in m["files"]:
        path=c/"upload"/x["file"]
        assert path.resolve().is_relative_to(c/"upload") and hashlib.sha256(path.read_bytes()).hexdigest()==x["sha256"]
        st=time.perf_counter();docs=parser.parse(str(path))
        assert docs and all(d.page_content.strip() for d in docs)
        sizes=[len(d.page_content.encode("utf8")) for d in docs]
        chunks.extend({"file":x["file"],"text":d.page_content,"chunk":i,"page":d.metadata.get("page")} for i,d in enumerate(docs))
        data.append({"file":x["file"],"chunks":len(docs),"utf8_bytes_per_chunk":sizes,"total_text_bytes":sum(sizes),"elapsed_ms":round((time.perf_counter()-st)*1000,1),"pages":sorted({str(d.metadata.get("page")) for d in docs})})
    # Heldout isn't parsed/evaluated here.
    dev=json.loads((c/"dev_questions.json").read_text(encoding="utf8"))
    assert len(dev)==m["split_counts"]["dev"] and {x["split"] for x in dev}=={"dev"}
    rows=[]
    for q in dev:
        for mode in ("direct","oracle"):
            query=q["question"] if mode=="direct" else q["standalone_query"]
            st=time.perf_counter();scores=bm25(chunks,query);elapsed=(time.perf_counter()-st)*1000
            for k in (3,5,10):
                top=[chunks[i] for i,v in scores[:k]]
                rows.append({"id":q["id"],"answerable":q["answerable"],"query_mode":mode,"top_k":k,
                  "ranked_files":[x["file"] for x in top],"literal_evidence_coverage":ev_hits(top,q["evidence"]),
                  **metrics(top,q["expected_sources"],q["answerable"]),"bm25_ms":elapsed})
    summary=[]
    for mode in ("direct","oracle"):
        for k in (3,5,10):
            s=[x for x in rows if x["query_mode"]==mode and x["top_k"]==k]
            ans=[x for x in s if x["answerable"]];neg=[x for x in s if not x["answerable"]]
            summary.append({"mode":mode,"k":k,"answerable_count":len(ans),"hit":sum(x["hit"] for x in ans)/len(ans),"recall":sum(x["recall"] for x in ans)/len(ans),"mrr":sum(x["mrr"] for x in ans)/len(ans),"unanswerable_nonempty":sum(x["negative_evidence_fp"] for x in neg),"unanswerable_count":len(neg)})
    result={"method":"local parser + lexical BM25 diagnostic; NO embedded vectors, NO models, not production","split":"dev_only","parser":data,"summary":summary,"rows":rows}
    with out.open("x",encoding="utf8") as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print("OFFLINE_PARSER",len(data),"CHUNKS",len(chunks),"UTF8",sum(x["total_text_bytes"] for x in data),"MAX_CHUNK_UTF8",max(max(x["utf8_bytes_per_chunk"]) for x in data))
    print(json.dumps(summary,ensure_ascii=False))
if __name__=="__main__":main()
