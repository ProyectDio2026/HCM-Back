from uuid import uuid4

from sqlalchemy.orm import Session

from dio_hcm.auth import Actor
from dio_hcm.models import AuditLog, OutboxEvent
from dio_hcm.money import iso_dt, utcnow


def publish(db: Session, actor: Actor, event_type: str, data: dict, correlation_id: str) -> None:
    event_id = str(uuid4())
    payload = {
        "id": event_id,
        "source": "urn:dio:hcm",
        "type": event_type,
        "time": iso_dt(utcnow()),
        "tenant_id": actor.tenant_id,
        "dataschema": f"urn:dio:schemas:events:{event_type}",
        "data": data,
        "correlation_id": correlation_id,
    }
    db.add(
        OutboxEvent(
            id=event_id,
            tenant_id=actor.tenant_id,
            event_type=event_type,
            payload=payload,
        )
    )


def audit(db: Session, actor: Actor, action: str, entity: str, entity_id: str) -> None:
    db.add(
        AuditLog(
            tenant_id=actor.tenant_id,
            action=action,
            entity=entity,
            entity_id=entity_id,
            actor_id=actor.user_id,
        )
    )
