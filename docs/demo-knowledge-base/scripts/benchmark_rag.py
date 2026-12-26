from pathlib import Path
import sys,json,csv,time,re,unicodedata,secrets,statistics,mysql.connector,requests
work=Path(__file__).resolve().parent
corpus=Path(sys.argv[1])
questions={x["id"]:x for x in json.loads((corpus/"benchmark_questions.json").read_text(encoding="utf8"))}
uploads=json.loads((work/"upload-results.json").read_text(encoding="utf8"))
assert not any(Path(x["file"]).suffix.lower() in (".jpg",".jpeg") and x.get("vector_chunks",0)>0 for x in uploads), "Run original benchmark before optional JPEG ingestion"
id_to_name={str(x["doc_id"]):x["file"] for x in uploads if x.get("doc_id") is not None}
c=mysql.connector.connect(host="127.0.0.1",port=33319,database="agentcraft_demo",user="demo_test",password="demo-isolated-db-fixture",autocommit=True)
q=c.cursor();q.execute("SELECT @@port,@@datadir,DATABASE()");port,path,name=q.fetchone()
assert port==33319 and Path(path).resolve()==work/"mysql-data" and name=="agentcraft_demo"
s=requests.Session();s.trust_env=False;base="http://127.0.0.1:13000"
# Actual route choices are measured. Explicitly adapted prompts preserve the same ground truth.
adapted={
"Q15":"那上面的P1事故还没恢复，进度要隔多久更新？",
"Q17":"请分析CC-GW240最大节点数以及它所属支持等级的P1响应、恢复目标分别是多少？",
"Q20":"分析Gold客户P1全站不可用的处置要求：响应恢复目标、公告频率、恢复验收要求分别是什么？",
"Q21":"请分析2026年9月普通住宿两晚、完整差旅两天，同时领取餐补和交通补贴，按标准最多合计多少？采用哪个版本？"
}
selected=["Q01","Q03","Q04","Q05","Q07","Q11","Q13","Q14","Q15","Q17","Q20","Q21","Q22","Q24"]
def req(method,path,token=None,**kw):
    h={"Origin":"http://127.0.0.1:3000","Referer":"http://127.0.0.1:3000/chat","Sec-Fetch-Site":"same-origin"}
    if token:h["Authorization"]="Bearer "+token
    return s.request(method,base+path,headers=h,timeout=30,**kw)
def body(r):
    assert r.status_code==200;d=r.json();assert d["code"]==200;return d["data"]
def norm(v):return re.sub(r"\s+","",unicodedata.normalize("NFKC",str(v))).lower()
def maybe_json(v):
    if v is None:return None
    if isinstance(v,(dict,list)):return v
    try:return json.loads(v)
    except Exception:return v
def trace(uid,cid):
    q.execute("SELECT run_id,status FROM agent_run WHERE user_id=%s AND conversation_id=%s ORDER BY created_at DESC LIMIT 1",(str(uid),str(cid)))
    run=q.fetchone()
    if not run:return {"run_id":None,"status":None,"steps":[]}
    q.execute("SELECT step_type,status,duration_ms,input,output FROM agent_step WHERE run_id=%s ORDER BY created_at,id",(run[0],))
    steps=[{"step_type":a,"status":b,"duration_ms":d,"input":i,"output":maybe_json(o)} for a,b,d,i,o in q.fetchall()]
    return {"run_id":str(run[0]),"status":run[1],"steps":steps}
def names(sources):
    out=[]
    if not isinstance(sources,list):return out
    for src in sources:
        if not isinstance(src,dict):continue
        n=id_to_name.get(str(src.get("doc_id")))
        if not n:
            # Source can be a full isolated file path containing a UUID prefix.
            value=str(src.get("source",src.get("doc_name",src.get("docName",""))))
            n=next((nm for nm in id_to_name.values() if nm in value),None)
        if n and n not in out:out.append(n)
    return out
def do_stream(uid,token,cid,text):
    start=time.perf_counter();first=None;events=[];chunks=[];end_time=None
    try:
        with s.post(base+"/api/chat/stream",headers={"Authorization":"Bearer "+token,"Origin":"http://127.0.0.1:3000","Referer":"http://127.0.0.1:3000/chat","Sec-Fetch-Site":"same-origin"},json={"conversationId":cid,"content":text},stream=True,timeout=(6,100)) as res:
            status=res.status_code
            if status!=200:return {"http":status,"success":False,"error_class":"http_error"}
            for line in res.iter_lines(chunk_size=16):
                if not line.startswith(b"data:"):continue
                e=json.loads(line[5:].strip());events.append(e)
                if e.get("type")=="token" and e.get("content"):
                    if first is None:first=round((time.perf_counter()-start)*1000,1)
                    chunks.append(str(e["content"]))
                if e.get("type")=="end":end_time=round((time.perf_counter()-start)*1000,1)
    except requests.RequestException as e:
        return {"http":None,"success":False,"error_class":type(e).__name__,"first_token_ms":first,"elapsed_ms":round((time.perf_counter()-start)*1000,1)}
    elapsed=round((time.perf_counter()-start)*1000,1)
    ends=[e for e in events if e.get("type")=="end"];saves=[e for e in events if e.get("type")=="saved"]
    errors=[e for e in events if e.get("type")=="error"]
    routes=[e.get("task_type") for e in events if e.get("type")=="routed"]
    answer=ends[0].get("content","") if len(ends)==1 else "".join(chunks)
    if isinstance(answer,dict):answer=answer.get("answer","")
    srcs=[]
    for e in events:
        if e.get("type")=="sources":
            srcs=e.get("sources",e.get("content",[]))
    if not srcs and ends and isinstance(ends[0].get("content"),dict):srcs=ends[0]["content"].get("sources",[])
    mid=None
    if len(saves)==1:
        try:mid=int(saves[0].get("persistedMessageId",saves[0].get("messageId")))
        except (TypeError,ValueError):pass
    persisted=False;link=None
    if mid:
        q.execute("SELECT q.id,q.message_id,q.user_id,m.content,q.answer,m.sources FROM qa_log q JOIN message m ON m.id=q.message_id JOIN conversation c ON c.id=m.conversation_id WHERE c.user_id=%s AND c.id=%s AND q.user_id=%s AND m.id=%s",(uid,cid,uid,mid))
        found=q.fetchall()
        if len(found)==1:
            row=found[0];persisted=(row[3]==row[4] and row[3]==answer);link=row[0]
            if not srcs and row[5]:srcs=maybe_json(row[5])
    t=trace(uid,cid)
    chains=[x["output"].get("chain") for x in t["steps"] if x["step_type"]=="answer_generated" and isinstance(x["output"],dict) and x["output"].get("chain")]
    actual="L3" if "reasoning" in routes else (chains[-1] if chains else ("non-RAG:"+str(routes[-1]) if routes else "unknown"))
    return {"http":status,"success":len(ends)==1 and len(saves)==1 and not errors and persisted,
        "routed":routes,"actual_chain":actual,"first_token_ms":first,"end_ms":end_time,"elapsed_ms":elapsed,"delta_events":len(chunks),"answer":answer,
        "answer_chars":len(answer),"source_files":names(srcs),"source_doc_ids":[str(x.get("doc_id")) for x in srcs if isinstance(x,dict)] if isinstance(srcs,list) else [],
        "end_count":len(ends),"saved_count":len(saves),"error_count":len(errors),"persisted_id":mid,"qa_log_id":link,"persisted_matches_end":persisted,"trace":t}
result=[]
def write():
    (work/"rag-results.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding="utf8")
    keys=["id","category","question_original","question_actual","expected_answer","required_facts_hit","required_facts_total","fact_check","expected_sources","actual_chain","source_files","source_precision","source_recall","http","success","first_token_ms","end_ms","elapsed_ms","delta_events","answer_chars","end_count","saved_count","error_count","persisted_matches_end","answer"]
    with (work/"rag-results.csv").open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=keys,extrasaction="ignore");w.writeheader();w.writerows(result)
try:
    # Only a synthetic user in our independent DB; ordinary actual login migrates its test credential.
    phone="19900000221";pw=secrets.token_urlsafe(24);name="demo-rag-"+secrets.token_hex(4)
    q.execute("SELECT COUNT(*) FROM user WHERE phone=%s",(phone,));assert q.fetchone()[0]==0
    q.execute("INSERT INTO user(username,phone,password,status) VALUES(%s,%s,%s,1)",(name,phone,pw));uid=q.lastrowid
    u=body(req("POST","/api/auth/login",json={"phone":phone,"password":pw}));token=u["accessToken"];assert int(u["user"]["id"])==uid
    for k in selected:
        v=questions[k]
        title="RAG demo "+k
        conv=body(req("POST","/api/chat/conversations",token,params={"title":title}));cid=int(conv["id"])
        priming=[]
        if v.get("context"):
            pre=v["context"][0]["content"];pr=do_stream(uid,token,cid,pre)
            priming.append({"question":pre,"answer":pr.get("answer"),"success":pr.get("success"),"chain":pr.get("actual_chain"),"source_files":pr.get("source_files"),"elapsed_ms":pr.get("elapsed_ms")})
        actual=adapted.get(k,v["question"])
        r=do_stream(uid,token,cid,actual)
        expected=set(v["expected_sources"]);got=set(r.get("source_files") or [])
        facts=v["required_facts"];hit=sum(norm(x) in norm(r.get("answer","")) for x in facts)
        fact_check="manual_no_answer" if v["category"]=="unanswerable" else "all" if hit==len(facts) else "partial" if hit else "none"
        row={"id":k,"category":v["category"],"question_original":v["question"],"question_actual":actual,"expected_answer":v["expected_answer"],"expected_sources":list(v["expected_sources"]),"required_facts":facts,"required_facts_hit":hit,"required_facts_total":len(facts),"fact_check":fact_check,
            "source_precision":len(got&expected)/len(got) if got and expected else None,"source_recall":len(got&expected)/len(expected) if expected else None,
            "context_priming":priming,"conversation_id":cid,**r}
        result.append(row);write()
        print(json.dumps({a:row.get(a) for a in ("id","actual_chain","success","first_token_ms","elapsed_ms","fact_check","source_files","source_precision","source_recall")},ensure_ascii=False),flush=True)
        # Abort if more than one provider/transport failure; do not bulk retry paid calls.
        if sum(not x.get("success") for x in result)>=2:
            print("BENCHMARK_STOPPED_AFTER_TWO_FAILURES",flush=True);break
    print("RAG_SAMPLE_DONE",len(result),flush=True)
except Exception as e:
    print("RAG_BENCH_BLOCKED",type(e).__name__,__import__("traceback").extract_tb(e.__traceback__)[-1].lineno,flush=True)
    raise SystemExit(1)
finally:write();q.close();c.close();s.close()
