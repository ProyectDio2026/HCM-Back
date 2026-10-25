"""Catálogo semilla de Colombia y parámetros de referencia.

Los valores salariales son parámetros del tenant, no una tabla legal cerrada.
La semilla carga el salario mínimo y el auxilio de transporte fijados para 2026
por los decretos 1469 y 1470 de 2025. El tenant puede reemplazar la vigencia.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

SEED_EFFECTIVE_FROM = date(2026, 1, 1)

# Decreto 1469 de 2025 y Decreto 1470 de 2025.
PARAM_DEFAULTS: dict[str, object] = {
    "smmlv": "1750905",
    "transport_allowance": "249095",
    "transport_max_multiple": "2",
    "health_ee_rate": "0.04",
    "pension_ee_rate": "0.04",
    "health_er_rate": "0.085",
    "pension_er_rate": "0.12",
    "sena_er_rate": "0.02",
    "icbf_er_rate": "0.03",
    "caja_er_rate": "0.04",
    "parafiscal_exempt": False,
    "ibc_ceiling_multiple": "25",
    "vacation_days_year": "15",
    "require_dual_approve": False,
    "dian_ne_enabled": False,
    "retefuente_rate": "0",
    "retefuente_brackets": [],
    "ordinary_hours_month": "182",
    "overtime_day_rate": "0.25",
    "overtime_night_rate": "0.75",
    "night_surcharge_rate": "0.35",
    "sunday_surcharge_rate": "0.90",
    "cesantias_interest_rate": "0.12",
    "benefit_divisor": "360",
    "vacation_pay_divisor": "30",
}

BOOL_KEYS = frozenset({"parafiscal_exempt", "require_dual_approve", "dian_ne_enabled"})
BRACKET_KEY = "retefuente_brackets"
TIME_CODES = ("OVERTIME", "OT_NIGHT", "RECARGO_NOCTURNO", "RECARGO_DOMINICAL")
RUN_KINDS = ("regular", "prima", "cesantias", "final")

REQUIRED_PARAMS = tuple(PARAM_DEFAULTS)


@dataclass(frozen=True)
class ElementSpec:
    code: str
    name: str
    element_class: str
    calc_method: str
    taxable: bool


ELEMENT_SPECS: tuple[ElementSpec, ...] = (
    ElementSpec("BASIC", "Salario básico", "earning", "formula_ref", True),
    ElementSpec("TRANSPORT", "Auxilio de transporte", "earning", "formula_ref", False),
    ElementSpec("OVERTIME", "Hora extra diurna", "earning", "formula_ref", True),
    ElementSpec("OT_NIGHT", "Hora extra nocturna", "earning", "formula_ref", True),
    ElementSpec("RECARGO_NOCTURNO", "Recargo nocturno", "earning", "formula_ref", True),
    ElementSpec("RECARGO_DOMINICAL", "Recargo dominical o festivo", "earning", "formula_ref", True),
    ElementSpec("PRIMA", "Prima de servicios", "earning", "formula_ref", True),
    ElementSpec("CESANTIAS", "Cesantías", "earning", "formula_ref", False),
    ElementSpec("INTERES_CESANTIAS", "Intereses de cesantías", "earning", "formula_ref", True),
    ElementSpec("VACACIONES", "Vacaciones", "earning", "formula_ref", True),
    ElementSpec("HEALTH_EE", "Salud empleado", "deduction", "percent", False),
    ElementSpec("PENSION_EE", "Pensión empleado", "deduction", "percent", False),
    ElementSpec("HEALTH_ER", "Salud empleador", "employer_contrib", "percent", False),
    ElementSpec("PENSION_ER", "Pensión empleador", "employer_contrib", "percent", False),
    ElementSpec("SENA_ER", "SENA", "employer_contrib", "percent", False),
    ElementSpec("ICBF_ER", "ICBF", "employer_contrib", "percent", False),
    ElementSpec("CAJA_ER", "Caja de compensación", "employer_contrib", "percent", False),
    ElementSpec("RETE_FUENTE", "Retención en la fuente", "deduction", "formula_ref", False),
    ElementSpec("NET_PAY", "Neto a pagar", "info", "formula_ref", False),
)


@dataclass(frozen=True)
class Bracket:
    start: Decimal
    end: Decimal | None
    rate: Decimal
    subtract: Decimal


@dataclass(frozen=True)
class Params:
    smmlv: Decimal
    transport_allowance: Decimal
    transport_max_multiple: Decimal
    health_ee_rate: Decimal
    pension_ee_rate: Decimal
    health_er_rate: Decimal
    pension_er_rate: Decimal
    sena_er_rate: Decimal
    icbf_er_rate: Decimal
    caja_er_rate: Decimal
    parafiscal_exempt: bool
    ibc_ceiling_multiple: Decimal
    vacation_days_year: Decimal
    require_dual_approve: bool
    dian_ne_enabled: bool
    retefuente_rate: Decimal
    retefuente_brackets: tuple[Bracket, ...]
    ordinary_hours_month: Decimal
    overtime_day_rate: Decimal
    overtime_night_rate: Decimal
    night_surcharge_rate: Decimal
    sunday_surcharge_rate: Decimal
    cesantias_interest_rate: Decimal
    benefit_divisor: Decimal
    vacation_pay_divisor: Decimal

    @classmethod
    def from_mapping(cls, raw: dict[str, object]) -> "Params":
        def dec(key: str) -> Decimal:
            return Decimal(str(raw[key]))

        def flag(key: str) -> bool:
            value = raw[key]
            if isinstance(value, str):
                return value.strip().lower() in {"1", "true", "yes"}
            return bool(value)

        return cls(
            smmlv=dec("smmlv"),
            transport_allowance=dec("transport_allowance"),
            transport_max_multiple=dec("transport_max_multiple"),
            health_ee_rate=dec("health_ee_rate"),
            pension_ee_rate=dec("pension_ee_rate"),
            health_er_rate=dec("health_er_rate"),
            pension_er_rate=dec("pension_er_rate"),
            sena_er_rate=dec("sena_er_rate"),
            icbf_er_rate=dec("icbf_er_rate"),
            caja_er_rate=dec("caja_er_rate"),
            parafiscal_exempt=flag("parafiscal_exempt"),
            ibc_ceiling_multiple=dec("ibc_ceiling_multiple"),
            vacation_days_year=dec("vacation_days_year"),
            require_dual_approve=flag("require_dual_approve"),
            dian_ne_enabled=flag("dian_ne_enabled"),
            retefuente_rate=dec("retefuente_rate"),
            retefuente_brackets=_brackets(raw.get(BRACKET_KEY)),
            ordinary_hours_month=dec("ordinary_hours_month"),
            overtime_day_rate=dec("overtime_day_rate"),
            overtime_night_rate=dec("overtime_night_rate"),
            night_surcharge_rate=dec("night_surcharge_rate"),
            sunday_surcharge_rate=dec("sunday_surcharge_rate"),
            cesantias_interest_rate=dec("cesantias_interest_rate"),
            benefit_divisor=dec("benefit_divisor"),
            vacation_pay_divisor=dec("vacation_pay_divisor"),
        )


def _brackets(value: object) -> tuple[Bracket, ...]:
    if value in (None, "", []):
        return ()
    if not isinstance(value, list):
        raise ValueError("retefuente_brackets")
    parsed: list[Bracket] = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("retefuente_brackets")
        end = item.get("to")
        parsed.append(
            Bracket(
                start=Decimal(str(item["from"])),
                end=None if end in (None, "") else Decimal(str(end)),
                rate=Decimal(str(item["rate"])),
                subtract=Decimal(str(item.get("subtract", "0"))),
            )
        )
    return tuple(sorted(parsed, key=lambda row: row.start))
