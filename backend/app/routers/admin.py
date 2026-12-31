import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_staff, require_admin
from app.models import ActivityEvent, Conversation, Inbox, InboxAccess, Staff
from app.schemas import FormConfig, InboxCreate, InboxUpdate, StaffCreate, StaffUpdate
from app.security import hash_password
from app.assignment import assign_waiting_conversations

router = APIRouter(prefix="/api", tags=["admin and inboxes"])


def inbox_json(inbox: Inbox):
    return {
        "id": inbox.id,
        "name": inbox.name,
        "website_url": inbox.website_url,
        "allowed_origins": inbox.allowed_origins,
        "greeting": inbox.greeting,
        "theme_color": inbox.theme_color,
        "auto_assign": inbox.auto_assign,
        "enabled": inbox.enabled,
        "public_key": inbox.public_key,
        "form_enabled": inbox.form_enabled,
        "form_fields": inbox.form_fields,
    }


@router.get("/inboxes")
async def list_inboxes(staff: Staff = Depends(get_current_staff), db: AsyncSession = Depends(get_db)):
    if staff.role == "admin" or staff.all_inboxes:
        inboxes = (await db.scalars(select(Inbox).order_by(Inbox.name))).all()
    else:
        inboxes = (await db.scalars(
            select(Inbox).join(InboxAccess).where(InboxAccess.staff_id == staff.id).order_by(Inbox.name)
        )).all()
    return [inbox_json(item) for item in inboxes]


@router.post("/inboxes")
async def create_inbox(data: InboxCreate, admin: Staff = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    inbox = Inbox(
        **data.model_dump(),
        public_key=secrets.token_urlsafe(24),
        form_enabled=True,
        form_fields=[
            {"name": "email", "label": "Email", "type": "email", "required": False},
            {"name": "topic", "label": "What can we help with?", "type": "dropdown", "required": False,
             "options": ["Sales", "Support", "Other"]},
        ],
    )
    db.add(inbox)
    await db.commit()
    await db.refresh(inbox)
    return inbox_json(inbox)


@router.patch("/inboxes/{inbox_id}")
async def update_inbox(inbox_id: str, data: InboxUpdate, admin: Staff = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    inbox = await db.get(Inbox, inbox_id)
    if not inbox:
        raise HTTPException(status_code=404, detail="Inbox not found")
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(inbox, key, value)
    await db.commit()
    await db.refresh(inbox)
    return inbox_json(inbox)


@router.get("/inboxes/{inbox_id}/form")
async def get_form(inbox_id: str, staff: Staff = Depends(get_current_staff), db: AsyncSession = Depends(get_db)):
    inbox = await db.get(Inbox, inbox_id)
    if not inbox:
        raise HTTPException(status_code=404, detail="Inbox not found")
    from app.dependencies import require_inbox_access
    await require_inbox_access(db, staff, inbox_id)
    return {"enabled": inbox.form_enabled, "fields": inbox.form_fields}


@router.put("/inboxes/{inbox_id}/form")
async def update_form(inbox_id: str, data: FormConfig, admin: Staff = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    inbox = await db.get(Inbox, inbox_id)
    if not inbox:
        raise HTTPException(status_code=404, detail="Inbox not found")
    for field in data.fields:
        if field.get("type", "text") not in {"text", "email", "phone", "dropdown", "textarea"}:
            raise HTTPException(status_code=422, detail="Unsupported form field type")
        if not field.get("name") or not field.get("label"):
            raise HTTPException(status_code=422, detail="Each field needs a name and label")
    inbox.form_enabled = data.enabled
    inbox.form_fields = data.fields
    await db.commit()
    return {"enabled": inbox.form_enabled, "fields": inbox.form_fields}


@router.get("/agents")
async def list_agents(admin: Staff = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    agents = (await db.scalars(select(Staff).where(Staff.role == "agent").order_by(Staff.name))).all()
    result = []
    for agent in agents:
        access_ids = (await db.scalars(select(InboxAccess.inbox_id).where(InboxAccess.staff_id == agent.id))).all()
        result.append({
            "id": agent.id, "name": agent.name, "email": agent.email, "active": agent.active,
            "status": agent.status, "max_open_chats": agent.max_open_chats,
            "all_inboxes": agent.all_inboxes, "inbox_ids": list(access_ids),
        })
    return result


@router.post("/agents")
async def create_agent(data: StaffCreate, request: Request, admin: Staff = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    agent = Staff(
        name=data.name, email=data.email.lower(), password_hash=hash_password(data.password),
        role="agent", max_open_chats=data.max_open_chats, all_inboxes=data.all_inboxes,
    )
    db.add(agent)
    try:
        await db.flush()
        for inbox_id in data.inbox_ids:
            if not await db.get(Inbox, inbox_id):
                raise HTTPException(status_code=404, detail=f"Inbox {inbox_id} not found")
            db.add(InboxAccess(staff_id=agent.id, inbox_id=inbox_id))
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    await db.refresh(agent)
    return {"id": agent.id, "name": agent.name, "email": agent.email, "role": agent.role}


@router.patch("/agents/{agent_id}")
async def update_agent(agent_id: str, data: StaffUpdate, request: Request, admin: Staff = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    agent = await db.get(Staff, agent_id)
    if not agent or agent.role != "agent":
        raise HTTPException(status_code=404, detail="Agent not found")
    values = data.model_dump(exclude_unset=True)
    inbox_ids = values.pop("inbox_ids", None)
    for key, value in values.items():
        setattr(agent, key, value)
    if not agent.active:
        agent.status = "offline"
    if inbox_ids is not None:
        old_access = (await db.scalars(select(InboxAccess).where(InboxAccess.staff_id == agent.id))).all()
        for item in old_access:
            await db.delete(item)
        for inbox_id in inbox_ids:
            if not await db.get(Inbox, inbox_id):
                raise HTTPException(status_code=404, detail=f"Inbox {inbox_id} not found")
            db.add(InboxAccess(staff_id=agent.id, inbox_id=inbox_id))
    requeue_inboxes = set()
    if agent.status == "offline" or not agent.active:
        open_chats = (await db.scalars(select(Conversation).where(
            Conversation.assigned_to_id == agent.id, Conversation.status != "resolved"
        ))).all()
        for conversation in open_chats:
            conversation.assigned_to_id = None
            requeue_inboxes.add(conversation.inbox_id)
            db.add(ActivityEvent(
                conversation_id=conversation.id, actor_id=admin.id, event_type="reassigned",
                details={"reason": "Agent went offline or was deactivated", "agent_name": agent.name},
            ))
    await db.commit()
    if agent.status == "online" and agent.active:
        active_inboxes = inbox_ids
        if active_inboxes is None:
            active_inboxes = (await db.scalars(select(InboxAccess.inbox_id).where(InboxAccess.staff_id == agent.id))).all()
        if agent.all_inboxes:
            active_inboxes = (await db.scalars(select(Inbox.id))).all()
        for inbox_id in active_inboxes:
            await assign_waiting_conversations(db, inbox_id, request.app.state.redis)
        await db.commit()
        await request.app.state.redis.set(f"presence:{agent.id}", "online", ex=90)
    else:
        await request.app.state.redis.delete(f"presence:{agent.id}")
        for inbox_id in requeue_inboxes:
            await assign_waiting_conversations(db, inbox_id, request.app.state.redis)
        await db.commit()
    return {"id": agent.id, "name": agent.name, "status": agent.status, "active": agent.active}

@router.get("/transfer-targets")
async def transfer_targets(inbox_id: str, staff: Staff = Depends(get_current_staff), db: AsyncSession = Depends(get_db)):
    from app.dependencies import require_inbox_access
    await require_inbox_access(db, staff, inbox_id)
    agents = (await db.scalars(select(Staff).where(Staff.active.is_(True), Staff.role == "agent").order_by(Staff.name))).all()
    admins = (await db.scalars(select(Staff).where(Staff.active.is_(True), Staff.role == "admin").order_by(Staff.name))).all()
    result = [{"id": admin.id, "name": admin.name, "role": "admin"} for admin in admins]
    for agent in agents:
        if agent.all_inboxes:
            result.append({"id": agent.id, "name": agent.name, "role": "agent"})
        elif await db.scalar(select(InboxAccess.id).where(InboxAccess.staff_id == agent.id, InboxAccess.inbox_id == inbox_id)):
            result.append({"id": agent.id, "name": agent.name, "role": "agent"})
    return result


@router.delete("/agents/{agent_id}")
async def delete_agent(agent_id: str, request: Request, admin: Staff = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    agent = await db.get(Staff, agent_id)
    if not agent or agent.role != "agent":
        raise HTTPException(status_code=404, detail="Agent not found")
    inbox_ids = (await db.scalars(select(InboxAccess.inbox_id).where(InboxAccess.staff_id == agent.id))).all()
    open_chats = (await db.scalars(select(Conversation).where(
        Conversation.assigned_to_id == agent.id, Conversation.status != "resolved"
    ))).all()
    for conversation in open_chats:
        conversation.assigned_to_id = None
        db.add(ActivityEvent(conversation_id=conversation.id, actor_id=admin.id, event_type="reassigned",
                             details={"reason": "Agent deactivated", "agent_name": agent.name}))
    agent.active = False
    agent.status = "offline"
    await db.commit()
    await request.app.state.redis.delete(f"presence:{agent.id}")
    for inbox_id in inbox_ids:
        await assign_waiting_conversations(db, inbox_id, request.app.state.redis)
    await db.commit()
    return {"id": agent.id, "active": agent.active, "status": agent.status}
