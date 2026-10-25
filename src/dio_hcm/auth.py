from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Request

from dio_hcm.errors import ApiError


@dataclass(frozen=True)
class Actor:
    tenant_id: str
    user_id: str
    scopes: frozenset[str]
    licensed: frozenset[str]


def _uuid(value: str, header: str) -> str:
    try:
        return str(UUID(value))
    except (TypeError, ValueError) as exc:
        raise ApiError(401, "UNAUTHENTICATED", f"La cabecera {header} no es un UUID") from exc


def get_actor(request: Request) -> Actor:
    tenant = request.headers.get("x-tenant-id")
    user = request.headers.get("x-actor-id")
    if not tenant or not user:
        raise ApiError(401, "UNAUTHENTICATED", "Falta la identidad de tenant o de actor")
    tenant_id = _uuid(tenant, "X-Tenant-Id")
    user_id = _uuid(user, "X-Actor-Id")
    request.state.tenant_id = tenant_id
    scopes = frozenset(part for part in request.headers.get("x-scopes", "").split() if part)
    licensed_raw = request.headers.get("x-licensed-modules", "").replace(",", " ")
    licensed = frozenset(part for part in licensed_raw.split() if part)
    return Actor(tenant_id=tenant_id, user_id=user_id, scopes=scopes, licensed=licensed)


def require(*needed: str, sensitive: bool = False):
    def _require(actor: Actor = Depends(get_actor)) -> Actor:
        if "hcm" not in actor.licensed:
            raise ApiError(403, "MODULE_NOT_LICENSED", "El módulo HCM no está licenciado")
        if not set(needed).issubset(actor.scopes):
            code = "SENSITIVE_SCOPE_DENIED" if sensitive else "SCOPE_DENIED"
            raise ApiError(403, code, "El actor no tiene el permiso requerido")
        return actor

    return _require
