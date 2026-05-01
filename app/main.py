from fastapi import FastAPI
from app.routes import health, metadata, context, tick, reply

app = FastAPI(title="Vera AI Challenge Bot", version="1.0.0")

app.include_router(health.router)
app.include_router(metadata.router)
app.include_router(context.router)
app.include_router(tick.router)
app.include_router(reply.router)


@app.post("/v1/teardown")
async def teardown():
    from app.core.state_store import store
    store._store = {"category": {}, "merchant": {}, "customer": {}, "trigger": {}}
    store._conversations = {}
    store._sent_suppression = set()
    return {"status": "wiped"}
