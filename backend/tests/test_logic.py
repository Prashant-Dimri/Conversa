import pytest

from app.assignment import next_agent_id
from app.security import create_visitor_token, hash_password, read_visitor_token, verify_password
from app.validation import origin_is_allowed, validate_form_answers


def test_origin_allowlist_matches_exact_site():
    allowed = ["https://store.example.com/"]
    assert origin_is_allowed("https://store.example.com", allowed)
    assert not origin_is_allowed("https://evil.example.com", allowed)
    assert not origin_is_allowed(None, allowed)


def test_required_and_dropdown_form_values_are_checked():
    fields = [
        {"name": "email", "label": "Email", "type": "email", "required": True},
        {"name": "topic", "label": "Topic", "type": "dropdown", "required": True, "options": ["Sales", "Support"]},
    ]
    assert validate_form_answers(fields, {"email": "not-an-email", "topic": "Unknown"})
    assert validate_form_answers(fields, {"email": "person@example.com", "topic": "Support"}) == []


def test_visitor_token_is_bound_to_one_conversation():
    token = create_visitor_token("conversation-a")
    assert read_visitor_token(token, "conversation-a")
    assert not read_visitor_token(token, "conversation-b")


def test_password_hash_is_not_the_original_password():
    hashed = hash_password("PlainPassword123!")
    assert hashed != "PlainPassword123!"
    assert verify_password("PlainPassword123!", hashed)
    assert not verify_password("another-password", hashed)


def test_round_robin_wraps_after_last_agent():
    ids = ["agent-a", "agent-b", "agent-c"]
    assert [next_agent_id(ids, last) for last in [None, "agent-a", "agent-b", "agent-c"]] == [
        "agent-a", "agent-b", "agent-c", "agent-a"
    ]
    assert next_agent_id([], None) is None
