import base64
import hashlib
from dataclasses import dataclass
from pathlib import Path

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


def build_fernet(secret: str) -> Fernet:
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def make_engine(url: str) -> Engine:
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
    return create_engine(url, **kwargs)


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
