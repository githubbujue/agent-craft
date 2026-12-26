"""JWT 校验（HS256），与 Java 侧 `JwtUtil` 共用同一把 secret。

为什么手写而不引 PyJWT：本项目 requirements 是 pip freeze 全量快照，
为一个 30 行的校验逻辑加依赖不划算；HS256 就是 HMAC-SHA256，标准库即可。
Java 侧 `Keys.hmacShaKeyFor(secret.getBytes())` 用的正是 secret 的 UTF-8 字节。
"""
import base64
import hashlib
import hmac
import json
import logging
import math
import re
import time
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

from core.jwt_secret import get_jwt_secret


def _get_secret() -> str:
    return get_jwt_secret()


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def decode_jwt(token: str, secret: Optional[str] = None) -> Dict[str, Any]:
    """校验 HS256 签名与过期时间，返回 claims；任何问题都抛 ValueError。"""
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("token 格式非法")

    header_seg, payload_seg, signature_seg = parts
    signing_input = f"{header_seg}.{payload_seg}".encode()
    expected = hmac.new(
        (secret if secret is not None else _get_secret()).encode(), signing_input, hashlib.sha256
    ).digest()
    try:
        actual = _b64url_decode(signature_seg)
    except Exception:
        raise ValueError("token 签名非法")

    # 定长比较，避免时序侧信道
    if not hmac.compare_digest(expected, actual):
        raise ValueError("token 签名校验失败")

    try:
        header = json.loads(_b64url_decode(header_seg))
        claims = json.loads(_b64url_decode(payload_seg))
    except Exception:
        raise ValueError("token 内容非法")

    if header.get("alg") != "HS256":
        raise ValueError(f"不支持的签名算法: {header.get('alg')}")

    exp = claims.get("exp")
    if exp is not None and float(exp) < time.time():
        raise ValueError("token 已过期")

    return claims


def is_admin(claims: Dict[str, Any]) -> bool:
    return str(claims.get("role") or "").strip().lower() == "admin"


def caller_id(claims: Dict[str, Any]) -> str:
    """Java 侧把用户 ID 放在 `userId` claim 里（不是标准 sub，sub 是用户名）。"""
    return str(claims.get("userId") or "")

def credential_stamp(role: str, user_id: int, stored_password: str, secret: Optional[str] = None) -> str:
    message = ("agentcraft:credential-stamp:v1\x00" + role + "\x00" +
               str(user_id) + "\x00" + stored_password).encode("utf-8")
    return hmac.new((secret if secret is not None else _get_secret()).encode("utf-8"), message, hashlib.sha256).hexdigest()


def _lookup_stored_password(role: str, user_id: int) -> Optional[str]:
    """Short-lived DB connection; never log/return credentials outside this verifier."""
    from contextlib import closing
    import mysql.connector
    from core.config import config

    sql = {
        "ADMIN": "SELECT password FROM admin WHERE id = %s",
        "USER": "SELECT password FROM `user` WHERE id = %s AND status = 1",
    }[role]
    with closing(mysql.connector.connect(
        host=config.DB_HOST, port=int(config.DB_PORT), database=config.DB_NAME,
        user=config.DB_USER, password=config.DB_PASSWORD,
        charset="utf8mb4", connection_timeout=5,
    )) as conn:
        with closing(conn.cursor()) as cursor:
            cursor.execute(sql, (user_id,))
            row = cursor.fetchone()
            return row[0] if row else None


def verify_access_credentials(token: str) -> Dict[str, Any]:
    """Validate signed claims and the current account credential, failing closed."""
    try:
        secret = _get_secret()
        claims = decode_jwt(token, secret=secret)
        role = claims.get("role")
        uid = claims.get("userId")
        expiry = claims.get("exp")
        stamp = claims.get("credentialStamp")
        if (role not in ("ADMIN", "USER") or type(uid) is not int
                or not 0 < uid < 2**63 or claims.get("sub") != str(uid)
                or claims.get("tokenType") != "access"
                or type(expiry) not in (int, float) or not math.isfinite(expiry)
                or expiry <= time.time() or not isinstance(stamp, str)
                or re.fullmatch(r"[0-9a-f]{64}", stamp) is None):
            raise ValueError("invalid access claims")
        stored_password = _lookup_stored_password(role, uid)
        if not isinstance(stored_password, str) or not stored_password:
            raise ValueError("invalid account")
        expected = credential_stamp(role, uid, stored_password, secret=secret)
        if not hmac.compare_digest(expected, stamp):
            raise ValueError("stale credential")
        return claims
    except Exception:
        # Never pass DB driver details or token contents to a caller or logger.
        raise ValueError("invalid access credential") from None
