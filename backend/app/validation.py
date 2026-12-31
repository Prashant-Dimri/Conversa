import re
from urllib.parse import urlparse


FIELD_TYPES = {"text", "email", "phone", "dropdown", "textarea"}


def normalize_origin(value: str | None) -> str:
    return (value or "").strip().rstrip("/").lower()


def origin_is_allowed(origin: str | None, allowed_origins: list[str]) -> bool:
    candidate = normalize_origin(origin)
    if not candidate:
        return False
    return candidate in {normalize_origin(item) for item in allowed_origins}


def validate_form_answers(fields: list[dict], answers: dict[str, str]) -> list[str]:
    errors = []
    for field in fields:
        key = field.get("name")
        label = field.get("label") or key or "Field"
        field_type = field.get("type", "text")
        if not key or field_type not in FIELD_TYPES:
            errors.append(f"The form field '{label}' is not configured correctly")
            continue

        value = (answers.get(key) or "").strip()
        if field.get("required") and not value:
            errors.append(f"{label} is required")
            continue
        if not value:
            continue
        if field_type == "email" and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            errors.append(f"{label} must be a valid email address")
        if field_type == "dropdown" and value not in field.get("options", []):
            errors.append(f"Choose a valid option for {label}")
    return errors
