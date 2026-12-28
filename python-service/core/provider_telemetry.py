"""Metadata-only provider telemetry. Logical SDK calls are not HTTP/billed attempts."""
import re
import time
import threading
from collections import defaultdict
from langchain_core.callbacks import BaseCallbackHandler

_lock=threading.Lock()
_runs={}
_FIELDS=("input_tokens","output_tokens","total_tokens")
_MAX_RUNS=2048

def _current_run():
    try:
        from core.run_context import get_run_id
        return get_run_id()
    except Exception:return None

def label(value):
    # Keep only known public model families, not arbitrary user config or secret-like labels.
    value=str(value or "")
    return value if re.fullmatch(r"(?:deepseek|qwen|kimi|text-embedding|gpt|claude|bge)[a-zA-Z0-9_.-]{0,63}",value) else "other"

def _number(value):
    return value if type(value) is int and 0<=value<=10**9 else None

def _ms(start):
    return round(max(0,(time.perf_counter()-start)*1000),3)

def _publish(run_id,kind,output,status="COMPLETED"):
    if not run_id:return
    try:
        from core.events import EventBus,Event
        EventBus().publish(Event(event_type=kind,run_id=run_id,data={"output":output,"status":status,"duration_ms":output.get("elapsed_ms")}))
    except Exception:
        # Never let a callback failure affect provider result, or log private metadata.
        pass

def begin_run(run_id):
    with _lock:
        if len(_runs)>=_MAX_RUNS:_runs.pop(next(iter(_runs)),None)
        _runs[run_id]=[]

def aggregate(rows):
    groups={}
    for row in rows:
        key=(row["provider"],row["model"],row["kind"])
        if key not in groups:
            groups[key]={"provider":key[0],"model":key[1],"kind":key[2],"sdk_logical_calls":0,"failed_calls":0,"observed_retry_callbacks":0,
                         "provider_http_attempts":None,"known_usage_subtotal":{k:0 for k in _FIELDS},"missing_usage_calls":{k:0 for k in _FIELDS}}
        g=groups[key];g["sdk_logical_calls"]+=1
        g["failed_calls"]+=row["status"]!="COMPLETED"
        g["observed_retry_callbacks"]+=row.get("observed_retry_callbacks",0)
        for k in _FIELDS:
            value=row.get("usage",{}).get(k)
            if value is None:g["missing_usage_calls"][k]+=1
            else:g["known_usage_subtotal"][k]+=value
    for g in groups.values():
        g["complete_usage_totals"]={k:(g["known_usage_subtotal"][k] if g["missing_usage_calls"][k]==0 else None) for k in _FIELDS}
    return list(groups.values())

def finish_run(run_id,route,stream,status,start,first_token_at=None,end_seen=False):
    try:
        with _lock:rows=_runs.pop(run_id,[])
        allowed={"knowledge_qa","chitchat","reasoning","admin_copilot","knowledge_inspection","unknown","stream"}
        route=route if route in allowed else "unknown"
        out={"route":route,"stream":bool(stream),"status":status,"elapsed_ms":_ms(start),
             "ttft_ms":round((first_token_at-start)*1000,3) if first_token_at is not None else None,
             "stream_complete":bool(end_seen and status=="COMPLETED") if stream else None,
             "provider_calls_scope":"observed during this Python QA run; no separate title/summary/embed jobs or hidden HTTP retries",
             "provider_groups":aggregate(rows),"observed_sdk_calls":len(rows)}
        _publish(run_id,"run_metrics",out,status)
    except Exception:pass

def _record(run_id,row):
    if not run_id:return
    with _lock:
        if run_id in _runs:_runs[run_id].append(row)
    _publish(run_id,"provider_call",row,row["status"])

def _usage_from_result(result):
    """Prefer raw SDK llm_output; normalized usage only as final message fallback."""
    if result is not None:
        raw=getattr(result,"llm_output",None)
        raw=raw.get("token_usage") if isinstance(raw,dict) else None
        if isinstance(raw,dict) and any(k in raw for k in ("prompt_tokens","completion_tokens","total_tokens")):
            usage={k:_number(raw.get(src)) for k,src in zip(_FIELDS,("prompt_tokens","completion_tokens","total_tokens"))}
            return usage,"sdk_token_usage"
        generations=getattr(result,"generations",None) or []
        messages=[getattr(g,"message",None) for group in generations for g in group]
        if len(messages)==1:
            data=getattr(messages[0],"usage_metadata",None)
            if isinstance(data,dict):
                usage={k:_number(data.get(k)) for k in _FIELDS}
                # LangChain normalizes provider usage; it may fill missing fields with zero.
                # Preserve zero only where nonempty internally consistent metadata supports it.
                if all(v is not None for v in usage.values()) and usage["total_tokens"]>0 and usage["total_tokens"]==usage["input_tokens"]+usage["output_tokens"]:
                    return usage,"sdk_normalized_usage_metadata"
    return dict.fromkeys(_FIELDS),"unavailable"

class ProviderCallHandler(BaseCallbackHandler):
    run_inline=True
    def __init__(self,provider,model):
        self.provider=provider if provider in ("deepseek","bailian","compatible") else "other"
        self.model=label(model)
        self.active={};self.lock=threading.Lock()

    def on_chat_model_start(self,serialized,messages,*,run_id,**kwargs):
        owner=_current_run()
        if not owner:return
        with self.lock:
            if len(self.active)>=4096:self.active.pop(next(iter(self.active)),None)
            self.active[run_id]={"owner":owner,"start":time.perf_counter(),"first":None,"retries":0}

    def on_llm_new_token(self,token,*,run_id,**kwargs):
        if not isinstance(token,str) or not token.strip():return
        with self.lock:
            state=self.active.get(run_id)
            if state and state["first"] is None:state["first"]=_ms(state["start"])

    def on_retry(self,retry_state,*,run_id,**kwargs):
        with self.lock:
            state=self.active.get(run_id)
            if state:state["retries"]+=1

    def _finish(self,run_id,result,status,error_category=None):
        with self.lock:state=self.active.pop(run_id,None)
        if state is None:return
        try:usage,source=_usage_from_result(result)
        except Exception:usage,source=dict.fromkeys(_FIELDS),"unavailable"
        row={"provider":self.provider,"model":self.model,"kind":"generation","status":status,"elapsed_ms":_ms(state["start"]),
             "ttft_ms":state["first"],"usage":usage,"usage_source":source,"observed_retry_callbacks":state["retries"],
             "provider_http_attempts":None,"sdk_logical_calls":1,"cost_estimate":None,"error_category":error_category}
        _record(state["owner"],row)

    def on_llm_end(self,response,*,run_id,**kwargs):
        self._finish(run_id,response,"COMPLETED")
    def on_llm_error(self,error,*,run_id,**kwargs):
        name=type(error).__name__
        category=("timeout" if "Timeout" in name else "authentication" if "Authentication" in name or "Permission" in name else "rate_limit" if "RateLimit" in name else "transport" if "Connection" in name else "provider_error")
        self._finish(run_id,kwargs.get("response"),"FAILED",category)

class EmbeddingUsageClient:
    """Preserve original SDK responses and retry behavior; capture returned usage only."""
    def __init__(self,original,model):
        self.original=original;self.model=label(model)
    def call(self,*args,**kwargs):
        owner=_current_run()
        if not owner:return self.original.call(*args,**kwargs)
        start=time.perf_counter();status="FAILED";usage=dict.fromkeys(_FIELDS);source="unavailable"
        texts=kwargs.get("input")
        text_count=len(texts) if isinstance(texts,list) else (1 if isinstance(texts,str) else None)
        try:
            resp=self.original.call(*args,**kwargs)
            if getattr(resp,"status_code",None)==200:status="COMPLETED"
            data=getattr(resp,"usage",None)
            if isinstance(data,dict):
                usage["total_tokens"]=_number(data.get("total_tokens"))
                if usage["total_tokens"] is not None:source="sdk_embedding_usage"
            return resp
        finally:
            try:_record(owner,{"provider":"dashscope","model":self.model,"kind":"embedding","status":status,
                              "elapsed_ms":_ms(start),"ttft_ms":None,"usage":usage,"usage_source":source,
                              "observed_retry_callbacks":0,"provider_http_attempts":None,"sdk_logical_calls":1,
                              "embedding_text_count":text_count,"cost_estimate":None})
            except Exception:pass
