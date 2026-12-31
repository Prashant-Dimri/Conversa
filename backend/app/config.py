from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Live Chat Support"
    database_url: str = "postgresql+asyncpg://chat:chat@localhost:5432/chat"
    sync_database_url: str = "postgresql+psycopg://chat:chat@localhost:5432/chat"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = "change-this-secret-before-deploying"
    jwt_expire_minutes: int = 60 * 8
    admin_name: str = "Support Admin"
    admin_email: str = "admin@example.com"
    admin_password: str = "ChangeMe123!"
    public_base_url: str = "http://localhost:8080"
    smtp_host: str = "mailpit"
    smtp_port: int = 1025
    email_from: str = "support@example.com"
    max_message_length: int = 2000
    login_attempt_limit: int = 8
    widget_session_limit: int = 20
    visitor_message_limit: int = 30

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
