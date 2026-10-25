from dataclasses import dataclass

from cryptography.fernet import Fernet
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from dio_hcm.auth import Actor, get_actor
from dio_hcm.db import bind_tenant
from dio_hcm.ports import LocalErp, LocalMdm


@dataclass
class Ctx:
    db: Session
    actor: Actor
    mdm: LocalMdm
    erp: LocalErp
    fernet: Fernet
    correlation_id: str
    request: Request


def get_ctx(request: Request, actor: Actor = Depends(get_actor)):
    factory = request.app.state.session_factory
    db = factory()
    try:
        bind_tenant(db, actor.tenant_id)
        yield Ctx(
            db=db,
            actor=actor,
            mdm=request.app.state.mdm,
            erp=request.app.state.erp,
            fernet=request.app.state.fernet,
            correlation_id=request.state.request_id,
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
