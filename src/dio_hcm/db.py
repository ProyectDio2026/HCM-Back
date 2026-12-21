import base64
import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy import exc as exc_mod
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


def build_fernet(secret: str) -> Fernet:
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def make_engine(url: str, schema: str | None = None) -> Engine:
    kwargs: dict = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in {"sqlite://", "sqlite:///:memory:"}:
            kwargs["poolclass"] = StaticPool
        else:
            raw = url.removeprefix("sqlite:///")
            if raw != ":memory:":
                parent = Path(raw).parent
                if str(parent) not in {"", "."}:
                    parent.mkdir(parents=True, exist_ok=True)
    if url.startswith("postgresql"):
        kwargs.update(pool_size=10, max_overflow=10, pool_recycle=1800)
    engine = create_engine(url, **kwargs)
    if schema:
        _use_schema(engine, schema)
    ping_if_idle(engine)
    return engine


def ping_if_idle(engine: Engine, idle_seconds: float = 60) -> None:
    """Comprueba la conexión solo si estuvo inactiva un rato.

    `pool_pre_ping` hace un SELECT 1 en cada petición, que contra una base remota
    cuesta una ida y vuelta completa. Aquí solo se paga cuando la conexión lleva
    más de `idle_seconds` sin usarse (cuando el pooler pudo haberla cerrado).
    """
    if engine.dialect.name != "postgresql":
        return

    @event.listens_for(engine, "checkin")
    def _on_checkin(_dbapi_connection, record) -> None:
        record.info["idle_since"] = time.monotonic()

    @event.listens_for(engine, "checkout")
    def _on_checkout(dbapi_connection, record, _proxy) -> None:
        idle_since = record.info.get("idle_since")
        if idle_since is None or time.monotonic() - idle_since < idle_seconds:
            return
        try:
            autocommit = dbapi_connection.autocommit
            dbapi_connection.autocommit = True  # sin BEGIN: una sola ida y vuelta
            with dbapi_connection.cursor() as cursor:
                cursor.execute("SELECT 1")
            dbapi_connection.autocommit = autocommit
        except Exception as exc:  # conexión muerta: el pool abre otra
            raise exc_mod.DisconnectionError() from exc


def _use_schema(engine: Engine, schema: str) -> None:
    """Fija el search_path de cada conexión nueva al esquema de HCM."""
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
        raise ValueError(f"Nombre de esquema no válido: {schema!r}")

    @event.listens_for(engine, "connect")
    def _set_search_path(dbapi_connection, _record) -> None:
        autocommit = dbapi_connection.autocommit
        dbapi_connection.autocommit = True
        with dbapi_connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
            cursor.execute(f'SET search_path TO "{schema}"')
        dbapi_connection.autocommit = autocommit


def make_session_factory(engine: Engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def align_schema(engine: Engine) -> None:
    from dio_hcm.models import Base

    Base.metadata.create_all(engine)
    inspector = inspect(engine)
    if "hcm_payroll_run" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("hcm_payroll_run")}
    if "run_kind" in columns:
        return
    with engine.begin() as connection:
        connection.execute(
            text("ALTER TABLE hcm_payroll_run ADD COLUMN run_kind VARCHAR(20) NOT NULL DEFAULT 'regular'")
        )


def bind_tenant(db: Session, tenant_id: str) -> None:
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        db.execute(text("SELECT set_config('dio.tenant_id', :tenant, true)"), {"tenant": tenant_id})
