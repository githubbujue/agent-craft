# Stage7 协调加载与回滚验收

## 部署状态

以 Stage6 源基线 7211d7543ff8c6d0128b44ee431bf3b375ba4e85 为原始版本。经用户授权已部署 Stage7。生产协调加载之前，验证原19源码、20个新路径不存在、源包39路径逐一SHA256以及原JAR和已测新JAR。原始/新增源码哈希见 stage7-final-source-manifest.json；测试服务源和部署版本一致，实际计费试验的专用预算限制并未写入正常运行源码。

本机保留的源码包、补丁和编译产物可按SHA256校验；为避免重复与包含仅本地工具路径，不将ZIP、patch、JAR和回滚备份纳入Git。
- stage7-source-bundle.zip：7168be59f4a978a1f5bb7b27db2b1bf5ce4f776ffbb9b9a4969d27ea34a608c0
- stage7-source.patch：479c3808fe018bdeffd3581046b25e79dd74c3e3b2d6d51ea2fa675fd206e927
- 已验收新JAR：359ed7d0c35d5a753a4836d1b1ecfb5f7205e8fc4545feb3c0e943e0b92f9abc
- 原Stage6 JAR：fa903a0080c187f9a0e24ee17ca2b3a6491a40f96628dc2bb85decc4ea88d795

部署过程：验证设备、源基线、回滚材料及native launcher dry-run；连续三次检查后端无活动TCP请求；依次向核验过的 Vite、Java、Python 各自控制台发送Ctrl+C并确认退出；原MySQL/Redis未停止。一次性应用并逐哈希验证39个路径及新JAR，以 start-native-safe.ps1（不使用旧强制停止脚本）启动。无数据库schema变更、JWT密钥变更、向量重建、真实账户修改、正式库上传或额外模型请求。

## 正式入口验收

- 原普通与管理员登录页HTTP200；Java→Python真实内网鉴权健康200。
- Python缺内部token的健康及流式端点均401。经前端代理，普通SSE、管理SSE及知识库上传未授权403。
- localhost / 127.0.0.1浏览器Origin允许；外部Origin Vite无允许头、Java直接403，浏览器不能跨源访问。
- Vite实际返回新的知识库JS模块及CSV选择器/前端校验代码；CSV/畸形CSV/DOCX/PDF扫描、普通用户角色守卫及实际问答的真实数据面测试此前在独立合成环境完成。此次正式验收未上传和调用任何模型，避免改变用户共享库或增加费用。
- RAG默认仍为0.45/K5/legacy，L3 verified与kb_only可选，角色守卫默认强制。生产既有配置未改，扫描PDF无显式PDFTOPPM_PATH时明确失败；独立环境启用本地转换器的扫描OCR已经实测。支持CSV、TXT、MD、PDF文本、DOCX及PNG/JPG OCR；XLSX/PPTX尚不支持。
- 原MySQL/Redis监听保持；一般无需重登。没有正式生产真实对话/资料被用作测试。

## 将来重新部署/回滚

1. 从已提交源码，在独立构建区执行Python回归、Maven离线构建和前端build，验证依赖和产物。核验39路径见 verify_stage7_bundle.py（本地部署精确哈希，Git正常换行可能改变文本文件字节，文本等价须单独审核；二进制数据与fixture要求字节精确）。
2. 经用户授权及无活动请求窗口，保存原SRC/JAR的可验证备份，再协调优雅停止Vite、Java、Python。保留MySQL/Redis、.env、.secrets与全局知识库；不要调用强杀脚本或执行数据库迁移。
3. 一次性加载完整版本并使用 start-native-safe.ps1，禁止前端HMR在后端旧版运行中提前暴露新上传契约。再次测试登录、Origin、权限、内网鉴权和新UI。
4. 如失败，只在当前文件哈希匹配时恢复原19源码及原JAR，仅移除明确的20个新增路径，保留其它编辑/用户文件，重新安全启动旧服务。不要git reset/stash、删除业务数据或将密钥写入日志。

## 已知边界

最终独立Python385/385通过；Java142通过、6项基础设施集成测试在该次构建跳过（实际独立MySQL/Redis/FAISS/API已接通）；Node9/9、Vite build通过；没有Docker实际运行或生产并发压测。P0召回提升伴随引用精确率降低，P1更严谨也可能降低完整答案率，因此默认保守。个人论文知识库尚为下一阶段路线，不混入企业共享库。
