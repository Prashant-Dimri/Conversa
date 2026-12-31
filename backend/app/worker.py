import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage

from celery import Celery
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Conversation, Message, TranscriptDelivery

celery_app = Celery("live_chat", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_default_retry_delay=10,
    task_max_retries=5,
)

sync_url = settings.sync_database_url
engine = create_engine(sync_url, pool_pre_ping=True)


@celery_app.task(bind=True, max_retries=5)
def send_transcript(self, conversation_id: str):
    """Email a transcript from a worker, not from the API request."""
    try:
        with Session(engine) as db:
            delivery = db.scalar(
                select(TranscriptDelivery)
                .where(TranscriptDelivery.conversation_id == conversation_id)
                .with_for_update()
            )
            conversation = db.get(Conversation, conversation_id)
            if not delivery or not conversation or not conversation.visitor_email:
                return "Nothing to send"
            if delivery.status == "sent":
                return "Already sent"

            delivery.attempts += 1
            db.flush()
            messages = db.scalars(
                select(Message).where(Message.conversation_id == conversation_id).order_by(Message.created_at)
            ).all()
            lines = [f"{message.sender_type.title()}: {message.body}" for message in messages]
            email = EmailMessage()
            email["Subject"] = "Your support conversation transcript"
            email["From"] = settings.email_from
            email["To"] = conversation.visitor_email
            email.set_content(
                f"Hello {conversation.visitor_name},\n\nHere is the transcript of your support conversation.\n\n"
                + "\n".join(lines)
                + "\n\nThank you."
            )
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
                smtp.send_message(email)

            delivery.status = "sent"
            delivery.sent_at = datetime.now(timezone.utc)
            conversation.transcript_status = "sent"
            db.commit()
            return "Transcript sent"
    except Exception as exc:
        with Session(engine) as db:
            delivery = db.scalar(select(TranscriptDelivery).where(TranscriptDelivery.conversation_id == conversation_id))
            if delivery and delivery.status != "sent":
                delivery.status = "pending"
                db.commit()
        raise self.retry(exc=exc, countdown=min(60, 2 ** (self.request.retries + 1)))
