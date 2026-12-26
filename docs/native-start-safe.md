# Windows 非破坏性原生启动

适用于单机、已有本地 MySQL(3306) / Redis(6379)、Python FAISS 的 AgentCraft。脚本放在仓库根目录 `start-native-safe.ps1`。

```powershell
# 查看端口、进程归属、依赖监听和 JWT 文件是否就绪（不启动）
powershell -NoProfile -File .\start-native-safe.ps1 -Status
# 预演（追加本地环境配置校验，不启动）
powershell -NoProfile -File .\start-native-safe.ps1 -DryRun
# 确认后，仅启动未运行、端口空闲的 Java / Python / Vite
powershell -NoProfile -File .\start-native-safe.ps1
```

准备：Java（JAVA_HOME 或 PATH）、项目 Python venv、Node（PATH）、预先构建的 target/ai-knowledge-system-0.0.1-SNAPSHOT.jar 及 frontend/node_modules/vite/bin/vite.js。可用 -JavaExe、-PythonExe、-NodeExe 指定本机可执行文件绝对路径；-ProjectRoot 可指定项目根目录。脚本不会安装、下载、编译、创建数据库、启动 MySQL 或 Redis。启动 Java 显式禁用 SQL 初始化与 schema auto-upgrade，Python 启动禁止 HuggingFace 在线模型下载。已有服务不重启；端口被无法确认的程序占用时直接拒绝操作。若需要检查已有 Python/Vite 的工作目录，脚本可使用本机 PATH 的 Python 已有 psutil 包；缺少该可选能力时无法证明归属的进程一律按未核实处理，不会结束进程。

JWT：使用现有 .secrets/jwt-secret.local 本机受限文件（43–256 个 URL-safe 字符且至少 12 个不同字符），脚本仅私下验证格式和 ACL，不显示内容或摘要。为避免不一致，此 native profile 拒绝继承 JWT_SECRET / JWT_SECRET_FILE 覆盖。需要轮换时应在授权维护窗口另行协调同步重启 Java/Python，而非强制停服务。本脚本不改密钥。也拒绝非本地依赖/外部 Spring 配置覆盖，Python 必须配置本地 FAISS；MySQL/Redis 检查只是监听存在，并非数据库认证或完整健康检查。

访问：http://127.0.0.1:3000/login，管理员 /admin/login。新启动进程隐藏运行，stdout/stderr 写项目 logs/native-*.log/err.log（不覆盖已有日志；本地日志可能包含业务内容，不应分享）。如果有启动失败，查看对应日志，脚本不会自动杀进程或回滚已启动的服务；检查后单独处理。不要使用旧 start-all.ps1 作日常重启，因为其强制结束 Redis 与端口持有进程。

本机已实际完成 -Status 与 -DryRun，只读识别 Java、Python、前端已运行；MySQL/Redis监听、JWT权限与格式、运行时制品、配置通过。注入仅命令作用域的合成错误JWT覆盖后 DryRun 拒绝，未启动或停止任何生产服务。此次未实测启动分支，需在明确授权的空闲维护窗口验证。
