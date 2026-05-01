from fastapi import APIRouter
from app.core.models import ReplyRequest
from app.core.reply_handler import handle_reply

router = APIRouter()


@router.post("/v1/reply")
async def reply(body: ReplyRequest):
    return handle_reply(body)
