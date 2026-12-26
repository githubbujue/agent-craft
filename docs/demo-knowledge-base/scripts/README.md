# Windows 独立演示知识库复验（不写正式 AgentCraft）

此目录是启动/复验脚本；全部文件放在 `docs/demo-knowledge-base/scripts`。需要已有 Java21、MySQL8.4、Redis、Node、项目 Python venv（依赖已安装）、Java 已构建 JAR、前端 node_modules。仅使用独立端口 33319/36380/18081/18001/13000；不能与另一个 demo 并行。生产 3306/6379/8080/8000/3000 不会停止。不要使用 start-all。

## 准备、启动

在 PowerShell 运行（替换自己的工具绝对路径、选择一个**新的不存在目录**，必须位于仓库外）：

```powershell
$root = 'E:\aiproject\micro-service\AgentCraft'
$work = Join-Path $env:TEMP ('AgentCraft-demo-' + (Get-Date -Format yyyyMMdd-HHmmss))
$mysql = 'D:\software\MySQL\MySQL Server 8.4\bin'
$redis = 'C:\你的Redis目录\redis-server.exe'
$script = Join-Path $root 'docs\demo-knowledge-base\scripts'
& "$script\prepare-demo.ps1" -ProjectRoot $root -WorkDir $work
& "$script\start-demo.ps1" -WorkDir $work -MysqlBin $mysql -RedisExe $redis
```

若 Java 或 Node 不在 PATH，可指定 `-JavaExe`、`-NodeExe`。复制的是项目源码、已构建 JAR、合成上传文件与清单、问答；不复制生产 .env、FAISS、上传、数据库、真实密钥。Java 与 Python 两端用合成 JWT／独立内部令牌，Java Qiniu 禁用，Python 仅在子进程内从原 .env 加载白名单模型提供者参数（不输出或保存），禁用 web search，独立 FAISS。MySQL 初始化只执行 init.sql 的 CREATE TABLE，不导入原样例数据。启动脚本记录 PID/创建时刻/端口；端口冲突直接停止，不杀任何占用者。测试数据库 root 仅隔离 loopback，勿开放网络。

## 实际上传与测评

```powershell
$py = Join-Path $root 'python-service\venv\Scripts\python.exe'
# 路径供复验脚本读取 provider 白名单和 DDL；不复制实际 .env
$env:AGENTCRAFT_PROJECT_ROOT = $root
& $py "$work\upload_demo.py" "$work\corpus"
& $py "$work\benchmark_rag.py" "$work\corpus"
& $py "$work\matched_retrieval.py" "$work\corpus"
```

上传和模型推理会调用已配置的 embedding/rerank/生成服务，仅使用完全合成语料。请确认供应商额度。CSV/JSON 结果存 workdir；不要简单把本次指标视为普遍提升。独立 DB datadir / schema、FAISS路径在脚本里检查。禁止把已有生产索引放入 workdir。首次上传建议少量验证；如失败先读合成日志、不要盲目重复整批。

浏览器打开 http://127.0.0.1:13000/admin/login 或 /login。演示专用虚拟管理员 `demo-admin` / `DemoOnly-Admin-2026`；普通用户 `19900000001` / `DemoOnly-User-2026`（直接写入隔离表，未发真实短信）。这些仅用于 demo，不得用于生产。独立 Vite 代理将该 demo 浏览器 Origin 适配到既有 Java CORS，不改生产安全配置。页面用全新独立浏览器窗口，避免混淆生产管理员会话；演示数据不是正式知识库。

## 停止与保留

```powershell
& "$script\stop-demo.ps1" -WorkDir $work -MysqlBin $mysql -RedisExe $redis
# 只有明确要删除本次测试数据时添加 -PurgeData（清除隔离 DB/FAISS/上传/temp；保留 CSV/JSON/语料）
```

停止严格匹配保存的进程 PID/启动时间/可执行文件及端口，MySQL/Redis 额外验证 datadir/dir 后走本机 graceful shutdown。应用进程只停止已确认的隔离 PID。任何不一致均拒绝，数据保留。停止不影响生产。下次从新目录复验；原目录保留以供审计。**frontend/node_modules 是指向正式 node_modules 的 junction，不要递归删除整个 workspace**。Vite 缓存设在 demo 自己目录。若要清理其他文件，先确认停止、解除且不跟随 junction。脚本使用真实 JAR/源码/API 的隔离测试版本，原始 harness 已实际运行；这组可移植封装在当前阶段进行了 PowerShell/Python 语法及路径校验，未执行真实启动，避免碰撞当前 demo 与生产。

## 最终 Stage6 重放补充

- 最终上传接口直接拒绝真实 PPTX/XLSX/CSV：HTTP415、未创建文档；脚本断言 doc/chunk/vector 计数不变，记录 REJECTED_415 与空 doc_id。若继续历史测试工作区，仍可识别此前 FAILED 行。
- 默认不上传额外 JPEG：先用原 10 向量语料跑上传、真实问答、matched_retrieval，再运行阈值诊断和答案敏感性脚本。PNG 断言 CC-OCR-71 / 23 days；JPEG 是新增 CC-OCR-72 / 31 days。原 benchmark 与 paired retrieval 刻意拒绝已加入 JPEG 的工作区；诊断与敏感性脚本则只选择原十向量，在进程内排除额外 JPEG，不保存/更改索引。

```powershell
& $py "$work\diagnose_retrieval_threshold.py" "$work\corpus"
& $py "$work\threshold_answer_sensitivity.py" "$work\corpus"
# 完成原实验后，可选新增 JPEG；或用 --resume 继续中断上传
& $py "$work\upload_demo.py" "$work\corpus" --resume --include-jpg
```

真实 SSE 小样本并发与中途断连恢复（仅合成库；使用合成 DB fixture，本段环境只在当前 shell）：

```powershell
$env:AGENTCRAFT_BENCH_DB_USER='demo_test'
$env:AGENTCRAFT_BENCH_DB_PASSWORD='demo-isolated-db-fixture'
& $py "$work\benchmark_sse.py" --base http://127.0.0.1:13000 --java-url http://127.0.0.1:18081 --python-url http://127.0.0.1:18001 --mysql-port 33319 --redis-port 36380 --schema agentcraft_demo --expected-datadir "$work\mysql-data" --output "$work\sse-results.json" --concurrency 4 --confirm-isolated
```

确定性故障注入独立于真实 SSE 测试，必须明确启动额外测试 stub 18003 与额外 Java 18082；保留现有 RAG Java18081/Python18001，不切换生产或正常 demo 的 AI 服务。

```powershell
& "$script\start-fault-demo.ps1" -WorkDir $work -ConfirmIsolated
& $py "$work\test_sse_fault.py" after
# 所有 demo 和 fault 子进程均由 stop-demo.ps1 的身份校验统一停止。
```

故障测试枚举明确错误、提前 EOF、连接断裂、重复 end 与正常恢复；不会访问外部模型。正式环境不得运行此脚本。此可移植封装仅通过语法和安全路径检查，实际测试证据来自原隔离 harness。
