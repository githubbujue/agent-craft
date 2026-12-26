# SSE 并发与异常集成验收（独立环境限定）

脚本 benchmark_sse.py 只允许 127.0.0.1 的非正式端口及 demo/test/synthetic 命名库；同时校验 MySQL 实际端口、datadir、schema 和 Redis 实际端口。用精确随机用户名/手机号在已验证的独立库创建合成用户，不发送 SMS；登录必须使同一行旧明文迁移成 BCrypt，才继续请求；因此验证了 Vite 的实际 Java 代理目标。仅允许在已确认 Vite/Python/Java 全部属于同一隔离栈时运行。

PowerShell 示例（在 Git/项目 venv 之外设置合成数据库凭证，不能把值写入代码/日志）：

使用本包隔离合成凭据 demo_test / demo-isolated-db-fixture（勿使用正式账号）；主 README 有完整 PowerShell 命令。
Then run:

python benchmark_sse.py --base http://127.0.0.1:13000 --java-url http://127.0.0.1:18081 --python-url http://127.0.0.1:18001 --mysql-port 33319 --redis-port 36380 --schema agentcraft_demo --expected-datadir "<WORKDIR>\mysql-data" --output sse_results.json --concurrency 4 --confirm-isolated

测试 4 条并发正常流（不同会话、同一合成用户），每条只发简单问候，测开始到首 token 和完整 HTTP 流结束的 wall clock 时间、SSE route/token/end/saved、实际 assistant message 和 QA log 精确连接及内容哈希比对。随后一个断连和一次正常恢复。最后无 token / 畸形 JWT 的 HTTP 拒绝必须未产生任何持久化数据。默认约 6 个小型意图分类请求，不会访问知识库或外部联网搜索；如被错误路由则实际成本可能不同，以 trace 为准。估计 30–120 秒（服务响应慢则更长），超时与异常实际记录。

并发 p50/p95 仅为微型样本描述，p95 使用 nearest-rank，四个样本即最大值，不能宣称吞吐/性能 SLA。断连：收到首个 token 后关闭 HTTP，不等于服务立即取消；因此稳定观察窗内如有完整 assistant+QA 关联是正常 server-side completion，如无则只报告截至该观察点未持久化。断流时 never claim saved unless actual verified database rows; JSON不保存正文或认证凭据。可选 --disconnect-after routed 提前关闭。

**中途上游 error** 是不同的异常注入场景；本真实模型运行不伪造服务端错误。若要验证，使用独立确定性 Python mock HTTP 服务（另一端口），由隔离 Java 指向 mock /api/ask/stream，响应 text/event-stream：依次 routed、token，再 error 或截断关闭，确认 Java 不生成 saved、assistant/QA 不存在，随后 mock normal end 恢复。不要在现有 RAG 测试服务进行改配置或复用真实业务服务；本脚本保留真实断连/恢复/认证失败证据，不声称完成上游故障注入。

只有合成用户/会话/QA/轨迹/记忆被清理，校验精确缓存 key。若清理中断，旁边的 .cleanup-scope.json 保留仅本次合成账号与会话范围，无密码或 JWT；独立 DB 实例仍需按既定流程安全销毁。脚本不会自行关闭任何服务。
