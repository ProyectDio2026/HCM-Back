import weakref
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from dio_hcm.catalog import ELEMENT_SPECS, PARAM_DEFAULTS, REQUIRED_PARAMS, SEED_EFFECTIVE_FROM, Params
from dio_hcm.errors import ApiError
from dio_hcm.models import PayElement, PayrollParam


# Tenants cuya semilla ya está completa, por motor de base de datos. Evita dos consultas
# en cada petición de nómina. Solo se marca cuando no faltó nada: si la semilla se
# insertó en una transacción que luego se revierte, se vuelve a revisar.
_seeded: "weakref.WeakKeyDictionary[object, set[str]]" = weakref.WeakKeyDictionary()


def ensure_seed(db: Session, tenant_id: str) -> None:
    bind = db.get_bind()
    if tenant_id in _seeded.get(bind, ()):
        return
    complete = True
    codes = set(
        db.scalars(select(PayElement.code).where(PayElement.tenant_id == tenant_id)).all()
    )
    for spec in ELEMENT_SPECS:
        if spec.code in codes:
            continue
        complete = False
        db.add(
            PayElement(
                tenant_id=tenant_id,
                code=spec.code,
                name=spec.name,
                element_class=spec.element_class,
                calc_method=spec.calc_method,
                taxable=spec.taxable,
                status="active",
            )
        )
    present = set(
        db.scalars(select(PayrollParam.key).where(PayrollParam.tenant_id == tenant_id)).all()
    )
    for key, value in PARAM_DEFAULTS.items():
        if key in present:
            continue
        complete = False
        db.add(
            PayrollParam(
                tenant_id=tenant_id,
                key=key,
                value_json=value,
                effective_from=SEED_EFFECTIVE_FROM,
            )
        )
    db.flush()
    if complete:
        _seeded.setdefault(bind, set()).add(tenant_id)


def params_for(db: Session, tenant_id: str, on_date: date) -> Params:
    ensure_seed(db, tenant_id)
    rows = db.scalars(select(PayrollParam).where(PayrollParam.tenant_id == tenant_id)).all()
    chosen: dict[str, PayrollParam] = {}
    for row in rows:
        if row.effective_from > on_date:
            continue
        if row.effective_to is not None and row.effective_to < on_date:
            continue
        current = chosen.get(row.key)
        if current is None or row.effective_from > current.effective_from:
            chosen[row.key] = row
    if any(key not in chosen for key in REQUIRED_PARAMS):
        raise ApiError(409, "PARAM_MISSING", "No hay parámetros de nómina vigentes para el periodo")
    try:
        return Params.from_mapping({key: chosen[key].value_json for key in REQUIRED_PARAMS})
    except (ArithmeticError, ValueError, KeyError, TypeError) as exc:
        raise ApiError(409, "PARAM_MISSING", "Un parámetro de nómina vigente no se puede leer") from exc
