from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError

from app.database import get_db, get_sessionmaker
from app.dependencies import get_current_staff, can_access_inbox, require_inbox_access
from app.models import ActivityEvent, Conversation, ConversationRead, Inbox, Message, Staff, InboxAccess, utc_now
from app.realtime import publish_event
from app.schemas import AssignInput, MessageInput, StatusInput, TransferInput
from app.security import read_access_token
from app.redis_store import rate_limit

router = APIRouter(prefix="/api", tags=["conversations"])


def message_json(message: Message):
    return {"id": message.id, "sender_type": message.sender_type, "sender_id": message.sender_id,
            "body": message.body, "created_at": message.created_at.isoformat()}


def conversation_json(item: Conversation):
    return {
        "id": item.id, "inbox_id": item.inbox_id, "visitor_name": item.visitor_name,
        "visitor_email": item.visitor_email, "visitor_phone": item.visitor_phone,
        "form_answers": item.form_answers, "assigned_to_id": item.assigned_to_id,
        "status": item.status, "created_at": item.created_at.isoformat(),
    }


async def get_allowed_conversation(db: AsyncSession, staff: Staff, conversation_id: str) -> Conversation:
    conversation = await db.get(Conversation, conversation_id)
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    await require_inbox_access(db, staff, conversation.inbox_id)
    return conversation


@router.get("/conversations")
async def list_conversations(
    filter_by: str = Query(default="all", pattern="^(all|mine|unassigned)$"),
    inbox_id: str | None = None,
    status: str | None = Query(default=None, pattern="^(open|pending|resolved)$"),
    staff: Staff = Depends(get_current_staff),
    db: AsyncSession = Depends(get_db),
):
    query = select(Conversation).order_by(Conversation.updated_at.desc())
    if staff.role != "admin" and not staff.all_inboxes:
        query = query.join(InboxAccess, InboxAccess.inbox_id == Conversation.inbox_id).where(InboxAccess.staff_id == staff.id)
    if filter_by == "mine":
        query = query.where(Conversation.assigned_to_id == staff.id)
    elif filter_by == "unassigned":
        query = query.where(Conversation.assigned_to_id.is_(None))
    if inbox_id:
        if not await can_access_inbox(db, staff, inbox_id):
            raise HTTPException(status_code=403, detail="You do not have access to this inbox")
        query = query.where(Conversation.inbox_id == inbox_id)
    if status:
        query = query.where(Conversation.status == status)
    conversations = (await db.scalars(query.limit(200))).unique().all()
    ids = [item.id for item in conversations]
    unread_counts = {}
    if ids:
        rows = (await db.execute(
            select(Message.conversation_id, func.count(Message.id))
            .outerjoin(ConversationRead, and_(
                ConversationRead.conversation_id == Message.conversation_id,
                ConversationRead.staff_id == staff.id,
            ))
            .where(
                Message.conversation_id.in_(ids), Message.sender_type == "visitor",
                or_(ConversationRead.id.is_(None), Message.created_at > ConversationRead.last_read_at),
            )
            .group_by(Message.conversation_id)
        )).all()
        unread_counts = {conversation_id: count for conversation_id, count in rows}
    return [{**conversation_json(item), "unread_count": unread_counts.get(item.id, 0)} for item in conversations]


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: str, staff: Staff = Depends(get_current_staff), db: AsyncSession = Depends(get_db)):
    item = await get_allowed_conversation(db, staff, conversation_id)
    read_state = await db.scalar(select(ConversationRead).where(
        ConversationRead.conversation_id == conversation_id, ConversationRead.staff_id == staff.id
    ))
    if read_state:
        read_state.last_read_at = utc_now()
    else:
        db.add(ConversationRead(conversation_id=conversation_id, staff_id=staff.id, last_read_at=utc_now()))
    await db.commit()
    messages = (await db.scalars(
        select(Message).where(Message.conversation_id == conversation_id).order_by(Message.created_at, Message.id)
    )).all()
    events = (await db.scalars(
        select(ActivityEvent).where(ActivityEvent.conversation_id == conversation_id).order_by(ActivityEvent.created_at)
    )).all()
    return {
        **conversation_json(item),
        "messages": [message_json(message) for message in messages],
        "events": [{"type": event.event_type, "details": event.details, "created_at": event.created_at.isoformat()} for event in events],
    }


@router.post("/conversations/{conversation_id}/messages")
async def staff_message(
    conversation_id: str, data: MessageInput, request: Request,
    staff: Staff = Depends(get_current_staff), db: AsyncSession = Depends(get_db),
):
    conversation = await get_allowed_conversation(db, staff, conversation_id)
    if data.client_message_id:
        old = await db.scalar(select(Message).where(
            Message.conversation_id == conversation_id, Message.client_message_id == data.client_message_id
        ))
        if old:
            return message_json(old)

    if conversation.last_reply_by_id != staff.id:
        db.add(ActivityEvent(
            conversation_id=conversation.id, actor_id=staff.id, event_type="staff_reply_started",
            details={"staff_name": staff.name},
        ))
        conversation.last_reply_by_id = staff.id

    message = Message(
        conversation_id=conversation.id, sender_type="staff", sender_id=staff.id,
        body=data.body.strip(), client_message_id=data.client_message_id,
    )
    db.add(message)
    conversation.updated_at = utc_now()
    if conversation.status == "resolved":
        conversation.status = "open"
        db.add(ActivityEvent(conversation_id=conversation.id, actor_id=staff.id,
                             event_type="reopened", details={"staff_name": staff.name}))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        if data.client_message_id:
            old = await db.scalar(select(Message).where(
                Message.conversation_id == conversation_id, Message.client_message_id == data.client_message_id
            ))
            if old:
                return message_json(old)
        raise
    await db.refresh(message)
    await publish_event(request.app.state.redis, conversation_id, {"type": "message", "message": message_json(message)})
    return message_json(message)


@router.post("/conversations/{conversation_id}/transfer")
async def transfer_conversation(
    conversation_id: str, data: TransferInput, request: Request,
    staff: Staff = Depends(get_current_staff), db: AsyncSession = Depends(get_db),
):
    conversation = await get_allowed_conversation(db, staff, conversation_id)
    target = await db.get(Staff, data.target_staff_id)
    if not target or not target.active or target.role not in {"admin", "agent"}:
        raise HTTPException(status_code=404, detail="Target staff member not found")
    if target.role != "admin" and not await can_access_inbox(db, target, conversation.inbox_id):
        raise HTTPException(status_code=403, detail="The target agent cannot access this inbox")

    old_id = conversation.assigned_to_id
    conversation.assigned_to_id = target.id
    db.add(ActivityEvent(
        conversation_id=conversation.id, actor_id=staff.id, event_type="transferred",
        details={"from_id": old_id, "to_id": target.id, "to_name": target.name, "note": data.note},
    ))
    await db.commit()
    from app.assignment import assign_waiting_conversations
    await assign_waiting_conversations(db, conversation.inbox_id, request.app.state.redis)
    await db.commit()
    await publish_event(request.app.state.redis, conversation_id, {
        "type": "assignment_changed", "assigned_to_id": conversation.assigned_to_id,
        "assigned_to_name": target.name,
    })
    return {"conversation_id": conversation.id, "assigned_to_id": conversation.assigned_to_id}


@router.post("/conversations/{conversation_id}/assign")
async def assign_conversation(
    conversation_id: str, data: AssignInput, request: Request,
    staff: Staff = Depends(get_current_staff), db: AsyncSession = Depends(get_db),
):
    if staff.role != "admin":
        raise HTTPException(status_code=403, detail="Only admins can manually assign conversations")
    conversation = await get_allowed_conversation(db, staff, conversation_id)
    target = await db.get(Staff, data.staff_id) if data.staff_id else None
    if data.staff_id and (not target or target.role != "agent" or not target.active):
        raise HTTPException(status_code=404, detail="Agent not found")
    if target and not await can_access_inbox(db, target, conversation.inbox_id):
        raise HTTPException(status_code=403, detail="The agent cannot access this inbox")
    old_id = conversation.assigned_to_id
    conversation.assigned_to_id = target.id if target else None
    db.add(ActivityEvent(conversation_id=conversation.id, actor_id=staff.id, event_type="assigned",
                         details={"from_id": old_id, "to_id": conversation.assigned_to_id}))
    await db.commit()
    from app.assignment import assign_waiting_conversations
    await assign_waiting_conversations(db, conversation.inbox_id, request.app.state.redis)
    await db.commit()
    await publish_event(request.app.state.redis, conversation_id, {
        "type": "assignment_changed", "assigned_to_id": conversation.assigned_to_id,
        "assigned_to_name": target.name if target else None,
    })
    return {"conversation_id": conversation.id, "assigned_to_id": conversation.assigned_to_id}


@router.patch("/conversations/{conversation_id}/status")
async def update_status(
    conversation_id: str, data: StatusInput, request: Request,
    staff: Staff = Depends(get_current_staff), db: AsyncSession = Depends(get_db),
):
    conversation = await get_allowed_conversation(db, staff, conversation_id)
    old_status = conversation.status
    if old_status == data.status:
        return {"conversation_id": conversation.id, "status": conversation.status}
    conversation.status = data.status
    db.add(ActivityEvent(conversation_id=conversation.id, actor_id=staff.id,
                         event_type="resolved" if data.status == "resolved" else "reopened" if old_status == "resolved" else "status_changed",
                         details={"from": old_status, "to": data.status, "staff_name": staff.name}))
    if data.status == "resolved" and conversation.visitor_email:
        from app.worker import send_transcript
        from app.models import TranscriptDelivery
        delivery = await db.scalar(select(TranscriptDelivery).where(TranscriptDelivery.conversation_id == conversation.id))
        if not delivery:
            db.add(TranscriptDelivery(conversation_id=conversation.id, status="pending"))
        conversation.transcript_status = "pending"
        await db.commit()
        send_transcript.delay(conversation.id)
    else:
        await db.commit()
    from app.assignment import assign_waiting_conversations
    await assign_waiting_conversations(db, conversation.inbox_id, request.app.state.redis)
    await db.commit()
    await publish_event(request.app.state.redis, conversation_id, {"type": "status_changed", "status": data.status})
    return {"conversation_id": conversation.id, "status": conversation.status}


@router.patch("/agents/me/status")
async def set_presence(status: str, request: Request, staff: Staff = Depends(get_current_staff), db: AsyncSession = Depends(get_db)):
    if status not in {"online", "busy", "offline"}:
        raise HTTPException(status_code=422, detail="Status must be online, busy or offline")
    staff.status = status
    await db.commit()
    if status == "online":
        await request.app.state.redis.set(f"presence:{staff.id}", "online", ex=90)
        from app.assignment import assign_waiting_conversations
        inbox_ids = (await db.scalars(select(InboxAccess.inbox_id).where(InboxAccess.staff_id == staff.id))).all()
        if staff.all_inboxes:
            inbox_ids = (await db.scalars(select(Inbox.id))).all()
        for inbox_id in inbox_ids:
            await assign_waiting_conversations(db, inbox_id, request.app.state.redis)
        await db.commit()
    else:
        await request.app.state.redis.delete(f"presence:{staff.id}")
        if status == "offline":
            from app.assignment import assign_waiting_conversations
            open_chats = (await db.scalars(select(Conversation).where(
                Conversation.assigned_to_id == staff.id, Conversation.status != "resolved"
            ))).all()
            inbox_ids = set()
            for conversation in open_chats:
                conversation.assigned_to_id = None
                inbox_ids.add(conversation.inbox_id)
                db.add(ActivityEvent(conversation_id=conversation.id, actor_id=staff.id, event_type="reassigned",
                                     details={"reason": "Agent went offline", "staff_name": staff.name}))
            await db.commit()
            for inbox_id in inbox_ids:
                await assign_waiting_conversations(db, inbox_id, request.app.state.redis)
            await db.commit()
    return {"status": staff.status}


@router.post("/agents/me/heartbeat")
async def presence_heartbeat(request: Request, staff: Staff = Depends(get_current_staff)):
    if staff.role != "agent" or staff.status != "online":
        return {"status": staff.status}
    await request.app.state.redis.set(f"presence:{staff.id}", "online", ex=90)
    return {"status": "online"}


@router.websocket("/ws/staff/{conversation_id}")
async def staff_socket(websocket: WebSocket, conversation_id: str, token: str):
    try:
        payload = read_access_token(token)
        async with get_sessionmaker()() as db:
            staff = await db.get(Staff, payload.get("sub"))
            conversation = await db.get(Conversation, conversation_id)
            allowed = bool(staff and staff.active and payload.get("role") == staff.role and conversation)
            if allowed:
                allowed = await can_access_inbox(db, staff, conversation.inbox_id)
            if not allowed:
                await websocket.close(code=4403)
                return
        manager = websocket.app.state.connection_manager
        await manager.connect(conversation_id, websocket)
        try:
            while True:
                message = await websocket.receive_json()
                if message.get("type") == "typing":
                    await publish_event(websocket.app.state.redis, conversation_id, {
                        "type": "typing", "sender_type": "staff", "staff_name": staff.name,
                    })
        finally:
            manager.disconnect(conversation_id, websocket)
    except WebSocketDisconnect:
        return
    except Exception:
        try:
            await websocket.close(code=4401)
        except Exception:
            pass


@router.websocket("/ws/visitor/{conversation_id}")
async def visitor_socket(websocket: WebSocket, conversation_id: str, token: str):
    from app.security import check_visitor_token, read_visitor_token
    try:
        from app.validation import origin_is_allowed
        async with get_sessionmaker()() as db:
            conversation = await db.get(Conversation, conversation_id)
            inbox = await db.get(Inbox, conversation.inbox_id) if conversation else None
            allowed_origin = bool(
                inbox and origin_is_allowed(websocket.headers.get("origin"), inbox.allowed_origins)
            )
            if (
                not conversation or not inbox or not allowed_origin
                or not read_visitor_token(token, conversation_id)
                or not check_visitor_token(token, conversation.visitor_token_hash)
            ):
                await websocket.close(code=4403)
                return
        manager = websocket.app.state.connection_manager
        await manager.connect(conversation_id, websocket)
        try:
            while True:
                message = await websocket.receive_json()
                if message.get("type") == "typing":
                    await publish_event(websocket.app.state.redis, conversation_id, {"type": "typing", "sender_type": "visitor"})
        finally:
            manager.disconnect(conversation_id, websocket)
    except WebSocketDisconnect:
        return
    except Exception:
        try:
            await websocket.close(code=4401)
        except Exception:
            pass
