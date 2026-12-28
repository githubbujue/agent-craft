from pathlib import Path
import requests,sqlite3,mysql.connector,json,hashlib,secrets,shutil,os
w=Path(__file__).resolve().parent
assert w.name.startswith("AgentCraft-stage7-isolated-")
root=Path(json.loads((w/"demo-workspace.json").read_text(encoding="utf-8-sig"))["project"]).resolve()
c=mysql.connector.connect(host="127.0.0.1",port=33319,database="agentcraft_demo",user="demo_test",password="demo-isolated-db-fixture",autocommit=True)
q=c.cursor();q.execute("SELECT @@port,@@datadir,DATABASE()");p,d,schema=q.fetchone();assert p==33319 and Path(d).resolve()==w/"mysql-data" and schema=="agentcraft_demo"
def counts():
    q.execute("SELECT COUNT(*) FROM knowledge_doc");nd=q.fetchone()[0]
    q.execute("SELECT COUNT(*) FROM knowledge_chunk");nc=q.fetchone()[0]
    return {"docs":nd,"chunks":nc,"index_sha":hashlib.sha256((w/"faiss/index.faiss").read_bytes()).hexdigest(),"metadata_sha":hashlib.sha256((w/"faiss/index.pkl").read_bytes()).hexdigest()}
def attempts():
    with sqlite3.connect(w/"stage7-provider-attempts.sqlite3") as z:return dict(z.execute("SELECT provider,count(*) FROM attempt GROUP BY provider"))
before=counts();b=attempts();assert before["docs"]==26 and before["chunks"]==36
s=requests.Session();s.trust_env=False
token=(w/".secrets/internal-token").read_text().strip()
fixture=Path(os.environ["AGENTCRAFT_P3_FIXTURE_DIR"]).resolve()
results=[]
for i,name in enumerate(("bad_columns.csv","bad_encoding.csv","bad_quotes.csv")):
    file=w/"py-temp"/name;shutil.copy2(fixture/name,file)
    r=s.post("http://127.0.0.1:18001/api/parse",headers={"X-Internal-Token":token},json={"file_path":str(file),"doc_id":990000+i},timeout=20)
    results.append({"file":name,"entry":"Python private parse","http":r.status_code,"unchanged":counts()==before and attempts()==b})
    assert r.status_code==422 and counts()==before and attempts()==b
admin="stage7-p3-negative-"+secrets.token_hex(5);pw=secrets.token_urlsafe(24)
q.execute("INSERT INTO admin(username,password,role) VALUES(%s,%s,'ADMIN')",(admin,pw));aid=q.lastrowid
try:
    base="http://127.0.0.1:13000";headers={"Origin":"http://127.0.0.1:3000","Referer":"http://127.0.0.1:3000/admin/login"}
    r=s.post(base+"/api/admin/login",headers=headers,data={"username":admin,"password":pw},timeout=10)
    assert r.status_code==200;data=r.json()["data"];assert int(data["admin"]["id"])==aid
    headers["Authorization"]="Bearer "+data["accessToken"]
    source=root/"docs/demo-knowledge-base/upload/05_incident_runbook.pptx"
    with source.open("rb") as f:r=s.post(base+"/api/admin/knowledge/upload",headers=headers,files={"file":(source.name,f,"application/vnd.openxmlformats-officedocument.presentationml.presentation")},timeout=10)
    results.append({"file":source.name,"entry":"Frontend proxy Java upload","http":r.status_code,"unchanged":counts()==before and attempts()==b})
    assert r.status_code==415 and counts()==before and attempts()==b
finally:
    q.execute("DELETE FROM admin WHERE id=%s AND username=%s",(aid,admin));assert q.rowcount==1
out={"results":results,"before":before,"after":counts(),"provider_attempts_before":b,"provider_attempts_after":attempts()}
with (w/"stage7-p3-negatives.json").open("x",encoding="utf8") as f:json.dump(out,f,ensure_ascii=False,indent=2)
for x in results:print(json.dumps(x))
q.close();c.close();s.close()
