from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_FRONTEND_ORIGIN = "https://hubspot-integration-theta.vercel.app"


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
    frontend_origin: str = DEFAULT_FRONTEND_ORIGIN
    hubspot_scopes: str = "oauth crm.objects.contacts.read crm.schemas.contacts.read"
    db_pool_max_size: int = Field(default=3, ge=1)
    internal_api_key: SecretStr
    token_encryption_key: SecretStr
    demo_mode: bool = False
