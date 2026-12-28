# Stage7 retrieval-only paired ablation

No provider call on plan/freeze/unit tests. Run requires explicit --allow-provider-calls; only use on approved synthetic isolate. Outputs never overwrite. No production code changes.

## Isolate seal

Absolute work directory directly under Windows TEMP, named AgentCraft-stage7-*. Copy current Python source without .env or production FAISS. Prepare isolated MySQL/Redis and upload corpus using actual UI/API; stop writer before sealing index. Expected files:
- python-service/
- mysql-data/
- faiss/index.faiss and faiss/index.pkl
- stage7-upload-results.json (array of verified parsed_indexed/COMPLETED rows, file basename, doc_id, sql_chunks=vector_chunks, final vector_total; exact counts)
- stage7-isolation.json containing isolated:true, database:"agentcraft_demo", mysql_port:33319, redis_port:36380, db_user:"demo_test", uploads_sha256, index_sha256:{"index.faiss":"...","index.pkl":"..."}. Include corpus_sha256 / chunk_config / model version from actual ingest manifest as additional fields; entire marker is bound by digest. Verify that marker describes ONLY synthetic data. FAISS pickle loading is allowed only after matching seal hashes; never use external untrusted pickle.

Set STAGE7_ISOLATED_DB_PASSWORD in process only, plus required explicitly authorized provider variables inherited from secure source. No secrets passed as arguments or written by this script. Exact DB datadir/schema/port and Redis port checked before importing Python project. Search, faithfulness, Milvus disabled. If guard fails, correct isolate rather than suppress checks.

## Commands

Use Python system for plan/freeze, actual project venv for run (script absolute path):
  python retrieval_ablation.py plan --dataset <combined benchmark_questions.json> --out <new plan.json>
  python retrieval_ablation.py run --dataset <dataset> --plan <plan.json> --work <sealed temp isolate> --out <new dev-results.json> --split dev --allow-provider-calls
  python retrieval_ablation.py freeze --plan <plan.json> --dev-results <dev-results.json> --out <frozen.json>
  python retrieval_ablation.py run --dataset <dataset> --plan <plan.json> --work <same isolate> --out <new heldout-results.json> --split heldout --frozen <frozen.json> --allow-provider-calls

Optional freeze --choose <candidate JSON> with query_mode,method,threshold,top_k as exact DEV config. Oracle not deployable; actual rewrite selection requires paired subset and honest coverage. The heldout-used lock prevents a second invocation. If startup fails before any provider call, report failure, verify no calls, and seek approval before clearing lock. Never tune with heldout results.

Plan selects by IDs/category/group/split only, writes separate sealed dev and heldout copies, and checks dev/heldout group disjointness; defaults all dev48/heldout24, actual rewrite subset24/12 category/group deterministic; legacy24 excluded. Reduce caps on plan if budget requires, before viewing labels. Quantified worst case 72 direct +72 oracle +36 rewritten embeddings =180 distinct query-embedding calls, 36 fixed rewrites; exact duplicate queries reuse cached embeddings; actual fewer when oracle matches raw, rewritten same, repeated question. No extra calls for grid or parity. No generation or external search.

Production _faiss_cosine_search used to get exact raw normalized cosine scores and ranking once per unique query, embedding cache in memory per split. Production API parity at direct .45,k5 per split. Production direct candidate K and enhanced candidate 3*K (9/15/30), threshold .35/.40/.45, output K3/5/10 chunks. Doc-level scoring deduplicates rank. Direct/no rerank, SimpleReranker real characteristic Jaccard+coverage, and zero-call BM25/RRF lexical diagnostic. Simple is not cross encoder. Oracle standalone label is only upper-bound diagnostic; actual rewrite called once with actual question and historical context. On heldout only baseline/frozen selected config and preregistered oracle/actual rewrite diagnostics at frozen threshold/k are emitted. If frozen config actual_rewrite, compare only shared rewrite subset for fairness.

Scores, ranked files/doc_id/chunk_index, vector candidate vs method candidate and final metrics, rewrite status, timing included. Raw latency cached embedding+cosine time is repeated measurement across variants, not independent latency samples; rerank times separate. Literal evidence match only when record has file/source/filename and excerpt/quote/text/span fields; otherwise null. No-answer any retrieved doc counted separately as negative-evidence false positive; cannot infer generated-answer correctness. No token usage or production quality claims. Stage6 results remain untouched.
