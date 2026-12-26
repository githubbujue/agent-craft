from pathlib import Path
import re,time,mysql.connector,secrets
base=Path(__file__).resolve().parent
root=Path(__import__("os").environ["AGENTCRAFT_PROJECT_ROOT"]).resolve()
for _ in range(45):
    try:c=mysql.connector.connect(host="127.0.0.1",port=33319,user="root",password="",connection_timeout=2,autocommit=True);break
    except Exception:time.sleep(1)
else:raise RuntimeError("Isolated DB not ready")
q=c.cursor()
q.execute("SELECT @@port,@@datadir");port,path=q.fetchone()
assert port==33319 and Path(path).resolve()==(base/"mysql-data").resolve()
q.execute("CREATE DATABASE agentcraft_demo CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
q.execute("USE agentcraft_demo")
ddl=(root/"sql/init.sql").read_text(encoding="utf-8-sig")
tables=re.findall(r"(?ms)^CREATE TABLE\s+\x60[^\x60]+\x60\s*\(.*?\)\s*ENGINE=.*?;\s*$",ddl)
assert len(tables)>=15
q.execute("SET FOREIGN_KEY_CHECKS=0")
for stmt in tables:q.execute(re.sub(r"\bAUTO_INCREMENT=\d+\b","AUTO_INCREMENT=1",stmt))
q.execute("SET FOREIGN_KEY_CHECKS=1")
q.execute("""CREATE TABLE IF NOT EXISTS user_memory (
 id bigint NOT NULL AUTO_INCREMENT PRIMARY KEY,user_id bigint NOT NULL,memory_key varchar(128) NOT NULL,
 memory_value json NOT NULL,source varchar(32) NOT NULL,confidence double NOT NULL DEFAULT 1.0,
 create_time datetime DEFAULT CURRENT_TIMESTAMP,update_time datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 UNIQUE KEY uk_user_memory(user_id,memory_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
q.execute("SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='qa_log' AND COLUMN_NAME='message_id'")
if q.fetchone()[0]==0:q.execute("ALTER TABLE qa_log ADD COLUMN message_id BIGINT NULL, ADD UNIQUE KEY uk_qa_log_message_id (message_id)")
dbpw="demo-isolated-db-fixture"
q.execute("CREATE USER 'demo_test'@'127.0.0.1' IDENTIFIED BY %s",(dbpw,))
q.execute("GRANT ALL PRIVILEGES ON agentcraft_demo.* TO 'demo_test'@'127.0.0.1'")
q.execute("SELECT COUNT(*) FROM user");assert q.fetchone()[0]==0
q.execute("SELECT COUNT(*) FROM admin");assert q.fetchone()[0]==0
q.execute("INSERT INTO admin(username,password,role) VALUES(%s,%s,'ADMIN')",("demo-admin","DemoOnly-Admin-2026"))
q.execute("INSERT INTO user(username,phone,password,status) VALUES(%s,%s,%s,1)",("Demo Viewer","19900000001","DemoOnly-User-2026"))
q.close();c.close()
print("ISOLATED_SCHEMA_READY empty_admin_user=true all_DDL_only=true")
