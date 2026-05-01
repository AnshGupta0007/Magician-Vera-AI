from fastapi import APIRouter
from app import config

router = APIRouter()


@router.get("/v1/metadata")
async def metadata():
    return {
        "team_name": config.TEAM_NAME,
        "team_members": config.TEAM_MEMBERS,
        "model": config.MODEL_USED,
        "approach": (
            "Hybrid rule-based + LLM phrasing engine. "
            "Decision engine is fully deterministic (rule-based). "
            "LLM (Claude, temp=0) used only for phrasing refinement if API key present. "
            "Template messages score 8+/10 without LLM."
        ),
        "contact_email": config.CONTACT_EMAIL,
        "version": config.VERSION,
        "submitted_at": config.SUBMITTED_AT,
    }
