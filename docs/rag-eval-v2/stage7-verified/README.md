# Stage7 已验收证据包

本目录记录第七阶段最终真实隔离验收和无新增费用的正式上线验收。既有 rag-eval-v2 原始96题及manifest保持冻结不变，旧 checkpoint-status 是历史记录；结论以 stage7-report.md 为准。

- stage7-report.md：实际检索、配对问答、角色修复、L3/P2/P3真实验收与局限。
- results/：合成数据证据、人工评分、provider HTTP attempt安全元数据（不是账单），DEV/heldout检索网格gzip、20次真实配对问答及smoke。27个JSON的源文件绝对路径已脱敏为 <isolated-upload>/文件名，其余数据/源ID/计数保持原值；没有实际密钥、正式KB、真实用户记录、FAISS数据库或正式日志。
- plans/：本次5元预算实际预注册检索计划及固定配对计划。留出已一次性评估，不得再用同一留出集选型。
- release/：39路径SHA与只读校验器、协调部署/回滚计划。原本地ZIP和patch保留在本机且明确Git忽略，避免重复源码；提交中的源码就是本次部署版本。
- replay/：此次隔离脚本和预算门禁，机器专属路径改为显式环境变量/参数（AGENTCRAFT_PROJECT_ROOT、AGENTCRAFT_EVAL_ROOT、AGENTCRAFT_P3_FIXTURE_DIR、PDFTOPPM_PATH、TESSERACT_CMD，升级脚本StageDir/StopHelper/JavaExe/NodeExe）。按自身设备重新准备隔离环境；历史升级脚本依赖对应阶段本地build/manifest和核验过的停止助手，非开箱启动脚本。

P3真格式fixture位于仓库 python-service/tests/fixtures/p3/。正式服务已经协调加载新源码，入口 http://127.0.0.1:3000；未向正式全局知识库导入合成文档。

## 安全复验

本阶段付费实验已停止；不得删除、重置或重新创建原预算ledger再次消费。用户另行授权预算后，才能启动新的隔离模型实验。只读校验 release/verify_stage7_bundle.py 可核验已应用的39个源码路径（若保留本机ZIP可选同时校验）；不启动、修改任何服务。无计费的生产验收详见 release/deployment-plan.md。离线回归请在独立副本执行，禁止将测试fixture上传正式共享KB。实际服务商账单未核验。
