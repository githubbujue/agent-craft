"""P1 matched legacy smoke, no heldout dataset reused; exact isolated entry."""
from pathlib import Path
import sys,json,sqlite3,secrets,argparse,time
import requests,mysql.connector,redis
import paired_rag_run as test
w=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument("--phase",choices=("p3_smoke",),required=True);z=p.parse_args()
test.guard(w)
m=json.loads((w/"demo-workspace.json").read_text(encoding="utf-8-sig"))
assert w.name.startswith("AgentCraft-stage7-isolated-") and Path(m["work"]).resolve()==w
rows=json.loads((w/"stage7-upload-results.json").read_text(encoding="utf8"))
test.id_to_name={str(x["doc_id"]):x["file"] for x in rows if x.get("outcome")=="parsed_indexed"}
assert len(test.id_to_name)==26
def count():
    with sqlite3.connect(w/"stage7-provider-attempts.sqlite3",timeout=5) as c:return dict(c.execute("SELECT provider,COUNT(*) FROM attempt GROUP BY provider"))
if z.phase in ("before","after","refined"):
    cases=[("legacy-Q21-L3","请分析2026年9月普通住宿两晚、完整差旅两天并领取餐补和交通补贴的最高合计金额，说明采用哪个版本。","1090元，FIN-2026.3；住宿420×2、餐补85×2、交通40×2；不得把旧版当现行。",["02_travel_expense.docx","09_archived_expense.txt"]),
           ("legacy-Q22-L3-unknown","请比较 CC-GW520 与 CC-GW240 的官方质保期限，现有知识库能分别确认几年吗？","两种型号均无官方质保期信息，不应编造。",[])]
elif z.phase=="route_smoke":
    # Distinct legacy OCR fact, NOT the heldout R767 nor same source/label.
    cases=[("legacy-ocr-boundary","请从知识库的 CC-OCR-71 通知里确认检查间隔多少天？","23天",["11_ocr_notice.png"])]
else:
    cases=[("legacy-usage","正式员工每月最多远程办公几天？","4天",["01_employee_policy.md"])]
if z.phase=="p3_smoke":
    cases=[("p3-csv-row","CSV中 CC-P3-CSV-41 的 retention_days 为多少天？","17天，必须对应CC-P3-CSV-41。",["p3_inventory.csv"]),
    ("p3-pdf-scan","扫描页记录 CC-P3-PDF-42 的 Retention 是多少天？","37天，来源p3_mixed.pdf第2页OCR。",["p3_mixed.pdf"])]
test.s=requests.Session();test.s.trust_env=False;test.base="http://127.0.0.1:13000"
test.c=mysql.connector.connect(host="127.0.0.1",port=33319,database="agentcraft_demo",user="demo_test",password="demo-isolated-db-fixture",autocommit=True,connection_timeout=5)
test.q=test.c.cursor();q=test.q;q.execute("SELECT @@port,@@datadir,DATABASE()");port,d,db=q.fetchone();assert port==33319 and Path(d).resolve()==w/"mysql-data" and db=="agentcraft_demo"
out=w/"stage7-p1-smoke";out.mkdir(exist_ok=True)
try:
    for ident,question,gold,sources in cases:
        before=count()
        if before.get("deepseek",0)>114:raise RuntimeError("insufficient remaining request budget")
        path=out/f"{z.phase}-{ident}.json";lock=path.with_suffix(".reserved")
        assert not path.exists()
        with lock.open("x",encoding="utf8") as f:f.write("one request, no retries\n")
        uid=cid=token=None
        try:
            phone="199"+str(secrets.randbelow(100000000)).zfill(8);pw=secrets.token_urlsafe(24);owner="eval7-p1-"+secrets.token_hex(6)
            q.execute("SELECT COUNT(*) FROM user WHERE phone=%s",(phone,));assert q.fetchone()[0]==0
            q.execute("INSERT INTO user(username,phone,password,status) VALUES(%s,%s,%s,1)",(owner,phone,pw));uid=q.lastrowid
            login=test.body(test.req("POST","/api/auth/login",json={"phone":phone,"password":pw}));token=login["accessToken"];assert int(login["user"]["id"])==uid
            conv=test.body(test.req("POST","/api/chat/conversations",token,params={"title":"stage7-p1:"+ident}));cid=int(conv["id"])
            raw=test.do_stream(uid,token,cid,question)
            if z.phase=="usage_smoke":
                for _ in range(16):
                    t=test.trace(uid,cid)
                    raw["trace"]=t
                    if any(x.get("step_type")=="run_metrics" for x in t.get("steps",[])):break
                    time.sleep(.5)
            after=count()
            raw.update({"phase":z.phase,"id":ident,"question":question,"expected":gold,"expected_sources":sources,"provider_attempts":{k:after.get(k,0)-before.get(k,0) for k in ("deepseek","dashscope")}})
            with path.open("x",encoding="utf8") as f:json.dump(raw,f,ensure_ascii=False,indent=2,default=str)
            print(json.dumps({k:raw.get(k) for k in ("id","phase","actual_chain","success","provider_attempts","elapsed_ms","source_files")},ensure_ascii=False),flush=True)
        finally:
            if cid is not None and token:test.body(test.req("DELETE",f"/api/chat/conversations/{cid}",token))
            if uid is not None:
                q.execute("SELECT run_id FROM agent_run WHERE user_id=%s",(str(uid),))
                for (rid,) in q.fetchall():q.execute("DELETE FROM agent_step WHERE run_id=%s",(rid,))
                q.execute("DELETE FROM agent_run WHERE user_id=%s",(str(uid),))
                q.execute("DELETE FROM qa_log WHERE user_id=%s",(uid,));q.execute("DELETE FROM user_memory WHERE user_id=%s",(uid,))
                q.execute("DELETE FROM user WHERE id=%s AND username=%s",(uid,owner));assert q.rowcount==1
finally:q.close();test.c.close();test.s.close()
