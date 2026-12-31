from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from app.validation import origin_is_allowed, validate_form_answers
from app.config import settings
from app.database import get_db
from app.models import ActivityEvent, Conversation, Inbox, Message, utc_now
from urllib.parse import urlsplit
from app.redis_store import rate_limit
from app.realtime import publish_event
from app.schemas import MessageInput, VisitorSessionInput
from app.security import create_visitor_token, hash_visitor_token, check_visitor_token, read_visitor_token
from app.validation import origin_is_allowed, validate_form_answers

router = APIRouter(prefix="/api/widget", tags=["website widget"])


def check_origin(request: Request, inbox: Inbox):
    origin = request.headers.get("origin")

    # Same-origin GET requests may not include an Origin header.
    # Use Referer as a fallback.
    if not origin:
        referer = request.headers.get("referer")

        if referer:
            parsed = urlsplit(referer)

            if (
                parsed.scheme in ("http", "https")
                and parsed.netloc
                and not parsed.username
                and not parsed.password
            ):
                origin = f"{parsed.scheme}://{parsed.netloc}"

    if not origin_is_allowed(origin, inbox.allowed_origins):
        raise HTTPException(
            status_code=403,
            detail="This website is not allowed to use this inbox"
        )
    
def get_request_origin(request: Request) -> str | None:
    origin = request.headers.get("origin")

    # Use Referer only when Origin is missing.
    if origin:
        return origin

    referer = request.headers.get("referer")

    if not referer:
        return None

    parsed = urlsplit(referer)

    if (
        parsed.scheme in ("http", "https")
        and parsed.netloc
        and not parsed.username
        and not parsed.password
    ):
        return f"{parsed.scheme}://{parsed.netloc}"

    return None

async def check_conversation_origin(
    request: Request,
    db: AsyncSession,
    conversation: Conversation
):
    inbox = await db.get(Inbox, conversation.inbox_id)

    if not inbox or not origin_is_allowed(
        get_request_origin(request),
        inbox.allowed_origins
    ):
        raise HTTPException(
            status_code=403,
            detail="This website is not allowed to use this conversation"
        )

def message_json(message: Message):
    return {
        "id": message.id,
        "sender_type": message.sender_type,
        "sender_id": message.sender_id,
        "body": message.body,
        "created_at": message.created_at.isoformat(),
    }


async def get_visitor_conversation(
    conversation_id: str,
    authorization: str | None,
    db: AsyncSession,
) -> Conversation:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Visitor session required")
    token = authorization.split(" ", 1)[1]
    conversation = await db.get(Conversation, conversation_id)
    if (
        not conversation
        or not read_visitor_token(token, conversation_id)
        or not check_visitor_token(token, conversation.visitor_token_hash)
    ):
        raise HTTPException(status_code=403, detail="You cannot access this conversation")
    return conversation


@router.get("/{public_key}/config")
async def widget_config(public_key: str, request: Request, db: AsyncSession = Depends(get_db)):
    inbox = await db.scalar(select(Inbox).where(Inbox.public_key == public_key))
    if not inbox:
        raise HTTPException(status_code=404, detail="Widget not found")
    check_origin(request, inbox)
    if not inbox.enabled:
        raise HTTPException(status_code=410, detail="This chat inbox is currently unavailable")
    return {
        "inbox_name": inbox.name,
        "greeting": inbox.greeting,
        "theme_color": inbox.theme_color,
        "form_enabled": inbox.form_enabled,
        "form_fields": inbox.form_fields,
    }


@router.post("/{public_key}/sessions")
async def create_session(
    public_key: str,
    data: VisitorSessionInput,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    inbox = await db.scalar(select(Inbox).where(Inbox.public_key == public_key))
    if not inbox:
        raise HTTPException(status_code=404, detail="Widget not found")
    check_origin(request, inbox)
    if not inbox.enabled:
        raise HTTPException(status_code=410, detail="This chat inbox is currently unavailable")

    host = request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")
    if not await rate_limit(request.app.state.redis, f"widget-session:{host}:{public_key}", settings.widget_session_limit, 60):
        raise HTTPException(status_code=429, detail="Please wait before starting another chat")

    if inbox.form_enabled:
        errors = validate_form_answers(inbox.form_fields, data.answers)
        if errors:
            raise HTTPException(status_code=422, detail={"message": "Please check the form", "errors": errors})

    conversation = Conversation(
        inbox_id=inbox.id,
        visitor_name=data.name.strip(),
        visitor_email=data.email,
        visitor_phone=data.phone,
        form_answers=data.answers if inbox.form_enabled else {},
        visitor_token_hash="pending",
    )
    db.add(conversation)
    await db.flush()
    token = create_visitor_token(conversation.id)
    conversation.visitor_token_hash = hash_visitor_token(token)
    db.add(Message(
        conversation_id=conversation.id, sender_type="system", body=inbox.greeting,
    ))

    if inbox.auto_assign:
        from app.assignment import assign_next_agent
        await assign_next_agent(db, inbox.id, conversation.id, request.app.state.redis)

    await db.commit()
    await db.refresh(conversation)
    return {
        "conversation_id": conversation.id,
        "visitor_token": token,
        "assigned": conversation.assigned_to_id is not None,
        "messages": [],
    }


@router.get("/conversations/{conversation_id}/messages")
async def visitor_history(
    conversation_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    conversation = await get_visitor_conversation(conversation_id, authorization, db)
    await check_conversation_origin(request, db, conversation)
    messages = (await db.scalars(
        select(Message).where(Message.conversation_id == conversation_id).order_by(Message.created_at, Message.id)
    )).all()
    return [message_json(item) for item in messages]


@router.post("/conversations/{conversation_id}/messages")
async def visitor_message(
    conversation_id: str,
    data: MessageInput,
    request: Request,
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    conversation = await get_visitor_conversation(conversation_id, authorization, db)
    await check_conversation_origin(request, db, conversation)
    ip = request.client.host if request.client else "unknown"
    if not await rate_limit(request.app.state.redis, f"visitor-message:{conversation_id}:{ip}", settings.visitor_message_limit, 60):
        raise HTTPException(status_code=429, detail="You are sending messages too quickly")

    if data.client_message_id:
        old_message = await db.scalar(select(Message).where(
            Message.conversation_id == conversation_id,
            Message.client_message_id == data.client_message_id,
        ))
        if old_message:
            return message_json(old_message)

    message = Message(
        conversation_id=conversation_id, sender_type="visitor", body=data.body.strip(),
        client_message_id=data.client_message_id,
    )
    db.add(message)
    conversation.updated_at = utc_now()
    if conversation.status == "resolved":
        conversation.status = "open"
        db.add(ActivityEvent(conversation_id=conversation.id, event_type="reopened", details={"source": "visitor"}))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        if data.client_message_id:
            old_message = await db.scalar(select(Message).where(
                Message.conversation_id == conversation_id,
                Message.client_message_id == data.client_message_id,
            ))
            if old_message:
                return message_json(old_message)
        raise
    await db.refresh(message)
    await publish_event(request.app.state.redis, conversation_id, {"type": "message", "message": message_json(message)})
    return message_json(message)
