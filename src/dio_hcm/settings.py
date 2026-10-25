from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HCM_", extra="ignore")

    database_url: str = "sqlite:///./var/hcm.db"
    data_key: str = "dio-hcm-dev-data-key"
    auth_mode: str = "dev"
