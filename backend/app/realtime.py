import asyncio
import json
import logging
from collections import defaultdict

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self):
        self.connections: dict[str, set[WebSocket]] = defaultdict(set)

    async def connect(self, conversation_id: str, websocket: WebSocket):
        await websocket.accept()
        self.connections[conversation_id].add(websocket)

    def disconnect(self, conversation_id: str, websocket: WebSocket):
        self.connections[conversation_id].discard(websocket)
        if not self.connections[conversation_id]:
            self.connections.pop(conversation_id, None)

    async def broadcast(self, conversation_id: str, event: dict):
        sockets = list(self.connections.get(conversation_id, set()))
        if not sockets:
            return
        results = await asyncio.gather(
            *(socket.send_json(event) for socket in sockets), return_exceptions=True
        )
        for socket, result in zip(sockets, results):
            if isinstance(result, Exception):
                self.disconnect(conversation_id, socket)


async def publish_event(redis, conversation_id: str, event: dict):
    # The message is already committed to PostgreSQL before this function is called.
    # If Redis is briefly unavailable, history is still safe and clients can reload it.
    try:
        await redis.publish("chat_events", json.dumps({"conversation_id": conversation_id, "event": event}))
    except Exception:
        logger.exception("Could not publish live chat event; message remains in PostgreSQL")


async def listen_for_events(redis, manager: ConnectionManager):
    delay = 1
    while True:
        pubsub = redis.pubsub()
        try:
            await pubsub.subscribe("chat_events")
            delay = 1
            async for message in pubsub.listen():
                if message["type"] != "message":
                    continue
                data = json.loads(message["data"])
                await manager.broadcast(data["conversation_id"], data["event"])
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Redis subscription stopped; reconnecting")
            await asyncio.sleep(delay)
            delay = min(delay * 2, 15)
        finally:
            try:
                await pubsub.unsubscribe("chat_events")
                await pubsub.aclose()
            except Exception:
                pass
