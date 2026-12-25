"""Shared authentication for private Java-to-Python HTTP endpoints."""
import hmac
import logging
from typing import Optional
from fastapi import Header, HTTPException
from core.internal_token import get_internal_token

logger = logging.getLogger(__name__)


def require_internal_token(
    x_internal_token: Optional[str] = Header(None, alias="X-Internal-Token"),
) -> None:
    """Fail closed before a private endpoint starts work; never log credentials."""
    expected = get_internal_token()
    if not expected:
        logger.error("[Internal] Internal token unavailable; rejecting private API request")
        raise HTTPException(status_code=503, detail="服务端未配置 INTERNAL_TOKEN")
    # Compare bytes, including malformed/non-ASCII input, rather than raising TypeError.
    if not x_internal_token or not hmac.compare_digest(
        x_internal_token.encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="内部 token 无效")
