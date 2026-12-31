import pytest
from sqlalchemy import select

from app.assignment import assign_next_agent
from app.models import ActivityEvent, Conversation, Inbox, Staff


@pytest.mark.asyncio
async def test_login_returns_staff_token(test_env):
    response = await test_env["client"].post("/api/auth/login", json={
        "email": "admin@test.com", "password": "Password123!"
    })
    assert response.status_code == 200
    assert response.json()["staff"]["role"] == "admin"
    assert response.json()["access_token"]


@pytest.mark.asyncio
async def test_agent_cannot_open_an_inbox_without_access(test_env):
    response = await test_env["client"].get(
        f"/api/conversations/{test_env['ids']['conversation_id']}",
        headers={"Authorization": f"Bearer {test_env['agent_token']}"},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_visitor_token_cannot_read_another_visitor_chat(test_env):
    response = await test_env["client"].get(
        f"/api/widget/conversations/{test_env['ids']['conversation_id']}/messages",
        headers={"Authorization": f"Bearer {test_env['ids']['visitor_token_a']}"},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_round_robin_moves_between_eligible_agents(test_env):
    ids = test_env["ids"]
    async with test_env["Session"]() as db:
        conversations = []
        for index in range(6):
            item = Conversation(
                inbox_id=ids["inbox_a_id"], visitor_name=f"Visitor {index}",
                visitor_token_hash="unused", form_answers={},
            )
            db.add(item)
            conversations.append(item)
        await db.flush()
        assigned = []
        for item in conversations:
            assigned.append(await assign_next_agent(db, ids["inbox_a_id"], item.id))
        await db.commit()
    assert assigned.count(ids["agent_a_id"]) == 3
    assert assigned.count(ids["agent_b_id"]) == 3


@pytest.mark.asyncio
async def test_transfer_to_admin_is_allowed(test_env):
    response = await test_env["client"].post(
        f"/api/conversations/{test_env['ids']['conversation_a_id']}/transfer",
        headers={"Authorization": f"Bearer {test_env['admin_token']}"},
        json={"target_staff_id": test_env["ids"]["admin_id"], "note": "Escalation"},
    )
    # Admin is a valid transfer target and remains the assigned staff member.
    assert response.status_code == 200
    assert response.json()["assigned_to_id"] == test_env["ids"]["admin_id"]


@pytest.mark.asyncio
async def test_transfer_to_inaccessible_agent_is_rejected(test_env):
    # Agent A can open inbox A, but cannot transfer that chat to a staff member without inbox A access.
    async with test_env["Session"]() as db:
        other = Staff(name="Restricted", email="restricted@test.com", password_hash="unused", role="agent", status="online")
        db.add(other)
        await db.commit()
        other_id = other.id
    response = await test_env["client"].post(
        f"/api/conversations/{test_env['ids']['conversation_a_id']}/transfer",
        headers={"Authorization": f"Bearer {test_env['agent_token']}"},
        json={"target_staff_id": other_id, "note": "Try transfer"},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_allowed_origin_is_checked_by_server(test_env):
    response = await test_env["client"].get(
        "/api/widget/key-a/config", headers={"Origin": "https://attacker.example"}
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_visitor_history_rejects_an_unapproved_origin(test_env):
    ids = test_env["ids"]
    response = await test_env["client"].get(
        f"/api/widget/conversations/{ids['conversation_a_id']}/messages",
        headers={
            "Authorization": f"Bearer {ids['visitor_token_a']}",
            "Origin": "https://attacker.example",
        },
    )
    assert response.status_code == 403
