from fastapi import APIRouter, HTTPException
from app.core.models import ContextRequest
from app.core.state_store import store

router = APIRouter()

VALID_SCOPES = {"category", "merchant", "customer", "trigger"}


@router.post("/v1/context")
async def push_context(body: ContextRequest):
    if body.scope not in VALID_SCOPES:
        return {"accepted": False, "reason": "invalid_scope",
                "details": f"scope must be one of {sorted(VALID_SCOPES)}"}

    result = store.put(body.scope, body.context_id, body.version, body.payload)
    return result
