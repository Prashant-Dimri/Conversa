import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError

from app.config import settings

password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, ValueError):
        return False


def create_access_token(staff_id: str, role: str) -> str:
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    return jwt.encode({"sub": staff_id, "role": role, "exp": expires}, settings.jwt_secret, algorithm="HS256")


def read_access_token(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])


def create_visitor_token(conversation_id: str) -> str:
    expires = datetime.now(timezone.utc) + timedelta(days=7)
    return jwt.encode(
        {"sub": conversation_id, "type": "visitor", "jti": secrets.token_urlsafe(16), "exp": expires},
        settings.jwt_secret,
        algorithm="HS256",
    )


def read_visitor_token(token: str, conversation_id: str) -> bool:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
        return payload.get("type") == "visitor" and payload.get("sub") == conversation_id
    except Exception:
        return False


def hash_visitor_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def check_visitor_token(token: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_visitor_token(token), stored_hash)
