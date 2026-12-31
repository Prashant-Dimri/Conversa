import asyncio
import secrets

from sqlalchemy import select

from app.database import get_sessionmaker
from app.models import Inbox, InboxAccess, Staff
from app.security import hash_password
from app.config import settings


async def seed():
    async with get_sessionmaker()() as db:
        admin = await db.scalar(select(Staff).where(Staff.email == settings.admin_email.lower()))
        if not admin:
            db.add(Staff(
                name=settings.admin_name,
                email=settings.admin_email.lower(),
                password_hash=hash_password(settings.admin_password),
                role="admin", status="offline", all_inboxes=True,
            ))

        inbox = await db.scalar(select(Inbox).where(Inbox.name == "Demo Website"))
        if not inbox:
            inbox = Inbox(
                name="Demo Website",
                website_url="http://localhost:8080/demo.html",
                allowed_origins=["http://localhost:8080"],
                greeting="Hi! Welcome to our demo support team. How can we help?",
                theme_color="#2563eb",
                auto_assign=True,
                enabled=True,
                public_key="demo-public-widget-key",
                form_enabled=True,
                form_fields=[
                    {"name": "email", "label": "Email address", "type": "email", "required": True},
                    {"name": "topic", "label": "What do you need help with?", "type": "dropdown", "required": True,
                     "options": ["Sales", "Technical support", "Billing", "Other"]},
                ],
            )
            db.add(inbox)
            await db.flush()

        agent = await db.scalar(select(Staff).where(Staff.email == "agent@example.com"))
        if not agent:
            agent = Staff(
                name="Demo Agent", email="agent@example.com", password_hash=hash_password("Agent123!"),
                role="agent", status="offline", max_open_chats=100,
            )
            db.add(agent)
            await db.flush()
        access = await db.scalar(select(InboxAccess).where(
            InboxAccess.staff_id == agent.id, InboxAccess.inbox_id == inbox.id
        ))
        if not access:
            db.add(InboxAccess(staff_id=agent.id, inbox_id=inbox.id))
        await db.commit()


if __name__ == "__main__":
    asyncio.run(seed())
