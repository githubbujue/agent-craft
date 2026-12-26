# -*- coding: utf-8 -*-
"""AgentCraft SSE isolated integration benchmark. Never run against production."""
import argparse, concurrent.futures, hashlib,json,math,os,secrets,statistics,threading,time,uuid
from pathlib import Path
from urllib.parse import urlsplit
import mysql.connector,redis,requests

def args():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base",required=True,help="Isolated Vite URL")
    p.add_argument("--java-url",required=True)
    p.add_argument("--python-url",required=True)
    p.add_argument("--mysql-port",required=True,type=int)
    p.add_argument("--redis-port",required=True,type=int)
    p.add_argument("--schema",required=True)
    p.add_argument("--expected-datadir",required=True)
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--concurrency",type=int,default=4,choices=[3,4,5])
    p.add_argument("--timeout",type=float,default=90)
    p.add_argument("--settle",type=float,default=12,help="Wait after disconnect, bounded polling")
    p.add_argument("--disconnect-after",choices=["routed","token"],default="token")
    p.add_argument("--confirm-isolated",action="store_true",required=True)
    return p.parse_args()

def safe_base(value):
    u=urlsplit(value)
    assert u.scheme=="http" and u.hostname=="127.0.0.1" and u.port not in (None,80,443,3000,8000,8080,3306,6379)
    assert not u.username and not u.password and u.path in ("","/") and not u.query and not u.fragment
    return value.rstrip("/")

def event_reader(lines):
    """SSE spec: accept multiple data lines, comments and blank separators."""
    data=[]
    for line in lines:
        if isinstance(line,bytes):line=line.decode("utf8",errors="strict")
        line=line.rstrip("\r")
        if not line:
            if data:
                yield json.loads("\n".join(data));data=[]
        elif line.startswith("data:"):data.append(line[5:].lstrip(" "))
    if data:yield json.loads("\n".join(data))

def percentile(values,q):
    # nearest-rank; meaningful as descriptive evidence only at this tiny n
    xs=sorted(values);return xs[max(0,math.ceil(q*len(xs))-1)] if xs else None

def main():
    a=args()
    base=safe_base(a.base);java=safe_base(a.java_url);python=safe_base(a.python_url)
    assert len({urlsplit(x).port for x in (base,java,python)})==3
    assert a.mysql_port not in (3306,6379,3000,8000,8080) and a.redis_port not in (3306,6379,3000,8000,8080)
    assert a.mysql_port!=a.redis_port and any(x in a.schema.lower() for x in ("demo","test","synthetic"))
    datadir=Path(a.expected_datadir).resolve()
    assert any(x in str(datadir).lower() for x in ("demo","test","isolated"))
    assert a.timeout>=10 and 1<=a.settle<=60
    dbuser=os.environ["AGENTCRAFT_BENCH_DB_USER"];dbpass=os.environ["AGENTCRAFT_BENCH_DB_PASSWORD"]
    rpass=os.getenv("AGENTCRAFT_BENCH_REDIS_PASSWORD") or None
    db=mysql.connector.connect(host="127.0.0.1",port=a.mysql_port,user=dbuser,password=dbpass,database=a.schema,autocommit=True,connection_timeout=5)
    q=db.cursor()
    q.execute("SELECT @@port,@@datadir,DATABASE()")
    port,actual,name=q.fetchone()
    assert port==a.mysql_port and Path(actual).resolve()==datadir and name==a.schema
    r=redis.Redis(host="127.0.0.1",port=a.redis_port,password=rpass,decode_responses=True,socket_timeout=4)
    assert r.ping() and r.info("server")["tcp_port"]==a.redis_port
    # Guard isolated Java/Python from basic health checks before DB fixture.
    def req(method,path,token=None,root=base,**kw):
        h={"Origin":"http://127.0.0.1:3000","Referer":"http://127.0.0.1:3000/chat","Sec-Fetch-Site":"same-origin","Sec-Fetch-Mode":"cors"}
        if token:h["Authorization"]="Bearer "+token
        s=requests.Session();s.trust_env=False
        try:return s.request(method,root+path,headers=h,timeout=a.timeout,**kw)
        finally:s.close()
    assert req("GET","/login").status_code==200
    assert req("GET","/api/chat/conversations",root=java).status_code in (401,403)
    assert req("GET","/api/memory/1",root=python).status_code==401
    def scalar(sql,params=()):
        q.execute(sql,params);return q.fetchone()[0]
    def rows(sql,params=()):
        q.execute(sql,params);return q.fetchall()
    def body(res):
        assert res.status_code==200 and res.json()["code"]==200
        return res.json().get("data")
    marker=uuid.uuid4().hex[:12];name="ssebench_"+marker;uid=None;phone=None;pw=secrets.token_urlsafe(28);tok=None;cids=[]
    # No real SMS; exact synthetic row created only after DB isolation proof.
    # Subsequent API login must demonstrably migrate this very row in isolated DB.
    result={"scope":{"schema":a.schema,"mysql_port":a.mysql_port,"redis_port":a.redis_port,"base":base,"java_url":java,"python_url":python},"mode":"real_isolated_sse","concurrency":a.concurrency,"question":"你好！","cases":[],"passed":False}
    scope=a.output.with_suffix(".cleanup-scope.json")
    def save_scope():scope.write_text(json.dumps({"uid":uid,"phone":phone,"username":name,"conversation_ids":cids}),encoding="utf8")
    def conv(title):
        d=body(req("POST","/api/chat/conversations",tok,params={"title":"ssebench "+marker+" "+title}))
        cid=int(d["id"]);assert scalar("SELECT COUNT(*) FROM conversation WHERE id=%s AND user_id=%s",(cid,uid))==1
        cids.append(cid);save_scope();return cid
    def persisted(cid):
        assert cid in cids
        rr=rows("SELECT m.id,m.role,SHA2(m.content,256) FROM message m JOIN conversation c ON c.id=m.conversation_id WHERE c.id=%s AND c.user_id=%s ORDER BY m.id",(cid,uid))
        ass=[x for x in rr if x[1]=="assistant"];us=[x for x in rr if x[1]=="user"]
        logs=rows("SELECT q.id,q.message_id,SHA2(q.answer,256) FROM qa_log q JOIN message m ON m.id=q.message_id JOIN conversation c ON c.id=m.conversation_id WHERE c.id=%s AND c.user_id=%s AND q.user_id=%s",(cid,uid,uid))
        return {"user_count":len(us),"assistant_count":len(ass),"assistant_ids":[x[0] for x in ass],"qa_count":len(logs),"qa_message_ids":[x[1] for x in logs],"message_answer_match":len(ass)==1 and len(logs)==1 and ass[0][2]==logs[0][2]}
    def stream(cid,label,barrier=None,disconnect=None):
        out={"case":label,"conversation_id":cid,"http":None,"ttft_ms":None,"total_ms":None,"token_events":0,"end_count":0,"saved_ids":[],"error_count":0,"route":None,"disconnect_requested":disconnect,"disconnect_observed":False}
        start=None
        try:
            s=requests.Session();s.trust_env=False
            if barrier:barrier.wait(timeout=10)
            start=time.perf_counter()
            with s.post(base+"/api/chat/stream",headers={"Authorization":"Bearer "+tok,"Origin":"http://127.0.0.1:3000","Accept":"text/event-stream"},json={"conversationId":cid,"content":"你好！"},timeout=(8,a.timeout),stream=True) as res:
                out["http"]=res.status_code;out["content_type_sse"]="text/event-stream" in res.headers.get("Content-Type","")
                if res.status_code!=200 or not out["content_type_sse"]:return out
                # chunk_size=1 avoids requests' default buffering of small SSE packets.
                for evt in event_reader(res.iter_lines(chunk_size=1)):
                    typ=evt.get("type")
                    if typ=="routed":out["route"]=evt.get("task_type")
                    if typ=="token" and evt.get("content"):
                        out["token_events"]+=1
                        if out["ttft_ms"] is None:out["ttft_ms"]=round((time.perf_counter()-start)*1000,2)
                    if typ=="end":out["end_count"]+=1
                    if typ=="saved":
                        ident=str(evt.get("persistedMessageId"))
                        assert ident.isdecimal() and str(evt.get("messageId"))==ident
                        out["saved_ids"].append(int(ident))
                    if typ=="error":out["error_count"]+=1
                    if disconnect and typ==disconnect:
                        out["disconnect_observed"]=True
                        break # closing response simulates actual client abort; server may finish
            return out
        except Exception as e:
            out["exception_type"]=type(e).__name__;return out
        finally:
            if start is not None:out["total_ms"]=round((time.perf_counter()-start)*1000,2)
            try:s.close()
            except Exception:pass
    def successful(row,dbrow):
        return row["http"]==200 and row.get("content_type_sse") and row["ttft_ms"] is not None and row["end_count"]==1 and row["error_count"]==0 and len(row["saved_ids"])==1 and dbrow["user_count"]==1 and dbrow["assistant_count"]==1 and dbrow["qa_count"]==1 and dbrow["assistant_ids"]==row["saved_ids"]==dbrow["qa_message_ids"] and dbrow["message_answer_match"]
    def cleanup():
        nonlocal uid
        if phone:
            found=rows("SELECT id FROM user WHERE phone=%s AND username=%s",(phone,name))
            if found:
                assert len(found)==1 and (uid is None or uid==found[0][0]);uid=found[0][0]
                owned=[int(x[0]) for x in rows("SELECT id FROM conversation WHERE user_id=%s",(uid,))]
                assert set(owned).issubset(set(cids))
                if owned and not tok:raise RuntimeError("No authenticated cleanup token")
                for cid in owned:
                    res=req("DELETE","/api/chat/conversations/"+str(cid),tok)
                    assert res.status_code==200 and res.json()["code"]==200
                runs=[x[0] for x in rows("SELECT run_id FROM agent_run WHERE user_id=%s",(str(uid),))]
                db.start_transaction()
                try:
                    for run in runs:
                        q.execute("DELETE FROM agent_step WHERE run_id=%s",(run,))
                        q.execute("DELETE FROM agent_run WHERE run_id=%s AND user_id=%s",(run,str(uid)))
                    q.execute("DELETE FROM qa_log WHERE user_id=%s",(uid,))
                    q.execute("DELETE FROM user_memory WHERE user_id=%s",(uid,))
                    q.execute("DELETE FROM user WHERE id=%s AND username=%s AND phone=%s",(uid,name,phone));assert q.rowcount==1
                    db.commit()
                except Exception:db.rollback();raise
                for cid in cids:
                    assert scalar("SELECT COUNT(*) FROM conversation WHERE id=%s AND user_id=%s",(cid,uid))==0
                    assert scalar("SELECT COUNT(*) FROM message WHERE conversation_id=%s",(cid,))==0
                    assert scalar("SELECT COUNT(*) FROM conversation_context WHERE conversation_id=%s",(cid,))==0
                    assert not r.exists(*[f"conv:ctx:{cid}",f"conv:ctx:conv:ctx:{cid}",f"conv:summary:{cid}",f"conversation:{cid}:messages",f"conversation:{cid}:summary"])
                for table in ("qa_log","user_memory","agent_run"):
                    assert scalar("SELECT COUNT(*) FROM "+table+" WHERE user_id=%s",(uid,))==0
                for run in runs:assert scalar("SELECT COUNT(*) FROM agent_step WHERE run_id=%s",(run,))==0
        scope.unlink(missing_ok=True)
    error=None
    try:
        a.output.parent.mkdir(parents=True,exist_ok=True)
        for _ in range(20):
            candidate="199"+"".join(str(secrets.randbelow(10)) for _ in range(8))
            if not scalar("SELECT COUNT(*) FROM user WHERE phone=%s",(candidate,)):phone=candidate;break
        assert phone;save_scope()
        q.execute("INSERT INTO user(phone,username,password,status) VALUES(%s,%s,%s,1)",(phone,name,pw));uid=q.lastrowid;save_scope()
        d=body(req("POST","/api/auth/login",json={"phone":phone,"password":pw}));assert int(d["user"]["id"])==uid
        # Exact isolated row migration proves Vite pointed at the intended database.
        assert scalar("SELECT COUNT(*) FROM user WHERE id=%s AND phone=%s AND username=%s AND LEFT(password,2)='$2'",(uid,phone,name))==1
        tok=d["accessToken"]
        assert req("GET","/api/memory/"+str(uid),tok).status_code==200
        result["isolation_verified_api_login_migrated_exact_fixture"]=True
        parallel=[conv("concurrent-"+str(i+1)) for i in range(a.concurrency)]
        barrier=threading.Barrier(a.concurrency)
        with concurrent.futures.ThreadPoolExecutor(max_workers=a.concurrency) as pool:
            futures=[pool.submit(stream,cid,"parallel-"+str(i+1),barrier) for i,cid in enumerate(parallel)]
            out=[f.result(timeout=a.timeout+20) for f in futures]
        for row in out:
            p=persisted(row["conversation_id"]);row["persistence"]=p;row["passed"]=successful(row,p);result["cases"].append(row)
        result["concurrent_pass"]=all(row["passed"] for row in out)
        result["parallel_latency_ms"]={k:{"p50":round(statistics.median(v),2) if v else None,"p95":percentile(v,.95),"n":len(v)} for k in ("ttft_ms","total_ms") for v in [[row[k] for row in out if row.get(k) is not None]]}
        ab=conv("disconnect");row=stream(ab,"disconnect",disconnect=a.disconnect_after)
        # The server may continue sending or persist a completed answer after client close.
        t=time.monotonic()+a.settle
        while time.monotonic()<t:time.sleep(min(.5,max(0,t-time.monotonic())))
        p=persisted(ab);row["persistence_after_settle"]=p
        row["passed"]=row["disconnect_observed"] and p["user_count"]<=1 and p["assistant_count"]<=1 and p["qa_count"]<=1 and (p["assistant_count"]==0 and p["qa_count"]==0 or p["message_answer_match"])
        row["disconnect_persistence_interpretation"]="completed_server_side" if p["assistant_count"]==1 else "no_completed_assistant_at_observation"
        result["cases"].append(row)
        rec=conv("recovery");row=stream(rec,"post_disconnect_recovery");p=persisted(rec);row["persistence"]=p;row["passed"]=successful(row,p);result["cases"].append(row)
        auth=conv("authorization-rejection")
        for label,token in [("missing-token",None),("malformed-token","invalid-synthetic-jwt")]:
            res=req("POST","/api/chat/stream",token,json={"conversationId":auth,"content":"你好！"})
            p=persisted(auth)
            result["cases"].append({"case":label,"http":res.status_code,"conversation_id":auth,"persistence":p,"passed":res.status_code in (401,403) and p["user_count"]==p["assistant_count"]==p["qa_count"]==0})
        orphan=scalar("SELECT COUNT(*) FROM qa_log q LEFT JOIN message m ON m.id=q.message_id WHERE q.user_id=%s AND (q.message_id IS NULL OR m.id IS NULL)",(uid,))
        total=scalar("SELECT COUNT(*) FROM qa_log WHERE user_id=%s",(uid,))
        expected_count=sum(row.get("persistence",row.get("persistence_after_settle",{})).get("qa_count",0) for row in result["cases"] if row["case"] not in ("missing-token","malformed-token"))
        result["qa_log_scope_integrity"]={"orphan_count":orphan,"actual_count":total,"expected_count":expected_count}
        result["passed"]=all(row["passed"] for row in result["cases"]) and orphan==0 and total==expected_count
    except Exception as e:
        error={"type":type(e).__name__,"line":__import__("traceback").extract_tb(e.__traceback__)[-1].lineno}
        result["error"]=error
    finally:
        try:cleanup();result["cleanup_verified"]=True
        except Exception as e:
            result["cleanup_verified"]=False;result["cleanup_error_type"]=type(e).__name__;result["passed"]=False
        a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
        print(json.dumps({"passed":result["passed"],"cases":len(result["cases"]),"cleanup_verified":result["cleanup_verified"],"output":str(a.output)},ensure_ascii=False))
        q.close();db.close();r.close()
    raise SystemExit(0 if result["passed"] else 1)

if __name__=="__main__":main()
