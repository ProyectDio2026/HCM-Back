import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from dio_hcm.errors import ApiError
from dio_hcm.models import Idempotency


def request_hash(path: str, payload: dict | None) -> str:
    raw = b"" if payload is None else json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(path.encode() + b"\n" + raw).hexdigest()


def begin(db: Session, tenant_id: str, key: str | None, path: str, payload: dict | None) -> tuple[str, Idempotency | None]:
    if key is None or not key.strip() or len(key) > 200:
        raise ApiError(400, "IDEMPOTENCY_KEY_REQUIRED", "Falta Idempotency-Key")
    digest = request_hash(path, payload)
    found = db.scalar(
        select(Idempotency).where(
            Idempotency.tenant_id == tenant_id,
            Idempotency.idempotency_key == key,
        )
    )
    if found is not None and found.request_hash != digest:
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "La clave de idempotencia ya se usó con otra solicitud")
    return digest, found


def finish(db: Session, tenant_id: str, key: str, digest: str, status: int, body: dict, etag: str | None) -> None:
    db.add(
        Idempotency(
            tenant_id=tenant_id,
            idempotency_key=key,
            request_hash=digest,
            status_code=status,
            response_json=body,
            etag=etag,
        )
    )
