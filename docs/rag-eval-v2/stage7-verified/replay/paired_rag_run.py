"""Authorized live replay only, with an already-running isolated demo workspace."""
from pathlib import Path
import argparse, os, sys, json, time, secrets, subprocess, re, statistics, unicodedata
import requests, mysql.connector, redis, sqlite3
from paired_rag_eval import (read,digest,hash_obj,canonical,verify_plan,require_arm,reserved,finish_reservation,result_file,new_json)

def identity(work,arm):
    config=read(work/"stage7-arm.json")
    if config["arm"]!=arm or config["web_search"]!="off" or config["faithfulness_judge"]!="off" or config["workspace"]!=str(work):
        raise ValueError("unsafe arm config")
    # Only nonsecret tuning/model identifiers; parent launch must substantiate effective settings.
    settings=config["effective_settings"]
    if any(re.search(r"secret|password|token|credential|api.?key",str(k),re.I) for k in settings):raise ValueError("secret-like identity field")
    if not all(type(v) in (str,int,float,bool) or v is None for v in settings.values()):raise ValueError("invalid settings")
    files={}
    for sub in ("core","api","tools","intent","workflows"):
        for f in sorted((work/"python-service"/sub).rglob("*.py")):files[str(f.relative_to(work/"python-service"))]=digest(f)
    indexes={str(f.relative_to(work/"faiss")):digest(f) for f in sorted((work/"faiss").rglob("*")) if f.is_file()}
    if not indexes or not any(x.endswith(".faiss") for x in indexes):raise ValueError("no isolated FAISS index")
    uploads=read(work/"stage7-upload-results.json")
    names={str(x["doc_id"]):x["file"] for x in uploads if x.get("doc_id") is not None and x.get("vector_chunks",0)>0}
    if not names:raise ValueError("missing indexed synthetic documents")
    return {"arm":arm,"settings":settings,"source_sha256":hash_obj(files),"faiss_sha256":hash_obj(indexes),
            "documents_sha256":hash_obj(names),"jar_sha256":digest(work/"agentcraft-demo.jar"),
            "metering":config.get("metering","unavailable")},names

def guard(work):
    marker=read(work/"demo-workspace.json")
    if marker["kind"]!="agentcraft-isolated-demo-v1" or Path(marker["work"]).resolve()!=work or Path(marker["project"]).resolve() in work.parents:
        raise ValueError("invalid isolated marker")
    if "temp" not in str(work).lower() or (work/"python-service/.env").exists():raise ValueError("unsafe workspace location")
    # Match exact loopback listener PIDs against launcher's manifest, never use production ports.
    records=read(work/"demo-processes.json")
    listing=subprocess.check_output(["netstat","-ano","-p","TCP"],text=True,encoding="utf8",errors="replace")
    for port in (33319,36380,18081,18001,13000):
        owners={int(m.group(1)) for m in re.finditer(r"(?m)^\s*TCP\s+127\.0\.0\.1:"+str(port)+r"\s+\S+\s+LISTENING\s+(\d+)\s*$",listing)}
        known={int(x["pid"]) for x in records if int(x["port"])==port}
        if len(owners)!=1 or not owners<=known:raise ValueError("unexpected isolated listener "+str(port))
    return marker

def seed_context(uid,cid,context):
    if not context:return
    if not isinstance(context,list) or len(context)>4:raise ValueError("context must contain at most 4 turns")
    key=f"conversation:{cid}:messages"
    q.execute("SELECT COUNT(*) FROM conversation WHERE id=%s AND user_id=%s",(cid,uid))
    if q.fetchone()[0]!=1 or rr.exists(key):raise ValueError("not a fresh isolated conversation")
    q.execute("SELECT COUNT(*) FROM message WHERE conversation_id=%s",(cid,))
    if q.fetchone()[0]:raise ValueError("conversation not empty")
    pipe=rr.pipeline(transaction=True)
    for i,item in enumerate(context):
        role,content=item["role"],item["content"]
        if role not in ("user","assistant") or not isinstance(content,str):raise ValueError("invalid synthetic context")
        q.execute("INSERT INTO message (conversation_id,role,content,create_time) VALUES (%s,%s,%s,NOW())",(cid,role,content))
        pipe.rpush(key,json.dumps({"role":role,"content":content,"timestamp":float(i)},ensure_ascii=False))
    pipe.expire(key,86400);pipe.execute()
    actual=[{"role":x["role"],"content":x["content"]} for x in map(json.loads,rr.lrange(key,0,-1))]
    expected=[{"role":x["role"],"content":x["content"]} for x in context]
    if actual!=expected:raise ValueError("context readback mismatch")

def run(dataset,experiment,work,arm,split):
    global c,q,rr,s,base,id_to_name
    work=work.resolve();guard(work);p=verify_plan(dataset,experiment)
    armid,id_to_name=identity(work,arm);require_arm(experiment,p,arm,split,armid)
    if arm=="optimized":
        baseline=read(experiment/"baseline-identity.json")
        for k in ("faiss_sha256","documents_sha256","jar_sha256"):
            if armid[k]!=baseline[k]:raise ValueError("unmatched corpus/build: "+k)
    base="http://127.0.0.1:13000";s=requests.Session();s.trust_env=False
    c=mysql.connector.connect(host="127.0.0.1",port=33319,database="agentcraft_demo",user="demo_test",password="demo-isolated-db-fixture",autocommit=True,connection_timeout=5)
    q=c.cursor();q.execute("SELECT @@port,@@datadir,DATABASE()");port,datadir,db=q.fetchone()
    if port!=33319 or Path(datadir).resolve()!=work/"mysql-data" or db!="agentcraft_demo":raise ValueError("not isolated DB")
    rr=redis.Redis(host="127.0.0.1",port=36380,db=0,socket_timeout=5,decode_responses=True)
    rd=rr.config_get("dir")["dir"]
    cm=re.fullmatch(r"/cygdrive/([A-Za-z])/(.*)",rd)
    if cm:rd=cm.group(1).upper()+":/"+cm.group(2)
    if rr.info("server")["tcp_port"]!=36380 or Path(rd).resolve()!=work:raise ValueError("not isolated Redis")
    split_file=work/"stage7-corpus"/(split+"_questions.json")
    rows={x["id"]:x for x in read(split_file) if x.get("split")==split}
    assert len(rows)==(48 if split=="dev" else 24)
    (experiment/"raw").mkdir(exist_ok=True)
    try:
        for item in p["samples"][split]:
            def attempts():
                with sqlite3.connect(work/"stage7-provider-attempts.sqlite3",timeout=5) as z:
                    return dict(z.execute("SELECT provider,COUNT(*) FROM attempt GROUP BY provider"))
            before_attempts=attempts()
            # P0 soft bound leaves at least 40 hard-cap requests for subsequent stages;
            # if a full worst-case answer would exceed it, stop explicitly without retry.
            if before_attempts.get("deepseek",0)>72 or before_attempts.get("dashscope",0)>300:
                raise RuntimeError("P0 soft budget reserve for later phases")
            qid=item["id"];row=rows[qid]
            path=reserved(experiment,p,arm,split,qid)
            uid=cid=token=None
            try:
                # One unique synthetic owner per question/arm. No profile/memory contamination.
                for _ in range(10):
                    phone="199"+str(secrets.randbelow(100000000)).zfill(8)
                    q.execute("SELECT COUNT(*) FROM user WHERE phone=%s",(phone,))
                    if not q.fetchone()[0]:break
                else:raise ValueError("synthetic phone unavailable")
                pw=secrets.token_urlsafe(24);owner="eval7-"+secrets.token_hex(8)
                q.execute("INSERT INTO user(username,phone,password,status) VALUES(%s,%s,%s,1)",(owner,phone,pw));uid=q.lastrowid
                login=body(req("POST","/api/auth/login",json={"phone":phone,"password":pw}));token=login["accessToken"]
                assert int(login["user"]["id"])==uid
                conv=body(req("POST","/api/chat/conversations",token,params={"title":"stage7:"+qid}));cid=int(conv["id"])
                seed_context(uid,cid,row.get("context"))
                raw=do_stream(uid,token,cid,row["question"])
                raw.update({"id":qid,"arm":arm,"split":split,"question":row["question"],"context_sha256":hash_obj(row.get("context")),"arm_identity_sha256":hash_obj(armid),
                            "provider_calls":{k:attempts().get(k,0)-before_attempts.get(k,0) for k in ("deepseek","dashscope")},"provider_usage":None,"provider_observation":"actual HTTP attempts counted in isolated ledger; tokens not inferred from SSE deltas"})
                new_json(result_file(experiment,arm,split,qid),raw)
                finish_reservation(path,"success" if raw.get("success") else "failed")
                print(json.dumps({k:raw.get(k) for k in ("id","arm","split","success","actual_chain","elapsed_ms","first_token_ms")}),flush=True)
            finally:
                # Exact generated account and conversation; preserve raw artifacts, never broad deletes.
                if cid is not None and token:
                    try:body(req("DELETE",f"/api/chat/conversations/{cid}",token))
                    except Exception:raise RuntimeError("isolated conversation cleanup failed; stop")
                if uid is not None:
                    q.execute("SELECT run_id FROM agent_run WHERE user_id=%s",(str(uid),))
                    for (rid,) in q.fetchall():q.execute("DELETE FROM agent_step WHERE run_id=%s",(rid,))
                    q.execute("DELETE FROM agent_run WHERE user_id=%s",(str(uid),))
                    q.execute("DELETE FROM qa_log WHERE user_id=%s",(uid,))
                    q.execute("DELETE FROM user_memory WHERE user_id=%s",(uid,))
                    q.execute("DELETE FROM user WHERE id=%s AND username=%s",(uid,owner))
                    if q.rowcount!=1:raise ValueError("isolated account cleanup failed")
    finally:q.close();c.close();rr.close();s.close()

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
    return {"http":status,"success":len(ends)==1 and len(saves)==1 and not errors and persisted and bool(str(answer).strip()) and "".join(chunks)==answer and events.index(ends[0])<events.index(saves[0]),
        "routed":routes,"actual_chain":actual,"first_token_ms":first,"end_ms":end_time,"elapsed_ms":elapsed,"delta_events":len(chunks),"answer":answer,
        "answer_chars":len(answer),"source_files":names(srcs),"raw_sources":srcs,"unmapped_sources":[f"unknown:{i}:{src.get('doc_id', '')}" for i,src in enumerate(srcs) if isinstance(src,dict) and not names([src])],"source_doc_ids":[str(x.get("doc_id")) for x in srcs if isinstance(x,dict)] if isinstance(srcs,list) else [],
        "end_count":len(ends),"saved_count":len(saves),"error_count":len(errors),"persisted_id":mid,"qa_log_id":link,"persisted_matches_end":persisted,"trace":t}

def main():
    a=argparse.ArgumentParser();a.add_argument("dataset",type=Path);a.add_argument("experiment",type=Path);a.add_argument("work",type=Path)
    a.add_argument("arm",choices=("baseline","optimized"));a.add_argument("split",choices=("dev","heldout"))
    z=a.parse_args()
    lock=z.experiment/"active-run.lock"
    with lock.open("x",encoding="utf8") as f:f.write(str(os.getpid()))
    try:run(z.dataset,z.experiment,z.work,z.arm,z.split)
    finally:lock.unlink()
if __name__=="__main__":main()
