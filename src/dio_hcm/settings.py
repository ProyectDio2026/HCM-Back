from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HCM_", extra="ignore")

    database_url: str = "sqlite:///./var/hcm.db"
    # Solo PostgreSQL: contraseña aparte de la URL (no hace falta escaparla)
    # y esquema donde viven las tablas (en Supabase: "hcm").
    database_password: str = ""
    database_schema: str = ""
    # Clave para cifrar los datos sensibles (salario, cuenta). Obligatoria y sin valor en el código:
    # local y producción comparten la base, así que deben usar la misma.
    data_key: str
    # Clave compartida con el portal Login (SSO_SECRET allá): verifica su firma.
    sso_secret: str
    # Clave propia de HCM para firmar sus sesiones.
    session_secret: str
    session_minutes: int = 480

    def resolved_database_url(self) -> str:
        if not self.database_password or not self.database_url.startswith("postgresql"):
            return self.database_url
        url = make_url(self.database_url).set(password=self.database_password)
        return url.render_as_string(hide_password=False)

    def resolved_schema(self) -> str | None:
        if not self.database_url.startswith("postgresql"):
            return None
        return self.database_schema or None
