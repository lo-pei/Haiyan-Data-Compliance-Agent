from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """全局配置，环境变量统一使用 IDCA_ 前缀。"""

    model_config = SettingsConfigDict(env_prefix="IDCA_", env_file=".env", extra="ignore")

    app_name: str = "IDCA 智能数据合规 Agent"
    env: str = "dev"
    # single=私有化单租户，multi=SaaS 多租户
    edition: str = "single"
    # 开发默认 SQLite；生产由环境变量指向 postgresql+asyncpg://
    database_url: str = "sqlite+aiosqlite:///./var/idca.db"
    storage_root: Path = Path("./var/storage")
    max_upload_mb: int = 200
    default_tenant_id: str = "00000000-0000-0000-0000-000000000001"


@lru_cache
def get_settings() -> Settings:
    return Settings()
