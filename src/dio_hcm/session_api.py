"""Entrada a HCM desde el portal DIO: canje del token del portal por una sesión de HCM."""

from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from dio_hcm.auth import ROLE_SCOPES, create_session_token, decode_portal_token
from dio_hcm.errors import ApiError

router = APIRouter(prefix="/v1/hcm/auth")


class SsoBody(BaseModel):
    token: str = Field(min_length=1, max_length=4096)


def _uuid(value: object) -> str:
    try:
        return str(UUID(str(value)))
    except ValueError as exc:
        raise ApiError(401, "UNAUTHENTICATED", "Token del portal inválido") from exc


@router.post("/sso")
def sso(body: SsoBody, request: Request) -> dict:
    """Verifica la firma del portal y devuelve la sesión de HCM con los permisos del rol."""
    settings = request.app.state.settings
    claims = decode_portal_token(body.token, settings.sso_secret)
    role = str(claims["role"])
    if role not in ROLE_SCOPES:
        raise ApiError(403, "SCOPE_DENIED", "El usuario no tiene un rol de HCM")
    tenant_id = _uuid(claims["tenant_id"])
    user_id = _uuid(claims["actor_id"])
    scopes = ROLE_SCOPES[role]
    name = str(claims.get("name") or "Usuario")
    token = create_session_token(
        settings.session_secret,
        tenant_id=tenant_id,
        user_id=user_id,
        scopes=scopes,
        licensed=["hcm"],
        minutes=settings.session_minutes,
        role=role,
        name=name,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": settings.session_minutes * 60,
        "user": {"name": name, "email": claims.get("email"), "role": role, "tenant_id": tenant_id, "actor_id": user_id},
        "scopes": scopes,
    }
