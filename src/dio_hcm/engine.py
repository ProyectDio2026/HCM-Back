from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from dio_hcm.catalog import TIME_CODES, Params
from dio_hcm.errors import ApiError
from dio_hcm.money import q2, q4

EARNINGS = {
    "BASIC",
    "TRANSPORT",
    "OVERTIME",
    "OT_NIGHT",
    "RECARGO_NOCTURNO",
    "RECARGO_DOMINICAL",
    "PRIMA",
    "CESANTIAS",
    "INTERES_CESANTIAS",
    "VACACIONES",
}
DEDUCTIONS = {"HEALTH_EE", "PENSION_EE", "RETE_FUENTE"}
EMPLOYER = {"HEALTH_ER", "PENSION_ER", "SENA_ER", "ICBF_ER", "CAJA_ER"}
TAXABLE = {
    "BASIC",
    "OVERTIME",
    "OT_NIGHT",
    "RECARGO_NOCTURNO",
    "RECARGO_DOMINICAL",
    "PRIMA",
    "INTERES_CESANTIAS",
    "VACACIONES",
}
# La hora extra se paga completa. El recargo se suma a la hora ordinaria, que ya está en el básico.
TIME_RULES = {
    "OVERTIME": ("overtime_day_rate", True),
    "OT_NIGHT": ("overtime_night_rate", True),
    "RECARGO_NOCTURNO": ("night_surcharge_rate", False),
    "RECARGO_DOMINICAL": ("sunday_surcharge_rate", False),
}


@dataclass(frozen=True)
class Employment:
    employee_id: str
    employee_master_id: str
    salary_base: Decimal
    hire_date: date
    termination_date: date | None
    contract_start: date
    contract_end: date | None
    vacation_days: Decimal = Decimal("0")


@dataclass(frozen=True)
class LineDraft:
    code: str
    amount: Decimal
    quantity: Decimal | None = None
    rate: Decimal | None = None


@dataclass
class SlipDraft:
    employee_id: str
    employee_master_id: str
    lines: list[LineDraft]
    net: Decimal


@dataclass
class Liquidation:
    slips: list[SlipDraft]
    total_earnings: Decimal
    total_deductions: Decimal
    employee_net: Decimal
    employer_cost: Decimal


def _worked_days(person: Employment, start: date, end: date) -> tuple[int, int]:
    period_days = (end - start).days + 1
    work_start = max(start, person.hire_date, person.contract_start)
    work_end = end
    if person.termination_date is not None:
        work_end = min(work_end, person.termination_date)
    if person.contract_end is not None:
        work_end = min(work_end, person.contract_end)
    if work_end < work_start or period_days <= 0:
        return 0, period_days
    return (work_end - work_start).days + 1, period_days


def _add(lines: list[LineDraft], code: str, amount: Decimal, quantity: Decimal | None, rate: Decimal | None) -> None:
    rounded = q2(amount)
    if rounded == 0:
        return
    lines.append(LineDraft(code, rounded, None if quantity is None else q4(quantity), rate))


def _withhold(lines: list[LineDraft], params: Params) -> None:
    base = sum((line.amount for line in lines if line.code in TAXABLE), Decimal("0"))
    if params.retefuente_brackets:
        for bracket in params.retefuente_brackets:
            if base < bracket.start:
                continue
            if bracket.end is not None and base >= bracket.end:
                continue
            amount = q2(base * bracket.rate - bracket.subtract)
            _add(lines, "RETE_FUENTE", amount if amount > 0 else Decimal("0"), base, bracket.rate)
            return
        return
    if params.retefuente_rate > 0:
        _add(lines, "RETE_FUENTE", base * params.retefuente_rate, base, params.retefuente_rate)


def _close(person: Employment, lines: list[LineDraft], slips: list[SlipDraft]) -> tuple[Decimal, Decimal, Decimal]:
    earnings = sum((line.amount for line in lines if line.code in EARNINGS), Decimal("0"))
    deductions = sum((line.amount for line in lines if line.code in DEDUCTIONS), Decimal("0"))
    employer = sum((line.amount for line in lines if line.code in EMPLOYER), Decimal("0"))
    net = q2(earnings - deductions)
    _add(lines, "NET_PAY", net, None, None)
    slips.append(SlipDraft(person.employee_id, person.employee_master_id, lines, net))
    return earnings, deductions, employer


def _totals(slips: list[SlipDraft], earnings: Decimal, deductions: Decimal, employer: Decimal) -> Liquidation:
    return Liquidation(
        slips=slips,
        total_earnings=q2(earnings),
        total_deductions=q2(deductions),
        employee_net=q2(earnings - deductions),
        employer_cost=q2(earnings + employer),
    )


def _benefit_base(person: Employment, params: Params) -> Decimal:
    transport = Decimal("0")
    if person.salary_base <= params.smmlv * params.transport_max_multiple:
        transport = params.transport_allowance
    return person.salary_base + transport


def _time_lines(person: Employment, lines: list[LineDraft], params: Params, inputs: dict[tuple[str, str], Decimal]) -> Decimal:
    hours_of = {code: inputs.get((person.employee_id, code), Decimal("0")) for code in TIME_CODES}
    if all(hours <= 0 for hours in hours_of.values()):
        return Decimal("0")
    if params.ordinary_hours_month <= 0:
        raise ApiError(409, "PARAM_MISSING", "Las horas ordinarias del mes deben ser mayores que cero")
    hourly = person.salary_base / params.ordinary_hours_month
    extra = Decimal("0")
    for code, (rate_name, full_hour) in TIME_RULES.items():
        hours = hours_of[code]
        if hours <= 0:
            continue
        rate = getattr(params, rate_name)
        factor = (Decimal("1") + rate) if full_hour else rate
        amount = hourly * hours * factor
        _add(lines, code, amount, hours, q4(hourly * factor))
        extra += q2(amount)
    return extra


def _regular(people: list[Employment], start: date, end: date, params: Params, inputs: dict[tuple[str, str], Decimal]) -> Liquidation:
    slips: list[SlipDraft] = []
    total_earnings = Decimal("0")
    total_deductions = Decimal("0")
    employer = Decimal("0")
    for person in people:
        worked, period_days = _worked_days(person, start, end)
        if worked <= 0:
            continue
        fraction = Decimal(worked) / Decimal(period_days)
        basic = q2(person.salary_base * fraction)
        lines: list[LineDraft] = []
        _add(lines, "BASIC", basic, fraction, person.salary_base)
        if person.salary_base <= params.smmlv * params.transport_max_multiple:
            _add(lines, "TRANSPORT", params.transport_allowance * fraction, fraction, params.transport_allowance)
        extra = _time_lines(person, lines, params, inputs)
        cap = q2(params.smmlv * params.ibc_ceiling_multiple)
        ibc_base = basic + extra
        ibc = ibc_base if ibc_base <= cap else cap
        exempt = params.parafiscal_exempt and person.salary_base < params.smmlv * Decimal("10")
        contributions = [
            ("HEALTH_EE", params.health_ee_rate, False),
            ("PENSION_EE", params.pension_ee_rate, False),
            ("HEALTH_ER", params.health_er_rate, exempt),
            ("PENSION_ER", params.pension_er_rate, False),
            ("SENA_ER", params.sena_er_rate, exempt),
            ("ICBF_ER", params.icbf_er_rate, exempt),
            ("CAJA_ER", params.caja_er_rate, False),
        ]
        for code, rate, skipped in contributions:
            if skipped:
                continue
            _add(lines, code, ibc * rate, ibc, rate)
        _withhold(lines, params)
        earned, deducted, company = _close(person, lines, slips)
        total_earnings += earned
        total_deductions += deducted
        employer += company
    return _totals(slips, total_earnings, total_deductions, employer)


def _special(people: list[Employment], start: date, end: date, params: Params, kind: str) -> Liquidation:
    if params.benefit_divisor <= 0 or params.vacation_pay_divisor <= 0:
        raise ApiError(409, "PARAM_MISSING", "El divisor de prestaciones debe ser mayor que cero")
    slips: list[SlipDraft] = []
    total_earnings = Decimal("0")
    total_deductions = Decimal("0")
    for person in people:
        worked, _period_days = _worked_days(person, start, end)
        if worked <= 0:
            continue
        lines: list[LineDraft] = []
        benefit = q2(_benefit_base(person, params) * Decimal(worked) / params.benefit_divisor)
        if kind in {"prima", "final"}:
            _add(lines, "PRIMA", benefit, Decimal(worked), None)
        if kind in {"cesantias", "final"}:
            _add(lines, "CESANTIAS", benefit, Decimal(worked), None)
            interest = benefit * params.cesantias_interest_rate * Decimal(worked) / params.benefit_divisor
            _add(lines, "INTERES_CESANTIAS", interest, Decimal(worked), params.cesantias_interest_rate)
        if kind == "final" and person.vacation_days > 0:
            vacation = person.salary_base * person.vacation_days / params.vacation_pay_divisor
            _add(lines, "VACACIONES", vacation, person.vacation_days, None)
        _withhold(lines, params)
        earned, deducted, _company = _close(person, lines, slips)
        total_earnings += earned
        total_deductions += deducted
    return _totals(slips, total_earnings, total_deductions, Decimal("0"))


def liquidate(
    people: list[Employment],
    start: date,
    end: date,
    params: Params,
    run_kind: str = "regular",
    inputs: dict[tuple[str, str], Decimal] | None = None,
) -> Liquidation:
    if run_kind == "regular":
        return _regular(people, start, end, params, inputs or {})
    if run_kind in {"prima", "cesantias", "final"}:
        return _special(people, start, end, params, run_kind)
    raise ApiError(400, "VALIDATION_ERROR", "El tipo de corrida no existe")
