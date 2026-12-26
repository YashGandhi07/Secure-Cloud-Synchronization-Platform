"""Settings from PLATFORM_* environment variables. Nothing here has a usable default secret."""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PLATFORM_", extra="ignore")

    env: str = Field("development", pattern="^(development|staging|production)$")
    version: str = "dev"
    issuer: str = "http://127.0.0.1:8090"
    database_url: str                       # role platform_api
    signing_key: str                        # base64 of a PEM Ed25519 private key
    data_key: str                           # base64 of 32 bytes: encrypts TOTP secrets
    hmac_key: str = Field(min_length=32)    # keys hashes of codes, tokens and client addresses
    access_minutes: int = 15
    refresh_days: int = 30
    admin_mfa_hours: int = 12
    object_store: str = "/objects"          # a folder, or https://<account>.blob.core.windows.net/<container>
    user_quota_mb: int = 200                # files per person, across applications
    trust_gateway: bool = False             # read the client address the gateway sets; only when nothing else can reach us
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_tls: bool = True
    mail_from: str = ""


class WorkerSettings(BaseSettings):
    """Only the worker holds these: the API container never has the owner credentials or the backup key."""
    model_config = SettingsConfigDict(env_prefix="PLATFORM_", extra="ignore")

    owner_url: str
    backup_key: str                         # base64 of 32 bytes
    backup_databases: str = "platform"      # comma separated, on the same server
    backup_dir: str = "/backups"
    backup_keep: int = 14
    backup_hours: int = 24
    drill_hours: int = 24 * 7
    object_store: str = "/objects"
    backup_container_url: str = ""          # https://<account>.blob.core.windows.net/<container>
    alert_to: str = ""
    host_name: str = "platform-host"
    check_seconds: int = 30
    azure_subscription: str = ""
    monthly_budget: float = 0


@lru_cache
def settings() -> Settings:
    return Settings()
