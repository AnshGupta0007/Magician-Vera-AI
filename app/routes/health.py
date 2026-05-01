import time
from fastapi import APIRouter
from app.core.state_store import store

router = APIRouter()
_start = time.time()


@router.get("/v1/healthz")
async def healthz():
    return {
        "status": "ok",
        "uptime_seconds": int(time.time() - _start),
        "contexts_loaded": store.counts(),
    }
