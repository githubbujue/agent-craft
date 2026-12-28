from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from fastapi import HTTPException
from mysql.connector import Error as MySQLError
from core.conversation_lifecycle import canonical_id
from core.mysql_client import UserMemoryClient

DEFAULT_KB_ID = 1
MAX_LIBRARIES = 5
MAX_AUTO_LIBRARIES = 32

@dataclass(frozen=True)
class Library:
    id: int
    name: str
    visibility: str
    owner_id: int | None

@dataclass(frozen=True)
class KnowledgeScope:
    ids: tuple
    actor_id: int | None
    admin: bool
    private_context: bool = False
    mode: str = "manual"
    conversation_id: int | None = None

_scope = ContextVar("knowledge_scope", default=None)

def current_scope():
    return _scope.get()

@contextmanager
def use_scope(scope):
    token = _scope.set(scope)
    try:
        yield
    finally:
        _scope.reset(token)

def _id(value):
    cid = canonical_id(value)
    if not cid:
        raise HTTPException(status_code=403, detail="Invalid knowledge-base scope")
    return int(cid)

def make_scope(ids, actor, admin, mode="manual"):
    if mode not in {"manual", "auto"}:
        raise HTTPException(status_code=403, detail="Invalid knowledge-base mode")
    if mode == "auto" and (ids is None or ids == []):
        raise HTTPException(status_code=403, detail="Missing authorized automatic scope")
    if ids is None or ids == []:
        ids = [DEFAULT_KB_ID]
    if not isinstance(ids, (list, tuple)) or len(ids) > (MAX_AUTO_LIBRARIES if mode == "auto" else MAX_LIBRARIES):
        raise HTTPException(status_code=403, detail="Invalid knowledge-base scope")
    unique = tuple(dict.fromkeys(_id(value) for value in ids))
    return KnowledgeScope(unique, int(canonical_id(actor)) if canonical_id(actor) else None, bool(admin), mode=mode)

@contextmanager
def connect():
    connection = None
    try:
        connection = UserMemoryClient.get_pool().get_connection()
        connection.start_transaction(isolation_level="READ COMMITTED")
        yield connection
        connection.commit()
    except MySQLError as exc:
        if connection: connection.rollback()
        raise HTTPException(status_code=503, detail="Knowledge-base storage unavailable") from exc
    except BaseException:
        if connection: connection.rollback()
        raise
    finally:
        if connection: connection.close()

def _rows(connection, sql, params):
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(sql, params)
        return cursor.fetchall()
    finally:
        cursor.close()

def _can(row, scope, write=False):
    if row["status"] != "ACTIVE":
        return False
    if row["visibility"] == "SHARED" and row["owner_id"] is None:
        return not write or (scope.admin and scope.actor_id is not None)
    if row["visibility"] == "PERSONAL":
        return not scope.admin and scope.actor_id is not None and row["owner_id"] == scope.actor_id
    return False

def _libraries(connection, scope, write=False, lock=False):
    placeholders = ",".join(["%s"] * len(scope.ids))
    rows = _rows(connection, "SELECT id,name,visibility,owner_id,status FROM knowledge_base "
                 f"WHERE id IN ({placeholders})" + (" FOR UPDATE" if lock else ""), scope.ids)
    by_id = {row["id"]: row for row in rows}
    if len(by_id) != len(scope.ids) or any(not _can(row, scope, write) for row in rows):
        raise HTTPException(status_code=403, detail="Knowledge-base access denied")
    return {id_: Library(id_, by_id[id_]["name"], by_id[id_]["visibility"], by_id[id_]["owner_id"]) for id_ in scope.ids}

def _verify_auto(connection, scope):
    rows = _rows(connection, "SELECT id FROM knowledge_base WHERE status='ACTIVE' "
                 "AND ((visibility='SHARED' AND owner_id IS NULL) "
                 "OR (visibility='PERSONAL' AND owner_id=%s AND %s=FALSE)) ORDER BY id LIMIT 33",
                 (scope.actor_id, scope.admin))
    actual = {row["id"] for row in rows}
    if len(actual) > MAX_AUTO_LIBRARIES:
        raise HTTPException(status_code=403, detail="Too many libraries for automatic mode; select libraries manually")
    if actual != set(scope.ids):
        raise HTTPException(status_code=403, detail="Automatic knowledge-base scope changed")

def authorize_read(ids, actor, admin, conversation_id=None, private_context=False, mode="manual"):
    scope = make_scope(ids, actor, admin, mode=mode)
    with connect() as connection:
        if scope.mode == "auto":
            _verify_auto(connection, scope)
        libraries = _libraries(connection, scope)
        personal = any(lib.visibility == "PERSONAL" for lib in libraries.values())
        persisted_private = False
        if not scope.admin and conversation_id and scope.actor_id:
            rows = _rows(connection, "SELECT private_context FROM conversation WHERE id=%s AND user_id=%s",
                         (_id(conversation_id), scope.actor_id))
            if not rows:
                raise HTTPException(status_code=403, detail="Conversation access denied")
            persisted_private = bool(rows[0]["private_context"])
        if personal and not persisted_private:
            # Java must mark the owner's conversation BEFORE any private retrieval.
            raise HTTPException(status_code=403, detail="Private conversation was not established")
        return replace(scope, private_context=bool(private_context or persisted_private or personal),
                       conversation_id=int(canonical_id(conversation_id)) if canonical_id(conversation_id) else None)

def is_private_context():
    scope = current_scope()
    if scope is None:
        return False
    if scope.private_context:
        return True
    if scope.admin or scope.conversation_id is None or scope.actor_id is None:
        return False
    try:
        with connect() as connection:
            rows = _rows(connection, "SELECT private_context FROM conversation WHERE id=%s AND user_id=%s",
                         (scope.conversation_id, scope.actor_id))
            return not rows or bool(rows[0]["private_context"])
    except Exception:
        return True  # no external history-derived search/preference writes if DB check failed

def active_documents(scope):
    """Verify library ACL again, then obtain all currently searchable doc IDs *before* ranking."""
    with connect() as connection:
        libraries = _libraries(connection, scope)
        placeholders = ",".join(["%s"] * len(scope.ids))
        rows = _rows(connection, "SELECT id,kb_id,doc_name FROM knowledge_doc "
                     f"WHERE kb_id IN ({placeholders}) AND status='COMPLETED'", scope.ids)
        return libraries, {row["id"]: (row["kb_id"], row["doc_name"]) for row in rows}

@contextmanager
def locked_document(doc_id, kb_id, actor, admin, *, parse_path=None):
    scope = make_scope([kb_id], actor, admin)
    with connect() as connection:
        libraries = _libraries(connection, scope, write=True, lock=True)
        rows = _rows(connection, "SELECT id,kb_id,doc_name,file_path,status FROM knowledge_doc "
                     "WHERE id=%s AND kb_id=%s FOR UPDATE", (_id(doc_id), scope.ids[0]))
        if len(rows) != 1:
            raise HTTPException(status_code=403, detail="Document access denied")
        row = rows[0]
        if parse_path is not None:
            if row["file_path"] != parse_path or row["status"] not in {"PENDING", "PROCESSING", "FAILED"}:
                raise HTTPException(status_code=403, detail="Document ingestion not authorized")
        elif row["status"] == "PROCESSING":
            raise HTTPException(status_code=409, detail="Document is being processed")
        yield connection, libraries[scope.ids[0]], row

def replace_chunks(connection, doc_id, chunks):
    cursor = connection.cursor()
    try:
        cursor.execute("DELETE FROM knowledge_chunk WHERE doc_id=%s",(doc_id,))
        if chunks:
            cursor.executemany(
                "INSERT INTO knowledge_chunk (doc_id,chunk_index,chunk_text,create_time) VALUES (%s,%s,%s,NOW())",
                [(doc_id,chunk.metadata.get("chunk_index", i),chunk.page_content) for i,chunk in enumerate(chunks)],
            )
    finally:
        cursor.close()
