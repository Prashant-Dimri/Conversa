"""Initial chat platform schema."""
import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "staff",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("all_inboxes", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("max_open_chats", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_staff_email", "staff", ["email"])

    op.create_table(
        "inboxes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("website_url", sa.String(500), nullable=False),
        sa.Column("allowed_origins", sa.JSON(), nullable=False),
        sa.Column("greeting", sa.String(500), nullable=False),
        sa.Column("theme_color", sa.String(20), nullable=False),
        sa.Column("auto_assign", sa.Boolean(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("public_key", sa.String(80), nullable=False, unique=True),
        sa.Column("form_enabled", sa.Boolean(), nullable=False),
        sa.Column("form_fields", sa.JSON(), nullable=False),
        sa.Column("last_assigned_agent_id", sa.String(36), nullable=True),
    )
    op.create_index("ix_inboxes_public_key", "inboxes", ["public_key"])

    op.create_table(
        "inbox_access",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("staff_id", sa.String(36), sa.ForeignKey("staff.id", ondelete="CASCADE"), nullable=False),
        sa.Column("inbox_id", sa.String(36), sa.ForeignKey("inboxes.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("staff_id", "inbox_id", name="uq_staff_inbox"),
    )
    op.create_index("ix_inbox_access_staff_id", "inbox_access", ["staff_id"])
    op.create_index("ix_inbox_access_inbox_id", "inbox_access", ["inbox_id"])

    op.create_table(
        "conversations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("inbox_id", sa.String(36), sa.ForeignKey("inboxes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("visitor_name", sa.String(120), nullable=False),
        sa.Column("visitor_email", sa.String(255), nullable=True),
        sa.Column("visitor_phone", sa.String(40), nullable=True),
        sa.Column("form_answers", sa.JSON(), nullable=False),
        sa.Column("visitor_token_hash", sa.String(64), nullable=False),
        sa.Column("assigned_to_id", sa.String(36), sa.ForeignKey("staff.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("last_reply_by_id", sa.String(36), nullable=True),
        sa.Column("transcript_status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_conversations_inbox_id", "conversations", ["inbox_id"])
    op.create_index("ix_conversations_assigned_to_id", "conversations", ["assigned_to_id"])
    op.create_index("ix_conversations_status", "conversations", ["status"])
    op.create_index("ix_conversations_created_at", "conversations", ["created_at"])
    op.create_index("ix_conversations_inbox_status_created", "conversations", ["inbox_id", "status", "created_at"])

    op.create_table(
        "messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sender_type", sa.String(20), nullable=False),
        sa.Column("sender_id", sa.String(36), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("client_message_id", sa.String(80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("conversation_id", "client_message_id", name="uq_message_client_id"),
    )
    op.create_index("ix_messages_conversation_id", "messages", ["conversation_id"])
    op.create_index("ix_messages_created_at", "messages", ["created_at"])
    op.create_index("ix_messages_conversation_created", "messages", ["conversation_id", "created_at"])

    op.create_table(
        "activity_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.String(36), nullable=True),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_activity_events_conversation_id", "activity_events", ["conversation_id"])
    op.create_index("ix_activity_conversation_created", "activity_events", ["conversation_id", "created_at"])

    op.create_table(
        "transcript_deliveries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "conversation_reads",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("staff_id", sa.String(36), sa.ForeignKey("staff.id", ondelete="CASCADE"), nullable=False),
        sa.Column("last_read_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("conversation_id", "staff_id", name="uq_conversation_staff_read"),
    )
    op.create_index("ix_conversation_reads_conversation_id", "conversation_reads", ["conversation_id"])
    op.create_index("ix_conversation_reads_staff_id", "conversation_reads", ["staff_id"])


def downgrade():
    op.drop_table("conversation_reads")
    op.drop_table("transcript_deliveries")
    op.drop_table("activity_events")
    op.drop_table("messages")
    op.drop_table("conversations")
    op.drop_table("inbox_access")
    op.drop_table("inboxes")
    op.drop_table("staff")
