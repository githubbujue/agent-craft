"""Narrow, audited destructive operation. No general super-admin knowledge scope."""
from contextlib import contextmanager
from fastapi import HTTPException
from core.knowledge_scope import connect, _rows, _id

def _denied():
    raise HTTPException(status_code=403, detail="Governance deletion authorization denied")

@contextmanager
def locked_governance_document(admin_id, kb_id, doc_id, request_id):
    """Trust the internal bearer only as a transport boundary; verify DB policy.

    Lock order: admin -> KB -> document -> committed ATTEMPT -> RESULT check.
    The Java coordinator must commit the initial DELETING/audit ATTEMPT before
    calling Python. No ownership scope, document path or content is returned.
    """
    aid, kid, did = _id(admin_id), _id(kb_id), _id(doc_id)
    with connect() as connection:
        admins = _rows(connection,
                       "SELECT id FROM admin WHERE id=%s AND is_super_admin=1 FOR UPDATE",
                       (aid,))
        if len(admins) != 1:
            _denied()
        libraries = _rows(connection,
                          "SELECT id,owner_id,visibility,status FROM knowledge_base WHERE id=%s FOR UPDATE",
                          (kid,))
        if len(libraries) != 1:
            _denied()
        kb = libraries[0]
        # Validate this stable library ID and its persisted ownership, never a
        # caller-supplied owner. An archived KB must not accept destructive jobs.
        if kb["status"] != "ACTIVE" or not (
                (kb["visibility"] == "SHARED" and kb["owner_id"] is None)
                or (kb["visibility"] == "PERSONAL" and kb["owner_id"] is not None)):
            _denied()
        documents = _rows(connection,
                          "SELECT id,status FROM knowledge_doc WHERE id=%s AND kb_id=%s FOR UPDATE",
                          (did, kid))
        if len(documents) != 1 or documents[0]["status"] != "DELETING":
            _denied()
        attempts = _rows(connection,
                         "SELECT request_id FROM governance_audit "
                         "WHERE request_id=%s AND actor_admin_id=%s AND action='DELETE' "
                         "AND target_kb_id=%s AND target_doc_id=%s AND target_owner_id <=> %s "
                         "AND phase='ATTEMPT' AND outcome='STARTED' "
                         "AND created_at >= NOW(6) - INTERVAL 5 MINUTE AND created_at <= NOW(6) "
                         "FOR UPDATE",
                         (request_id, aid, kid, did, kb["owner_id"]))
        if len(attempts) != 1:
            _denied()
        terminal = _rows(connection,
                         "SELECT request_id FROM governance_audit WHERE request_id=%s "
                         "AND phase='RESULT' FOR UPDATE",
                         (request_id,))
        if terminal:
            _denied()
        yield connection
