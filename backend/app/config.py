from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str
    hubspot_client_id: str
    hubspot_client_secret: SecretStr
    hubspot_redirect_uri: str
    frontend_origin: str
    hubspot_scopes: str = "oauth crm.objects.contacts.read crm.schemas.contacts.read"
    db_pool_max_size: int = Field(default=3, ge=1)
    internal_api_key: SecretStr
    token_encryption_key: SecretStr
    demo_mode: bool = False

    @field_validator("hubspot_redirect_uri")
    @classmethod
    def validate_hubspot_redirect_uri(cls, value: str) -> str:
        parsed = urlparse(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.path != "/oauth/callback"
        ):
            raise ValueError(
                "HUBSPOT_REDIRECT_URI must be an absolute HTTP(S) URL "
                "ending in /oauth/callback."
            )
        return value

    @field_validator("frontend_origin")
    @classmethod
    def validate_frontend_origin(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(
                "FRONTEND_ORIGIN must be an absolute HTTP(S) origin."
            )
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            raise ValueError(
                "FRONTEND_ORIGIN must not include a path, query, or fragment."
            )
        return value.rstrip("/")
