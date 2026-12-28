"""MySQL conversation ownership/existence is authoritative for Redis history.

The Java writer/deleter and this guard lock the same conversation row. Keep
transactions short: Redis access or preference upsert only, never model calls.
If MySQL is unavailable, conversation memory is skipped rather than using a
potentially stale Redis key.
"""
from contextlib import contextmanager
import logging

logger = logging.getLogger(__name__)


def canonical_id(value):
    if isinstance(value, bool):
        return None
    text = str(value) if value is not None else ""
    if not text.isascii() or not text.isdecimal() or len(text) > 19:
        return None
    number = int(text)
    return str(number) if 0 < number <= 9223372036854775807 else None


@contextmanager
def locked_conversation(conversation_id, user_id, require_nonprivate=False):
    cid, uid = canonical_id(conversation_id), canonical_id(user_id)
    if not cid or not uid:
        yield None
        return
    conn = None
    cursor = None
    try:
        from core.mysql_client import UserMemoryClient
        conn = UserMemoryClient.get_pool().get_connection()
        conn.start_transaction(isolation_level="READ COMMITTED")
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id FROM conversation WHERE id = %s AND user_id = %s"
            + (" AND private_context=FALSE" if require_nonprivate else "") + " FOR UPDATE",
            (int(cid), int(uid)),
        )
        active = cursor.fetchone() is not None
        cursor.close()
        cursor = None
    except Exception as exc:
        # A cache cannot prove ownership or existence; fail closed.
        logger.warning("Conversation lifecycle check unavailable: %s", type(exc).__name__)
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
        yield None
        return
    try:
        yield conn if active else None
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
