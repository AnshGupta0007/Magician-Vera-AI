from fastapi import APIRouter
from app.core.models import TickRequest
from app.core.trigger_handler import process_triggers

router = APIRouter()


@router.post("/v1/tick")
async def tick(body: TickRequest):
    if not body.available_triggers:
        return {"actions": []}

    actions = await process_triggers(body.available_triggers, body.now)
    return {"actions": actions}
