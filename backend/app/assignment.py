
import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ActivityEvent,
    Conversation,
    Inbox,
    InboxAccess,
    Staff,
)

logger = logging.getLogger("app.assignment")


def next_agent_id(
    eligible_ids: list[str],
    last_assigned_id: str | None,
) -> str | None:
    """Return the next agent using round-robin selection."""
    if not eligible_ids:
        return None

    if last_assigned_id in eligible_ids:
        index = (eligible_ids.index(last_assigned_id) + 1) % len(eligible_ids)
    else:
        index = 0

    return eligible_ids[index]


async def assign_next_agent(
    db: AsyncSession,
    inbox_id: str,
    conversation_id: str,
    redis=None,
) -> str | None:
    """
    Assign one conversation to an eligible online agent.

    PostgreSQL is authoritative for agent availability.
    Redis is only used as a monitoring mirror.
    """

    logger.info(
        "[ASSIGNMENT] Starting assignment | inbox=%s conversation=%s",
        inbox_id,
        conversation_id,
    )

    try:
        # Lock inbox to protect round-robin cursor.
        inbox = await db.scalar(
            select(Inbox)
            .where(Inbox.id == inbox_id)
            .with_for_update()
        )

        if not inbox:
            logger.warning(
                "[ASSIGNMENT] Inbox not found | inbox=%s",
                inbox_id,
            )
            return None

        logger.info(
            "[ASSIGNMENT] Inbox found | inbox=%s auto_assign=%s last_agent=%s",
            inbox_id,
            inbox.auto_assign,
            inbox.last_assigned_agent_id,
        )

        if not inbox.auto_assign:
            logger.warning(
                "[ASSIGNMENT] Auto assignment disabled | inbox=%s",
                inbox_id,
            )
            return None

        # Lock and recheck conversation.
        conversation = await db.scalar(
            select(Conversation)
            .where(Conversation.id == conversation_id)
            .with_for_update()
        )

        if not conversation:
            logger.warning(
                "[ASSIGNMENT] Conversation not found | conversation=%s",
                conversation_id,
            )
            return None

        logger.info(
            "[ASSIGNMENT] Conversation found | conversation=%s status=%s assigned_to=%s",
            conversation_id,
            conversation.status,
            conversation.assigned_to_id,
        )

        if conversation.status == "resolved":
            logger.warning(
                "[ASSIGNMENT] Conversation already resolved | conversation=%s",
                conversation_id,
            )
            return None

        if conversation.assigned_to_id:
            logger.info(
                "[ASSIGNMENT] Conversation already assigned | conversation=%s agent=%s",
                conversation_id,
                conversation.assigned_to_id,
            )
            return str(conversation.assigned_to_id)

        # Fetch active online agents and lock rows in stable order.
        agents = list(
            (
                await db.scalars(
                    select(Staff)
                    .where(
                        Staff.role == "agent",
                        Staff.active.is_(True),
                        Staff.status == "online",
                    )
                    .order_by(Staff.id)
                    .with_for_update()
                )
            ).all()
        )

        logger.info(
            "[ASSIGNMENT] Online active agents found: %s",
            len(agents),
        )

        if not agents:
            # Diagnostic query: identify agents excluded by the filters.
            all_agents = list(
                (
                    await db.scalars(
                        select(Staff).where(Staff.role == "agent")
                    )
                ).all()
            )

            logger.warning(
                "[ASSIGNMENT] No eligible online agents. Total agent records=%s",
                len(all_agents),
            )

            for agent in all_agents:
                logger.warning(
                    "[ASSIGNMENT] Agent excluded | id=%s name=%s active=%s status=%s role=%s",
                    agent.id,
                    agent.name,
                    agent.active,
                    agent.status,
                    agent.role,
                )

            return None

        eligible = []

        for agent in agents:
            logger.info(
                "[ASSIGNMENT] Checking agent | id=%s name=%s all_inboxes=%s max_open_chats=%s",
                agent.id,
                agent.name,
                agent.all_inboxes,
                agent.max_open_chats,
            )

            # Check inbox access.
            if not agent.all_inboxes:
                has_access = await db.scalar(
                    select(InboxAccess.id).where(
                        InboxAccess.staff_id == agent.id,
                        InboxAccess.inbox_id == inbox_id,
                    )
                )

                if not has_access:
                    logger.warning(
                        "[ASSIGNMENT] Agent skipped: no inbox access | agent=%s inbox=%s",
                        agent.id,
                        inbox_id,
                    )
                    continue

            # Count assigned open and pending conversations.
            open_count = await db.scalar(
                select(func.count(Conversation.id)).where(
                    Conversation.assigned_to_id == agent.id,
                    Conversation.status.in_(["open", "pending"]),
                )
            )

            open_count = open_count or 0
            max_chats = agent.max_open_chats or 0

            logger.info(
                "[ASSIGNMENT] Agent capacity | agent=%s open_chats=%s max_open_chats=%s",
                agent.id,
                open_count,
                max_chats,
            )

            if open_count >= max_chats:
                logger.warning(
                    "[ASSIGNMENT] Agent skipped: maximum capacity reached | agent=%s",
                    agent.id,
                )
                continue

            eligible.append(agent)

        logger.info(
            "[ASSIGNMENT] Eligible agents: %s",
            [str(agent.id) for agent in eligible],
        )

        if not eligible:
            logger.warning(
                "[ASSIGNMENT] No eligible agents after access and capacity checks | inbox=%s",
                inbox_id,
            )
            return None

        # Round-robin selection.
        eligible_ids = [str(agent.id) for agent in eligible]

        chosen_id = next_agent_id(
            eligible_ids,
            str(inbox.last_assigned_agent_id)
            if inbox.last_assigned_agent_id
            else None,
        )

        if not chosen_id:
            logger.error("[ASSIGNMENT] Round-robin returned no agent")
            return None

        chosen = next(
            agent for agent in eligible if str(agent.id) == chosen_id
        )

        logger.info(
            "[ASSIGNMENT] Selected agent | agent=%s name=%s conversation=%s",
            chosen.id,
            chosen.name,
            conversation_id,
        )

        # Assign conversation.
        conversation.assigned_to_id = chosen.id

        db.add(
            ActivityEvent(
                conversation_id=conversation.id,
                event_type="assigned",
                details={
                    "to_name": chosen.name,
                    "to_id": str(chosen.id),
                },
            )
        )

        # Update round-robin cursor.
        inbox.last_assigned_agent_id = chosen.id

        await db.flush()

        logger.info(
            "[ASSIGNMENT] Assignment flushed successfully | conversation=%s agent=%s",
            conversation_id,
            chosen.id,
        )

        # Redis is only a monitoring mirror.
        if redis is not None:
            try:
                await redis.set(
                    f"round_robin:{inbox_id}",
                    str(chosen.id),
                )
            except Exception:
                logger.exception(
                    "[ASSIGNMENT] Failed to update Redis round-robin mirror"
                )

        return str(chosen.id)

    except Exception:
        logger.exception(
            "[ASSIGNMENT] Unexpected error | inbox=%s conversation=%s",
            inbox_id,
            conversation_id,
        )
        raise


async def assign_waiting_conversations(
    db: AsyncSession,
    inbox_id: str,
    redis=None,
) -> list[dict[str, str]]:
    """
    Assign all unassigned conversations in an inbox.

    The caller is responsible for committing the transaction.
    """

    logger.info(
        "[ASSIGNMENT] Checking waiting conversations | inbox=%s",
        inbox_id,
    )

    try:
        waiting_ids = list(
            (
                await db.scalars(
                    select(Conversation.id)
                    .where(
                        Conversation.inbox_id == inbox_id,
                        Conversation.assigned_to_id.is_(None),
                        Conversation.status != "resolved",
                    )
                    .order_by(Conversation.created_at)
                )
            ).all()
        )

        logger.info(
            "[ASSIGNMENT] Waiting conversations found | inbox=%s count=%s ids=%s",
            inbox_id,
            len(waiting_ids),
            [str(cid) for cid in waiting_ids],
        )

        assigned = []

        for conversation_id in waiting_ids:
            logger.info(
                "[ASSIGNMENT] Processing waiting conversation | conversation=%s",
                conversation_id,
            )

            agent_id = await assign_next_agent(
                db=db,
                inbox_id=inbox_id,
                conversation_id=conversation_id,
                redis=redis,
            )

            if agent_id:
                assigned.append(
                    {
                        "conversation_id": str(conversation_id),
                        "agent_id": str(agent_id),
                    }
                )

        logger.info(
            "[ASSIGNMENT] Completed waiting assignment | inbox=%s assigned_count=%s results=%s",
            inbox_id,
            len(assigned),
            assigned,
        )

        return assigned

    except Exception:
        logger.exception(
            "[ASSIGNMENT] Failed processing waiting conversations | inbox=%s",
            inbox_id,
        )
        raise
