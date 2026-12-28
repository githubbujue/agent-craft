# Stage 7 isolated provider guard (offline evidence; not live-verified)
Do not start services or send provider requests without explicit approval of the paid request budget. These files are staged only; the production repository/credentials have not been modified. Keep every arm, Python process and retrieval-only job in the **same exact isolated Temp workspace and same SQLite ledger**; recreating the marker or ledger would reset the accounting and is not permitted.

## Limits/installation
The accepted maxima are 550 DeepSeek HTTP attempts (request JSON UTF-8 bytes <=16000, max_tokens <=1200, model deepseek-flash, thinking disabled, no tool/function calls) and 400 DashScope embedding HTTP attempts (text-embedding-v1, sum of text UTF-8 bytes <=3000/request). Choose **lower positive request limits if approval requires**. This is an attempted-request/size bound, not a monetary guarantee or billed-token measurement. Do not exceed an approved monetary cap: independently derive a conservative cost ceiling from current prices before setting request bounds. A failed connection/request still consumes its slot.

After approval only:
```
python prepare_stage7_budget.py WORK --deepseek N --dashscope N
```
It confirms the existing isolated demo marker, copies the wrapper/guard, patches only copied WORK/python-service/core/llm.py with max_tokens=1200 and max_retries=0, and writes a policy marker once. A safe isolated launcher must pass model credentials in its existing private in-process environment; no credentials go into arguments, files, ledger, or logs from the guard. Existing production is not touched.
Replace the isolated Uvicorn subprocess invocation with:
```
python WORK/guarded_run.py --work WORK --module uvicorn -- main:app --host 127.0.0.1 --port 18001
```
For retrieval-only scripts, copy the script into WORK and invoke:
```
python WORK/guarded_run.py --work WORK --script WORK/retrieval_ablation.py -- ORIGINAL_ARGUMENTS
```
The explicit wrapper must execute before model imports. The module retains the ledger path even if retrieval script clears process environment; do not invoke the scripts directly or use implicitly ignored sitecustomize errors.

The shared ledger is WORK/stage7-provider-attempts.sqlite3; policy stored once and validated against marker on subsequent processes. Atomic SQLite BEGIN IMMEDIATE precedes outgoing transport. Inspect only aggregate provider attempts/input-byte sums/output caps/status. No raw prompts, texts, auth headers, API keys, or token hashes are written by this guard. Usage remains unobserved. Installed DashScope uses synchronous requests and may retry dropped pooled connections; each attempt reenters guarded adapter and urllib3 hidden retries disabled. Installed OpenAI actually uses httpx2 (not httpx); both HTTPX client families instrument sync/async single-request and disable connection retries in their constructors. Installed LangChain emits max_completion_tokens: guard translates to DeepSeek max_tokens in actual request after validating its cap. Unknown hosts/path/method/models/JSON and unknown alternate aiohttp external calls are denied; local demo HTTP allowed only exact loopback ports. Embedding batches split by total UTF-8 bytes (preserving chunk order; single oversize chunk rejected, never clipped); LangChain retry attempts limited to 1.

Scope is app HTTP transport instrumentation, not OS-level network sandbox. Test-only socket-deny is not installed in live wrapper; if isolation source/SDK version/transport changes, stop and re-audit. App-side debug logging must stay off; inspect installed SDK logging configuration before approved use. No live metering validation yet. Do not use this as a substitute for operator authorization.

## Offline evidence and disclosed unsuccessful attempt
- Four unit tests pass: caps/hosts/model/body, ordered embedding batch split, concurrent SQLite reserve+immutable limits, mocked sync/async HTTPX and requests transport with denied unknown destination plus failure counted. Socket connect/DNS functions are forbidden before imports; Windows asyncio internal self-pipe socketpair only is permitted for unit loop construction.
- Installed LangChain/OpenAI/DashScope SDK offline integration test passes: actual SDK marshals one DeepSeek request through httpx2 and two DashScope requests after byte split; underlying responses synthetic, no external I/O; socket-connect/DNS deny before imports. This verifies the actual installed SDK route and normalization, not a live call.
- Before identifying installed OpenAI's httpx2 import, a synthetic-only invalid-key test unexpectedly escaped the initial httpx mock and received HTTP401 (unsuccessful, no real key or business data; no successful paid generation). Immediately stopped, informed parent, inspected installed source, corrected guard, and re-ran only with explicit socket/DNS denial before SDK imports. This is why live metering remains not verified and no further provider traffic is authorized.
