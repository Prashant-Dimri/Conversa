from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_staff
from app.models import Staff
from app.schemas import LoginInput
from app.security import create_access_token, verify_password
from app.redis_store import rate_limit

router = APIRouter(prefix="/api", tags=["authentication"])


@router.post("/auth/login")
async def login(data: LoginInput, request: Request, db: AsyncSession = Depends(get_db)):
    redis = request.app.state.redis
    host = request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")
    key = f"login:{host}:{data.email.lower()}"
    try:
        attempts = int(await redis.get(key) or 0)
    except Exception:
        attempts = 0
    if attempts >= settings.login_attempt_limit:
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again in five minutes.")

    staff = await db.scalar(select(Staff).where(Staff.email == data.email.lower()))
    if not staff or not staff.active or not verify_password(data.password, staff.password_hash):
        await rate_limit(redis, key, limit=settings.login_attempt_limit, seconds=300)
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    try:
        await redis.delete(key)
    except Exception:
        pass
    return {
        "access_token": create_access_token(staff.id, staff.role),
        "token_type": "bearer",
        "staff": {"id": staff.id, "name": staff.name, "email": staff.email, "role": staff.role},
    }


@router.get("/me")
async def me(staff: Staff = Depends(get_current_staff)):
    return {
        "id": staff.id,
        "name": staff.name,
        "email": staff.email,
        "role": staff.role,
        "status": staff.status,
        "all_inboxes": staff.all_inboxes,
    }
