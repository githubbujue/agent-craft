"""Internal audited deletion endpoint; never grants read/search/general write access."""
from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator
from api.internal_auth import require_internal_token
from core.knowledge_governance import locked_governance_document
from core.knowledge_scope import replace_chunks
from core.vector_store import vector_store
import logging

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(require_internal_token)])
PositiveId = Annotated[int, Field(strict=True, gt=0, le=9223372036854775807)]

class GovernanceDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    admin_id: PositiveId
    doc_id: PositiveId
    kb_id: PositiveId
    request_id: StrictStr

    @field_validator("request_id")
    @classmethod
    def canonical_request(cls, value):
        try:
            if len(value) != 36 or str(UUID(value)) != value:
                raise ValueError()
        except (ValueError, AttributeError):
            raise ValueError("canonical UUID required") from None
        return value

@router.post("/governance/delete")
async def delete_governed_document(request: GovernanceDeleteRequest):
    try:
        with locked_governance_document(request.admin_id, request.kb_id, request.doc_id, request.request_id) as connection:
            # The scoped index and chunk rows are the only destructive targets.
            # No source-document open, no embedding/generation/search, no scope
            # escalation. The Java coordinator owns the final database/file/audit result.
            vector_store.delete_scoped_document(request.kb_id, request.doc_id)
            replace_chunks(connection, request.doc_id, [])
        return {"status": "success"}
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Governance scoped deletion failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=500, detail="Governance deletion failed") from None
