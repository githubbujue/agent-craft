from pathlib import Path
import json,hashlib,sqlite3
w=Path(__file__).resolve().parent
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
u=w/"stage7-upload-results.json"
rows=json.loads(u.read_text(encoding="utf8"));m=json.loads((w/"stage7-corpus/manifest.json").read_text(encoding="utf8"))
assert len(rows)==len(m["files"])==23 and all(x["outcome"]=="parsed_indexed" and x["sql_chunks"]==x["vector_chunks"]>0 for x in rows)
assert rows[-1]["vector_total"]==sum(x["vector_chunks"] for x in rows)==27
assert sha(w/"stage7-corpus/manifest.json")=="cd36b9d0c6d01c1cdbf36c57399db4a4444f3a852e685affd4866f45708660d6"
marker={"isolated":True,"database":"agentcraft_demo","db_user":"demo_test","mysql_port":33319,"redis_port":36380,
        "uploads_sha256":sha(u),"index_sha256":{n:sha(w/"faiss"/n) for n in ("index.faiss","index.pkl")},
        "corpus_sha256":sha(w/"stage7-corpus/manifest.json"),"chunk_config":{"strategy":"semantic","size":500,"overlap":50,"min_chunk_size":100},
        "embedding_provider_model":"text-embedding-v1","generation_model":"deepseek-flash","reranker":"simple"}
with (w/"stage7-isolation.json").open("x",encoding="utf8") as f:json.dump(marker,f,indent=2)
print("SEALED",len(rows),rows[-1]["vector_total"],"facts",sum(x.get("matched_fact_count",0) for x in rows),"/",sum(x.get("expected_fact_count",0) for x in rows))
with sqlite3.connect(w/"stage7-provider-attempts.sqlite3") as c:
    print("LEDGER",c.execute("SELECT provider,COUNT(*),SUM(reserved_microyuan) FROM attempt GROUP BY provider").fetchall())
