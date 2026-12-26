"""Shared startup-only JWT signing secret, matching Java JwtSecretSource."""
import os
import re
from pathlib import Path
from typing import Mapping, Optional

_ACTIVE_SECRET: Optional[str] = None


def _validate(value: Optional[str]) -> str:
    if (not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9_-]{43,256}", value) is None
            or len(set(value)) < 12):
        raise RuntimeError("JWT secret must be 43-256 URL-safe characters with sufficient variety")
    return value


def resolve_jwt_secret(environment: Mapping[str, str], project_root: Path) -> str:
    if "JWT_SECRET" in environment:
        return _validate(environment["JWT_SECRET"])
    if "JWT_SECRET_FILE" in environment:
        try:
            path = Path(environment["JWT_SECRET_FILE"])
            if not path.is_absolute():
                raise ValueError("relative")
        except (TypeError, ValueError, OSError):
            raise RuntimeError("JWT_SECRET_FILE must be an absolute path") from None
    else:
        path = project_root / ".secrets" / "jwt-secret.local"
    try:
        if not path.is_file() or path.stat().st_size > 258:
            raise RuntimeError("JWT secret file missing or invalid; configure the shared secret")
        value = path.read_bytes().decode("ascii")
    except (OSError, UnicodeError):
        raise RuntimeError("JWT secret file unavailable; configure the shared secret") from None
    if value.endswith("\r\n"):
        value = value[:-2]
    elif value.endswith("\n"):
        value = value[:-1]
    return _validate(value)


def initialize_jwt_secret() -> None:
    """Freeze the signing key once, before Python-only .env loading/model imports."""
    global _ACTIVE_SECRET
    if _ACTIVE_SECRET is None:
        _ACTIVE_SECRET = resolve_jwt_secret(os.environ, Path(__file__).resolve().parents[2])


def get_jwt_secret() -> str:
    # Production initializes explicitly; tests use synthetic environment/file fixtures.
    if _ACTIVE_SECRET is not None:
        return _ACTIVE_SECRET
    return resolve_jwt_secret(os.environ, Path(__file__).resolve().parents[2])
