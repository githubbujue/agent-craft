from pathlib import Path
import json,time,secrets,mysql.connector,requests,sys
work=Path(__file__).resolve().parent
phase=sys.argv[1] if len(sys.argv)>1 else "before"
c=mysql.connector.connect(host="127.0.0.1",port=33319,database="agentcraft_demo",user="demo_test",password="demo-isolated-db-fixture",autocommit=True)
q=c.cursor();q.execute("SELECT @@port,@@datadir,DATABASE()");p,d,n=q.fetchone();assert p==33319 and Path(d).resolve()==work/"mysql-data" and n=="agentcraft_demo"
base="http://127.0.0.1:18082"
s=requests.Session();s.trust_env=False
def req(method,path,t=None,**kw):
    h={"Origin":"http://127.0.0.1:3000"}
    if t:h["Authorization"]="Bearer "+t
    return s.request(method,base+path,headers=h,timeout=15,**kw)
def body(r):
    assert r.status_code==200 and r.json()["code"]==200
    return r.json()["data"]
def counts(admin,cid,uid):
    if admin:
        q.execute("SELECT role,COUNT(*) FROM admin_message WHERE conversation_id=%s GROUP BY role",(cid,));rows=dict(q.fetchall())
        return {"user":rows.get("user",0),"assistant":rows.get("assistant",0),"qa":None}
    q.execute("SELECT role,COUNT(*) FROM message WHERE conversation_id=%s GROUP BY role",(cid,));rows=dict(q.fetchall())
    q.execute("SELECT COUNT(*) FROM qa_log q JOIN message m ON m.id=q.message_id WHERE m.conversation_id=%s AND q.user_id=%s",(cid,uid))
    return {"user":rows.get("user",0),"assistant":rows.get("assistant",0),"qa":q.fetchone()[0]}
results=[]
try:
    for _ in range(60):
        try:
            if req("GET","/api/admin/users").status_code==403:break
        except requests.RequestException:pass
        time.sleep(1)
    else:raise RuntimeError("stub Java not ready")
    ap=secrets.token_urlsafe(24);up=secrets.token_urlsafe(24)
    admin_name="fault-"+phase+"-"+secrets.token_hex(4)
    q.execute("INSERT INTO admin(username,password,role) VALUES(%s,%s,'ADMIN')",(admin_name,ap));aid=q.lastrowid
    at=body(req("POST","/api/admin/login",data={"username":admin_name,"password":ap}))["accessToken"]
    phone="199"+"".join(str(secrets.randbelow(10)) for _ in range(8))
    q.execute("SELECT COUNT(*) FROM user WHERE phone=%s",(phone,));assert q.fetchone()[0]==0
    q.execute("INSERT INTO user(username,phone,password,status) VALUES(%s,%s,%s,1)",("fault-"+phase,phone,up));uid=q.lastrowid
    ut=body(req("POST","/api/auth/login",json={"phone":phone,"password":up}))["accessToken"]
    for admin,t,owner in [(False,ut,uid),(True,at,aid)]:
        prefix="/api/admin-chat" if admin else "/api/chat"
        stream="/messages/stream" if admin else "/stream"
        for kind in ("EXPLICIT","EOF","BROKEN","DUPLICATE","RECOVER"):
            cid=int(body(req("POST",prefix+"/conversations",t,params={"title":"synthetic stub "+kind}))["id"])
            ev=[];http=None;transport_error=None
            try:
                with req("POST",prefix+stream,t,json={"conversationId":cid,"content":"SYNTH_FAULT_"+kind},stream=True) as r:
                    http=r.status_code
                    for line in r.iter_lines(chunk_size=16):
                        if line.startswith(b"data:"):
                            try:ev.append(json.loads(line[5:].strip()))
                            except ValueError:pass
            except requests.RequestException as e:transport_error=type(e).__name__
            time.sleep(.25)
            ct=counts(admin,cid,owner)
            row={"phase":phase,"role":"admin" if admin else "user","case":kind,"http":http,"event_types":[e.get("type") for e in ev],"transport_error":transport_error,"persistence":ct,
                "saved":sum(e.get("type")=="saved" for e in ev),"end":sum(e.get("type")=="end" for e in ev),"error":sum(e.get("type")=="error" for e in ev)}
            row["expected_pass"]=ct["user"]==1 and ((kind=="RECOVER" and ct["assistant"]==1 and row["saved"]==1 and (admin or ct["qa"]==1)) or (kind!="RECOVER" and ct["assistant"]==0 and row["saved"]==0 and (admin or ct["qa"]==0)))
            results.append(row);print(json.dumps(row),flush=True)
    (work/("sse-fault-"+phase+".json")).write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf8")
except Exception as e:
    print("FAULT_HARNESS_BLOCKED",type(e).__name__,__import__("traceback").extract_tb(e.__traceback__)[-1].lineno,flush=True);raise SystemExit(1)
finally:q.close();c.close();s.close()
