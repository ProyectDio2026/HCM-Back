"""Autenticación de HCM: solo se entra desde el portal DIO (proyecto Login).

1. El portal firma un token de un solo uso (audiencia "hcm") con SSO_SECRET.
2. HCM-Front lo canjea en POST /v1/hcm/auth/sso: aquí se verifica la firma y se emite
   una sesión propia de HCM, firmada con SESSION_SECRET.
3. Cada petición trae esa sesión en `Authorization: Bearer`. El tenant, el actor y los
   permisos salen del token firmado, nunca de cabeceras que el navegador pueda inventar.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, Request

from dio_hcm.errors import ApiError

ALGORITHM = "HS256"
SESSION_ISSUER = "dio-hcm"
SESSION_AUDIENCE = "hcm-api"

# Permisos de cada rol (los roles los asigna el módulo Permisos del portal).
ROLE_SCOPES: dict[str, list[str]] = {
    "hr_manager": [
        "hcm.employee.read", "hcm.employee.write", "hcm.employee.sensitive_read", "hcm.employee.sensitive_write",
        "hcm.employee.terminate", "hcm.contract.read", "hcm.contract.write", "hcm.leave.read", "hcm.leave.write",
        "hcm.leave.approve", "hcm.payroll.read", "hcm.payroll.write", "hcm.payroll.calculate", "hcm.payroll.approve",
        "hcm.payroll.post", "hcm.payroll.config", "hcm.payroll.lines_read", "hcm.payslip.read",
    ],
    "payroll_analyst": [
        "hcm.employee.read", "hcm.contract.read", "hcm.payroll.read", "hcm.payroll.write",
        "hcm.payroll.calculate", "hcm.payroll.lines_read", "hcm.payslip.read",
    ],
    "payroll_approver": ["hcm.employee.read", "hcm.payroll.read", "hcm.payroll.approve", "hcm.payroll.post"],
    "hcm_readonly": ["hcm.employee.read", "hcm.leave.read", "hcm.payroll.read"],
}


@dataclass(frozen=True)
class Actor:
    tenant_id: str
    user_id: str
    scopes: frozenset[str]
    licensed: frozenset[str]


def _unauthenticated(detail: str) -> ApiError:
    return ApiError(401, "UNAUTHENTICATED", detail)


def decode_portal_token(token: str, sso_secret: str) -> dict:
    """Valida el token de un solo uso que firma el portal Login para HCM."""
    try:
        return jwt.decode(
            token,
            sso_secret,
            algorithms=[ALGORITHM],
            audience="hcm",
            issuer="dio-login",
            options={"require": ["exp", "tenant_id", "actor_id", "role"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise _unauthenticated("El acceso del portal venció: ingresa de nuevo") from exc
    except jwt.InvalidTokenError as exc:
        raise _unauthenticated("Token del portal inválido") from exc


def create_session_token(
    secret: str,
    *,
    tenant_id: str,
    user_id: str,
    scopes: list[str],
    licensed: list[str],
    minutes: int,
    **extra,
) -> str:
    now = datetime.now(timezone.utc)
    claims = {
        "iss": SESSION_ISSUER,
        "aud": SESSION_AUDIENCE,
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
        "tenant_id": tenant_id,
        "sub": user_id,
        "scopes": scopes,
        "licensed": licensed,
        **extra,
    }
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def get_actor(request: Request) -> Actor:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise _unauthenticated("Falta la sesión: ingresa desde el portal DIO")
    settings = request.app.state.settings
    try:
        claims = jwt.decode(
            token,
            settings.session_secret,
            algorithms=[ALGORITHM],
            audience=SESSION_AUDIENCE,
            issuer=SESSION_ISSUER,
            options={"require": ["exp", "sub", "tenant_id"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise _unauthenticated("La sesión venció: ingresa de nuevo desde el portal") from exc
    except jwt.InvalidTokenError as exc:
        raise _unauthenticated("Sesión inválida") from exc
    request.state.tenant_id = str(claims["tenant_id"])
    return Actor(
        tenant_id=str(claims["tenant_id"]),
        user_id=str(claims["sub"]),
        scopes=frozenset(claims.get("scopes") or []),
        licensed=frozenset(claims.get("licensed") or []),
    )


def require(*needed: str, sensitive: bool = False):
    def _require(actor: Actor = Depends(get_actor)) -> Actor:
        if "hcm" not in actor.licensed:
            raise ApiError(403, "MODULE_NOT_LICENSED", "El módulo HCM no está licenciado")
        if not set(needed).issubset(actor.scopes):
            code = "SENSITIVE_SCOPE_DENIED" if sensitive else "SCOPE_DENIED"
            raise ApiError(403, code, "El actor no tiene el permiso requerido")
        return actor

    return _require
