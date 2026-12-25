from typing import Dict, Any, List
import math
import re
import ipaddress
from urllib.parse import urlsplit

from tools.base import Tool, ToolSchema, SchemaProperty, ToolMetadata
from core.config import config


_DEEPSEEK_SEARCH_URL = "https://api.deepseek.com/v1/tools/search"
_MAX_DEEPSEEK_RESULTS = 10
_MAX_QUERY_CHARS = 300
_PRIVATE_MARKERS = (
    "公司内部", "内部资料", "内部文档", "内部系统", "保密", "机密", "客户名单",
    "个人隐私", "身份证", "手机号", "密码", "密钥",
)
_EXPLICIT_SEARCH = (
    "联网搜索", "联网查", "请联网", "上网搜索", "网上搜索", "网上查",
    "搜索互联网", "搜索网页", "搜索网络", "查找公开", "web search", "search the web",
    "search online", "look up online",
)
_NO_SEARCH = ("不要联网", "不联网", "禁止联网", "不用联网", "无需联网",
              "不要上网", "不要搜索网络", "do not search", "no web search", "offline only")


def explicit_web_search(question: str) -> bool:
    text = question.casefold()
    return not any(x in text for x in _NO_SEARCH) and any(x in text for x in _EXPLICIT_SEARCH)


def safe_public_query(question: str) -> bool:
    # Only the current bounded question may leave the app. Reject obvious
    # private/credential data instead of sending conversation or KB passages.
    text = question.strip()
    lower = text.casefold()
    if not text or len(text) > _MAX_QUERY_CHARS or any(x in lower for x in _NO_SEARCH):
        return False
    if any(x in lower for x in _PRIVATE_MARKERS):
        return False
    # Context-only pronouns are not useful standalone public queries; do not expand them with conversation data.
    if re.match(r"^(它|这个|那个|上面|之前|刚才)", text) and not explicit_web_search(text):
        return False
    return not bool(re.search(
        r"\bsk-[A-Za-z0-9_-]{12,}|\b(?:api[_-]?key|password|token|secret)\s*[:=]|"
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|"
        r"(?<!\d)1[3-9]\d{9}(?!\d)|(?<!\d)\d{17}[\dXx](?!\d)|"
        r"\b[A-Za-z]:[\\/]|(?:https?://)[^\s]*[?&](?:token|key|password)=",
        text, re.IGNORECASE,
    ))


def deepseek_search_mode() -> bool:
    return config.WEB_SEARCH_MODE == "tool" and config.WEB_SEARCH_PROVIDER == "deepseek"


class _SearchFailure(Exception):
    """Only a controlled code is carried; never a raw provider response."""


class WebSearchTool(Tool):
    """独立公开联网检索；保留 Tavily，并支持官方 DeepSeek Search。"""

    def __init__(self):
        input_schema = ToolSchema(
            properties={
                "query": SchemaProperty(type="string", description="搜索关键词", required=True),
                "top_k": SchemaProperty(type="number", description="返回结果数量",
                                        required=False, default=config.WEB_SEARCH_TOP_K),
            },
            type="object",
        )
        output_schema = ToolSchema(
            properties={
                "results": SchemaProperty(type="array", description="搜索结果列表(title / url / snippet / summary)", required=True),
                "count": SchemaProperty(type="number", description="返回条数", required=True),
            },
            type="object",
        )
        metadata = ToolMetadata(
            timeout_ms=config.WEB_SEARCH_TIMEOUT_MS,
            max_retries=0 if config.WEB_SEARCH_PROVIDER == "deepseek" else 1,
            permission="user",
            description="联网搜索互联网上的公开信息",
        )
        super().__init__(name="web_search", description="联网搜索互联网上的公开信息",
                         input_schema=input_schema, output_schema=output_schema, metadata=metadata)

    def unavailable_reason(self) -> str:
        if not config.WEB_SEARCH_ENABLED:
            return "web_search_disabled"
        if config.WEB_SEARCH_PROVIDER == "deepseek":
            if config.WEB_SEARCH_MODE != "tool":
                return "web_search_mode_off"
            if config.LLM_PROVIDER != "deepseek":
                return "deepseek_generation_provider_required"
            if not config.LLM_API_KEY:
                return "deepseek_key_missing"
        elif config.WEB_SEARCH_PROVIDER == "tavily":
            if not config.TAVILY_API_KEY:
                return "tavily_key_missing"
        else:
            return "unsupported_search_provider"
        return ""

    def is_available(self) -> bool:
        return not self.unavailable_reason()

    def execute(self, parameters: Dict[str, Any]) -> Dict[str, Any]:
        query = (parameters.get("query") or "").strip()
        provider = config.WEB_SEARCH_PROVIDER
        if not query:
            return {"results": [], "count": 0}
        reason = self.unavailable_reason()
        if reason:
            return {"results": [], "count": 0, "skipped": reason}
        top_k = max(1, int(parameters.get("top_k") or config.WEB_SEARCH_TOP_K))

        if provider == "deepseek":
            if not safe_public_query(query):
                return {"results": [], "count": 0, "skipped": "private_or_oversize_query"}
            top_k = min(top_k, _MAX_DEEPSEEK_RESULTS)
            try:
                raw = self._search_deepseek(query, top_k)
                results = self._normalize(raw, provider=provider, limit=top_k)
            except _SearchFailure as exc:
                # Return the controlled status: ToolRegistry must not make a
                # second billable retry on search errors.
                return {"results": [], "count": 0, "error": str(exc)}
        else:
            raw = self._search_tavily(query, top_k)
            results = self._normalize(raw, provider=provider, limit=top_k)
        return {"results": results, "count": len(results)}

    def _search_deepseek(self, query: str, top_k: int) -> List[dict]:
        """Official search: one POST, summaries only, no fetch or redirects."""
        import requests

        try:
            response = requests.post(
                _DEEPSEEK_SEARCH_URL,
                headers={"Authorization": "Bearer " + config.LLM_API_KEY,
                         "Content-Type": "application/json"},
                json={"query": query, "count": top_k, "need_content": False},
                timeout=max(0.1, config.WEB_SEARCH_TIMEOUT_MS / 1000.0),
                allow_redirects=False,
            )
        except requests.Timeout:
            raise _SearchFailure("search_timeout") from None
        except requests.RequestException:
            raise _SearchFailure("search_transport_error") from None
        if not 200 <= response.status_code < 300:
            raise _SearchFailure(f"search_http_{response.status_code}")
        try:
            payload = response.json()
        except (ValueError, TypeError):
            raise _SearchFailure("search_invalid_json") from None
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise _SearchFailure("search_invalid_response")
        return payload["results"]

    def _search_tavily(self, query: str, top_k: int) -> List[dict]:
        """Existing Tavily API behavior remains available."""
        import requests

        resp = requests.post(
            "https://api.tavily.com/search",
            json={"api_key": config.TAVILY_API_KEY, "query": query,
                  "max_results": top_k, "search_depth": "basic", "include_answer": False},
            timeout=config.WEB_SEARCH_TIMEOUT_MS / 1000.0,
        )
        resp.raise_for_status()
        return resp.json().get("results", []) or []

    @staticmethod
    def _plain(value, limit: int) -> str:
        return value.strip()[:limit] if isinstance(value, str) else ""

    @staticmethod
    def _safe_url(value) -> str:
        if not isinstance(value, str):
            return ""
        url = value.strip()
        if not url or len(url) > 2048 or any(c.isspace() or ord(c) < 32 for c in url):
            return ""
        try:
            parsed = urlsplit(url)
            if (parsed.scheme not in ("http", "https") or not parsed.hostname
                    or parsed.username is not None or parsed.password is not None):
                return ""
            if parsed.hostname.lower() == "localhost":
                return ""
            try:
                if not ipaddress.ip_address(parsed.hostname).is_global:
                    return ""
            except ValueError:
                pass
        except ValueError:
            return ""
        return url

    def _normalize(self, raw: List[dict], provider: str = "tavily", limit: int = 10) -> List[dict]:
        """Bound, validate and deduplicate traceable web source data."""
        if not isinstance(raw, list):
            return []
        out, seen = [], set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            url = self._safe_url(item.get("url"))
            if not url or url in seen:
                continue
            if provider == "deepseek":
                snippet = self._plain(item.get("snippet"), 600)
                summary = self._plain(item.get("summary"), 1800) or snippet
                raw_score = item.get("rerank_score")
            else:
                summary = self._plain(item.get("content"), 1800)
                snippet = summary[:600]
                raw_score = item.get("score")
            if not summary:
                continue
            score = None
            if not isinstance(raw_score, bool):
                try:
                    number = float(raw_score)
                    if math.isfinite(number):
                        score = min(1.0, max(0.0, number))
                except (TypeError, ValueError, OverflowError):
                    pass
            seen.add(url)
            out.append({
                "title": self._plain(item.get("title"), 240) or url,
                "url": url,
                "snippet": snippet or summary[:600],
                "summary": summary,
                "score": score,
            })
            if len(out) >= limit:
                break
        return out
