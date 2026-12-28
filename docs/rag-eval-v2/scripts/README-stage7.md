# 阶段7 P0 检查点（未批准费用前禁止实际 provider）

冻结语料版本 rag-eval-v2 所有资料全部合成。第6阶段来源、实测与配置未变。本检查点仅完成数据与离线评测；真实向量/生成尚未开始。

## 安全复现与恢复
- 无付费复验：只准备全新 Temp 隔离工作区；使用 prepare-stage7.ps1 -ProjectRoot <repo> -WorkDir <new absolute Temp/AgentCraft-stage7-...> -CorpusDir <rag-eval-v2>。无需启动服务即可运行 offline_preflight.py --work <work> --corpus <rag-eval-v2> --output <work/new-result.json> [--tesseract <local exe>]。socket被显式禁用。原23文件/27块规模已实测。
- retrieval_ablation.py plan：已生成冻结的48 dev/24 heldout计划和真实改写24/12计划；单独 sealed files，不在DEV运行时读取留出答案。paired_rag_eval.py plan：各臂12开发/12留出。计划哈希绑定原benchmark_questions.json。
- **任何真实调用：必须先获得精确付费额度批准，再由操作者使用 prepare_stage7_budget.py 初始化仅该Temp的预算/计数账本，确认守卫已安装且严格拒绝超额，并用 start-stage7.ps1 启动（绝不能使用原未加门禁的 start-demo.ps1）。** 将 launch_demo_python.py、run_demo_uvicorn.py、restart-stage7-python.ps1 放在Temp工作目录。明确指定现有 JavaExe/NodeExe 绝对路径、MySQL/Redis exe，确认五隔离端口；共享同一预算文件/ledger，不得重置。守卫已通过真实安装SDK的离线mock测试；不是已验证实际计费/生产能力。若守卫失败必须停止。不得使用正式服务/真实资料。
- 真实上传仅以 stage7_upload.py --confirm-isolated --max-docs 23 在授权后调用，不自动重试；必须核对每文档 SQL/FAISS，完成后对实际索引和结果做SHA封存。真实检索脚本由 guarded_run.py 包装后执行；先DEV选择候选并冻结再一次性holdout。
- experimental/p0-policy.patch 是未应用的候选功能：可配阈值/topK和严格知识证据模式，默认仍旧行为。仅用于隔离实验，先验证 before/after hash，使用授权预算保护；实际对照前勿选择正式参数。320项完整Python离线回归通过（含31项新策略用例）。守卫对llm.py的试验限额改动必须在候选补丁之后重新核对且保留同一限额/ledger。
- 终止：stop-stage7.ps1 只核实并停止已登记的隔离端口、Redis目录支持Windows/Cygwin匹配；-PurgeData 只清理显式固定子目录，不删除整个work或node_modules junction。历史 checkpoint 环境已完全清理，重新配新目录。

当前没有放行真实模型调用。不得将离线BM25当作实际向量召回或回答正确率。
