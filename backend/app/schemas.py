from pydantic import BaseModel, EmailStr, Field, field_validator

from app.config import settings


class LoginInput(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class StaffCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    max_open_chats: int = Field(default=100, ge=1, le=1000)
    inbox_ids: list[str] = Field(default_factory=list)
    all_inboxes: bool = False


class StaffUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    active: bool | None = None
    status: str | None = None
    max_open_chats: int | None = Field(default=None, ge=1, le=1000)
    inbox_ids: list[str] | None = None
    all_inboxes: bool | None = None

    @field_validator("status")
    @classmethod
    def valid_status(cls, value):
        if value is not None and value not in {"online", "busy", "offline"}:
            raise ValueError("Status must be online, busy or offline")
        return value


class InboxCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    website_url: str = Field(min_length=1, max_length=500)
    allowed_origins: list[str] = Field(default_factory=list)
    greeting: str = Field(default="Hi! How can we help?", max_length=500)
    theme_color: str = Field(default="#2563eb", max_length=20)
    auto_assign: bool = True
    enabled: bool = True


class InboxUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    website_url: str | None = Field(default=None, max_length=500)
    allowed_origins: list[str] | None = None
    greeting: str | None = Field(default=None, max_length=500)
    theme_color: str | None = Field(default=None, max_length=20)
    auto_assign: bool | None = None
    enabled: bool | None = None


class FormConfig(BaseModel):
    enabled: bool = True
    fields: list[dict] = Field(default_factory=list)


class VisitorSessionInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    answers: dict[str, str] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be blank")
        return value


class MessageInput(BaseModel):
    body: str = Field(min_length=1, max_length=settings.max_message_length)
    client_message_id: str | None = Field(default=None, max_length=80)

    @field_validator("body")
    @classmethod
    def clean_body(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Message cannot be blank")
        return value


class TransferInput(BaseModel):
    target_staff_id: str
    note: str | None = Field(default=None, max_length=500)


class AssignInput(BaseModel):
    staff_id: str | None = None


class StatusInput(BaseModel):
    status: str

    @field_validator("status")
    @classmethod
    def valid_status(cls, value):
        if value not in {"open", "pending", "resolved"}:
            raise ValueError("Status must be open, pending or resolved")
        return value
