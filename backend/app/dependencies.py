from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import InboxAccess, Staff
from app.security import read_access_token

bearer = HTTPBearer(auto_error=False)


async def get_current_staff(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> Staff:
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Login required")
    try:
        payload = read_access_token(credentials.credentials)
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    staff = await db.get(Staff, payload.get("sub"))
    if not staff or not staff.active or staff.role != payload.get("role"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account is not active")
    return staff


async def require_admin(staff: Staff = Depends(get_current_staff)) -> Staff:
    if staff.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return staff


async def can_access_inbox(db: AsyncSession, staff: Staff, inbox_id: str) -> bool:
    if staff.role == "admin" or staff.all_inboxes:
        return True
    result = await db.scalar(
        select(InboxAccess.id).where(
            InboxAccess.staff_id == staff.id, InboxAccess.inbox_id == inbox_id
        )
    )
    return result is not None


async def require_inbox_access(db: AsyncSession, staff: Staff, inbox_id: str):
    if not await can_access_inbox(db, staff, inbox_id):
        raise HTTPException(status_code=403, detail="You do not have access to this inbox")
