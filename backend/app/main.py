import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.redis_store import create_redis
from app.realtime import ConnectionManager, listen_for_events
from app.routers import admin, auth, conversations, widget


@asynccontextmanager
async def lifespan(app: FastAPI):
    redis = await create_redis()
    app.state.redis = redis
    app.state.connection_manager = ConnectionManager()
    listener = asyncio.create_task(listen_for_events(redis, app.state.connection_manager))
    try:
        yield
    finally:
        listener.cancel()
        try:
            await listener
        except asyncio.CancelledError:
            pass
        await redis.aclose()


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(conversations.router)
app.include_router(widget.router)


@app.get("/health")
async def health():
    return {"status": "ok"}
