"""内部调用 token 的读取（与 Java 侧共用同一个密钥文件）。

设计要点（与 Java 的 FileInternalTokenSource 对称）：

- **只有 Java 生成，Python 只读**。两边都能写，并发启动时会各自生成一个值，
  反而制造不一致。
- 每次读取小密钥文件：原子替换后立即生效，不依赖文件时间戳精度。
- 优先级：显式环境变量 `INTERNAL_TOKEN` > 密钥文件 > 空串。
  保留环境变量优先是为了容器部署（只读根文件系统、token 由 Secret 注入），
  代价是"两处都能配"，所以显式配置时打一条 WARN，避免有人改了文件却不生效还找不到原因。
"""
import logging
import os
from pathlib import Path

from core.config import config

logger = logging.getLogger(__name__)

# 项目根 /.secrets/internal-token
# 本文件位于 python-service/core/，向上三级才是项目根（core -> python-service -> 根）
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_configured_file = os.getenv("INTERNAL_TOKEN_FILE", "").strip()
TOKEN_FILE = Path(_configured_file) if _configured_file else PROJECT_ROOT / ".secrets" / "internal-token"
if not TOKEN_FILE.is_absolute():
    TOKEN_FILE = PROJECT_ROOT / TOKEN_FILE
_warned_explicit = False


def _read_token_file() -> str:
    """读密钥文件；缺失或不可读返回空串（调用方据此返回 503）"""
    try:
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeError):
        logger.warning("[InternalToken] 无法读取内部密钥文件: %s", TOKEN_FILE)
        return ""


def get_internal_token() -> str:
    """当前应使用的内部调用 token；取不到返回空串"""
    global _warned_explicit
    explicit = (getattr(config, "INTERNAL_TOKEN", "") or "").strip()
    if explicit:
        if not _warned_explicit:
            _warned_explicit = True
            logger.warning(
                "[InternalToken] 检测到显式 INTERNAL_TOKEN 环境变量，将优先使用它并忽略密钥文件 "
                f"{TOKEN_FILE}。请确保 Java 侧配置了同一个值，否则内部接口一律 401"
            )
        return explicit
    return _read_token_file()


def token_file_path() -> Path:
    """供测试与运维排查使用"""
    return TOKEN_FILE


def reset_cache() -> None:
    """兼容已有测试辅助接口；现在每次读取，无需清除缓存。"""
    pass
