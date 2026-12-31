import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.main import app
from app.models import Conversation, Inbox, InboxAccess, Staff
from app.security import hash_password, create_access_token, create_visitor_token, hash_visitor_token


class FakeRedis:
    def __init__(self):
        self.counts = {}
        self.values = {}
        self.published = []

    async def incr(self, key):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    async def expire(self, key, seconds):
        return True

    async def get(self, key):
        return self.values.get(key, self.counts.get(key))

    async def set(self, key, value, ex=None):
        self.values[key] = value
        return True

    async def delete(self, key):
        self.values.pop(key, None)
        return 1

    async def publish(self, channel, message):
        self.published.append((channel, message))
        return 1


@pytest.fixture
async def test_env():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False)

    async def override_db():
        async with Session() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.state.redis = FakeRedis()

    async with Session() as db:
        admin = Staff(name="Admin", email="admin@test.com", password_hash=hash_password("Password123!"), role="admin", all_inboxes=True)
        agent_a = Staff(name="Agent A", email="a@test.com", password_hash=hash_password("Password123!"), role="agent", status="online", max_open_chats=10)
        agent_b = Staff(name="Agent B", email="b@test.com", password_hash=hash_password("Password123!"), role="agent", status="online", max_open_chats=10)
        inbox_a = Inbox(name="Inbox A", website_url="http://shop.test", allowed_origins=["http://shop.test"], public_key="key-a", auto_assign=True)
        inbox_b = Inbox(name="Inbox B", website_url="http://other.test", allowed_origins=["http://other.test"], public_key="key-b", auto_assign=True)
        db.add_all([admin, agent_a, agent_b, inbox_a, inbox_b])
        await db.flush()
        db.add_all([
            InboxAccess(staff_id=agent_a.id, inbox_id=inbox_a.id),
            InboxAccess(staff_id=agent_b.id, inbox_id=inbox_a.id),
        ])
        conversation = Conversation(
            inbox_id=inbox_b.id, visitor_name="Visitor", visitor_email="visitor@test.com",
            visitor_token_hash="pending", form_answers={},
        )
        conversation_a = Conversation(
            inbox_id=inbox_a.id, visitor_name="Visitor A", visitor_email="a-visitor@test.com",
            visitor_token_hash="pending", form_answers={},
        )
        db.add_all([conversation, conversation_a])
        await db.flush()
        token_a = create_visitor_token(conversation.id)
        conversation.visitor_token_hash = hash_visitor_token(token_a)
        token_b = create_visitor_token(conversation_a.id)
        conversation_a.visitor_token_hash = hash_visitor_token(token_b)
        await db.commit()
        identifiers = {
            "admin_id": admin.id, "agent_a_id": agent_a.id, "agent_b_id": agent_b.id,
            "inbox_a_id": inbox_a.id, "inbox_b_id": inbox_b.id,
            "conversation_id": conversation.id, "conversation_a_id": conversation_a.id,
            "visitor_token": token_a, "visitor_token_a": token_b,
        }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield {
            "client": client, "Session": Session, "ids": identifiers,
            "admin_token": create_access_token(identifiers["admin_id"], "admin"),
            "agent_token": create_access_token(identifiers["agent_a_id"], "agent"),
            "redis": app.state.redis,
        }

    app.dependency_overrides.clear()
    await engine.dispose()
