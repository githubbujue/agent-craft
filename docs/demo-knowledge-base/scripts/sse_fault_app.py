from pathlib import Path
import asyncio,json,hmac
from fastapi import FastAPI,Request,HTTPException
from fastapi.responses import StreamingResponse
app=FastAPI()
token=(Path(__file__).resolve().parent/".secrets/internal-token").read_text(encoding="ascii").strip()
def auth(request):
    if not hmac.compare_digest(request.headers.get("X-Internal-Token",""),token):
        raise HTTPException(401,"unauthorized")
def line(e):return "data: "+json.dumps(e,ensure_ascii=False)+"\n\n"
@app.get("/api/health")
def health(request:Request):
    auth(request);return {"status":"healthy"}
@app.post("/api/summary")
def summary(request:Request):
    auth(request);return {"title":"Synthetic fault test"}
@app.post("/api/ask/stream")
async def stream(request:Request):
    auth(request);payload=await request.json();q=payload.get("question","")
    async def generate():
        yield line({"type":"routed","task_type":"knowledge_qa"})
        yield line({"type":"token","content":"synthetic partial"})
        await asyncio.sleep(.12)
        if "EXPLICIT" in q:
            yield line({"type":"error","content":"synthetic upstream error"})
            return
        if "EOF" in q:return
        if "BROKEN" in q:raise RuntimeError("synthetic controlled transport abort")
        if "DUPLICATE" in q:
            yield line({"type":"end","content":"synthetic complete"})
            yield line({"type":"end","content":"synthetic duplicate"})
            return
        yield line({"type":"token","content":" complete"})
        yield line({"type":"end","content":"synthetic partial complete"})
    return StreamingResponse(generate(),media_type="text/event-stream")
