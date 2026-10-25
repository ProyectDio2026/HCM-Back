import json
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import and_, delete, or_, select

from dio_hcm.catalog import BOOL_KEYS, BRACKET_KEY, PARAM_DEFAULTS, TIME_CODES
from dio_hcm.deps import Ctx
from dio_hcm.engine import Employment, liquidate
from dio_hcm.errors import ApiError
from dio_hcm.events import audit, publish
from dio_hcm.models import (
    Contract,
    Employee,
    LeaveBalance,
    PayElement,
    PayrollGlMap,
    PayrollInput,
    PayrollLine,
    PayrollParam,
    PayrollPeriod,
    PayrollRun,
    Payslip,
)
from dio_hcm.money import iso_date, money_str, utcnow
from dio_hcm.ports import ErpRejected
from dio_hcm.present import element_out, line_out, page, payslip_out, period_out, run_out
from dio_hcm.schemas import GlMapWrite, InputsWrite, ParamsWrite, PayElementWrite, PeriodWrite, RunWrite
from dio_hcm.seed import ensure_seed, params_for

ZERO = {
    "total_earnings": "0",
    "total_deductions": "0",
    "employee_net": "0",
    "employer_cost": "0",
}
PERIOD_RANK = {
    "open": 0,
    "calculating": 1,
    "calculated": 2,
    "approved": 3,
    "posted": 4,
    "closed": 5,
}


def list_elements(ctx: Ctx, limit: int) -> dict:
    ensure_seed(ctx.db, ctx.actor.tenant_id)
    rows = ctx.db.scalars(
        select(PayElement)
        .where(PayElement.tenant_id == ctx.actor.tenant_id)
        .order_by(PayElement.code)
        .limit(limit + 1)
    ).all()
    return page(rows, limit, element_out, lambda row: (utcnow(), row.id))


def create_element(ctx: Ctx, body: PayElementWrite) -> dict:
    ensure_seed(ctx.db, ctx.actor.tenant_id)
    exists = ctx.db.scalar(
        select(PayElement).where(
            PayElement.tenant_id == ctx.actor.tenant_id,
            PayElement.code == body.code,
        )
    )
    if exists is not None:
        raise ApiError(409, "CONFLICT", "Ya existe un concepto con ese código")
    row = PayElement(
        tenant_id=ctx.actor.tenant_id,
        code=body.code,
        name=body.name,
        element_class=body.element_class,
        calc_method=body.calc_method,
        taxable=body.taxable,
        status="active",
    )
    ctx.db.add(row)
    ctx.db.flush()
    audit(ctx.db, ctx.actor, "pay_element.created", "pay_element", row.id)
    return element_out(row)


def list_periods(ctx: Ctx, limit: int) -> dict:
    rows = ctx.db.scalars(
        select(PayrollPeriod)
        .where(PayrollPeriod.tenant_id == ctx.actor.tenant_id)
        .order_by(PayrollPeriod.start_date.desc(), PayrollPeriod.id)
        .limit(limit + 1)
    ).all()
    visible = rows[:limit]
    body = {"items": [period_out(row) for row in visible]}
    if len(rows) > limit:
        body["next_cursor"] = visible[-1].id
    return body


def create_period(ctx: Ctx, body: PeriodWrite) -> dict:
    if body.end_date < body.start_date:
        raise ApiError(400, "VALIDATION_ERROR", "El periodo termina antes de empezar")
    row = PayrollPeriod(
        tenant_id=ctx.actor.tenant_id,
        legal_entity_master_id=str(body.legal_entity_master_id),
        code=body.code,
        start_date=body.start_date,
        end_date=body.end_date,
        pay_date=body.pay_date,
        status="open",
    )
    ctx.db.add(row)
    ctx.db.flush()
    return period_out(row)


def list_runs(ctx: Ctx, limit: int) -> dict:
    rows = ctx.db.scalars(
        select(PayrollRun)
        .where(PayrollRun.tenant_id == ctx.actor.tenant_id, PayrollRun.deleted_at.is_(None))
        .order_by(PayrollRun.created_at, PayrollRun.id)
        .limit(limit + 1)
    ).all()
    return page(rows, limit, run_out, lambda row: (row.created_at, row.id))


def create_run(ctx: Ctx, body: RunWrite) -> dict:
    period = _period(ctx, str(body.period_id))
    if str(body.legal_entity_master_id) != period.legal_entity_master_id:
        raise ApiError(400, "VALIDATION_ERROR", "La entidad legal no coincide con el periodo")
    if period.status == "closed":
        raise ApiError(409, "PERIOD_NOT_OPEN", "El periodo de nómina no está abierto")
    existing = ctx.db.scalar(
        select(PayrollRun).where(
            PayrollRun.tenant_id == ctx.actor.tenant_id,
            PayrollRun.period_id == period.id,
            PayrollRun.run_kind == body.run_kind,
            PayrollRun.status != "void",
        )
    )
    if existing is not None:
        raise ApiError(409, "CONFLICT", "El periodo ya tiene una corrida de ese tipo")
    now = utcnow()
    row = PayrollRun(
        tenant_id=ctx.actor.tenant_id,
        period_id=period.id,
        legal_entity_master_id=period.legal_entity_master_id,
        status="draft",
        run_kind=body.run_kind,
        dian_ne_status="none",
        aggregate_totals=dict(ZERO),
        version=1,
        created_at=now,
        updated_at=now,
        created_by=ctx.actor.user_id,
        updated_by=ctx.actor.user_id,
    )
    ctx.db.add(row)
    ctx.db.flush()
    return run_out(row)


def calculate_run(ctx: Ctx, run_id: str) -> dict:
    run = _run(ctx, run_id)
    if run.status not in {"draft", "calculated"}:
        raise ApiError(409, "RUN_LOCKED", "La corrida ya no admite cálculo")
    period = _period(ctx, run.period_id)
    if period.status == "closed":
        raise ApiError(409, "PERIOD_NOT_OPEN", "El periodo de nómina no está abierto")
    params = params_for(ctx.db, ctx.actor.tenant_id, period.end_date)
    people = _employments(ctx, run.legal_entity_master_id, period)
    stored = ctx.db.scalars(
        select(PayrollInput).where(
            PayrollInput.tenant_id == ctx.actor.tenant_id,
            PayrollInput.payroll_run_id == run.id,
        )
    ).all()
    inputs = {(row.employee_id, row.code): row.quantity for row in stored}
    result = liquidate(people, period.start_date, period.end_date, params, run.run_kind, inputs)
    elements = {
        row.code: row
        for row in ctx.db.scalars(select(PayElement).where(PayElement.tenant_id == ctx.actor.tenant_id)).all()
    }
    ctx.db.execute(
        delete(PayrollLine).where(
            PayrollLine.tenant_id == ctx.actor.tenant_id,
            PayrollLine.payroll_run_id == run.id,
        )
    )
    ctx.db.execute(
        delete(Payslip).where(
            Payslip.tenant_id == ctx.actor.tenant_id,
            Payslip.payroll_run_id == run.id,
        )
    )
    for slip in result.slips:
        for line in slip.lines:
            element = elements.get(line.code)
            if element is None:
                raise ApiError(409, "PARAM_MISSING", f"Falta el concepto {line.code}")
            ctx.db.add(
                PayrollLine(
                    tenant_id=ctx.actor.tenant_id,
                    payroll_run_id=run.id,
                    employee_id=slip.employee_id,
                    employee_master_id=slip.employee_master_id,
                    pay_element_id=element.id,
                    amount=line.amount,
                    quantity=line.quantity,
                    rate=line.rate,
                )
            )
        ctx.db.add(
            Payslip(
                tenant_id=ctx.actor.tenant_id,
                payroll_run_id=run.id,
                employee_id=slip.employee_id,
                net_pay=slip.net,
                currency="COP",
                status="generated",
            )
        )
    now = utcnow()
    run.status = "calculated"
    run.calculated_at = now
    run.calculated_by = ctx.actor.user_id
    run.aggregate_totals = {
        "total_earnings": money_str(result.total_earnings),
        "total_deductions": money_str(result.total_deductions),
        "employee_net": money_str(result.employee_net),
        "employer_cost": money_str(result.employer_cost),
    }
    run.version += 1
    run.updated_at = now
    run.updated_by = ctx.actor.user_id
    _advance_period(period, "calculated")
    publish(
        ctx.db,
        ctx.actor,
        "payrollrun.calculated",
        {
            "run_id": run.id,
            "period_start": iso_date(period.start_date),
            "period_end": iso_date(period.end_date),
            "aggregate_totals": run.aggregate_totals,
        },
        ctx.correlation_id,
    )
    audit(ctx.db, ctx.actor, "payroll.calculate", "payroll_run", run.id)
    return run_out(run)


def list_lines(ctx: Ctx, run_id: str) -> dict:
    _run(ctx, run_id)
    rows = ctx.db.scalars(
        select(PayrollLine)
        .where(PayrollLine.tenant_id == ctx.actor.tenant_id, PayrollLine.payroll_run_id == run_id)
        .order_by(PayrollLine.employee_id, PayrollLine.id)
    ).all()
    return {"items": [line_out(row) for row in rows]}


def approve_run(ctx: Ctx, run_id: str) -> dict:
    run = _run(ctx, run_id)
    if run.status == "approved":
        return run_out(run)
    if run.status != "calculated":
        raise ApiError(409, "RUN_NOT_CALCULATED", "La corrida no está calculada")
    period = _period(ctx, run.period_id)
    params = params_for(ctx.db, ctx.actor.tenant_id, period.end_date)
    if params.require_dual_approve and run.calculated_by == ctx.actor.user_id:
        raise ApiError(403, "SOD_CONFLICT", "Quien calcula no puede ser el único aprobador")
    now = utcnow()
    run.status = "approved"
    run.approved_at = now
    run.approved_by = ctx.actor.user_id
    run.version += 1
    run.updated_at = now
    run.updated_by = ctx.actor.user_id
    _advance_period(period, "approved")
    publish(
        ctx.db,
        ctx.actor,
        "payrollrun.approved",
        {
            "run_id": run.id,
            "period_start": iso_date(period.start_date),
            "period_end": iso_date(period.end_date),
            "aggregate_totals": run.aggregate_totals,
            "approved_by": ctx.actor.user_id,
        },
        ctx.correlation_id,
    )
    audit(ctx.db, ctx.actor, "payroll.approve", "payroll_run", run.id)
    return run_out(run)


def post_run(ctx: Ctx, run_id: str) -> dict:
    run = _run(ctx, run_id)
    if run.status == "posted":
        return run_out(run)
    if run.status != "approved":
        raise ApiError(409, "RUN_NOT_APPROVED", "La corrida no está aprobada")
    period = _period(ctx, run.period_id)
    params = params_for(ctx.db, ctx.actor.tenant_id, period.end_date)
    lines = ctx.db.scalars(
        select(PayrollLine).where(
            PayrollLine.tenant_id == ctx.actor.tenant_id,
            PayrollLine.payroll_run_id == run.id,
        )
    ).all()
    if not lines:
        raise ApiError(409, "EMPTY_PAYROLL", "La corrida no tiene valores para contabilizar")
    gl = ctx.db.scalars(
        select(PayrollGlMap).where(PayrollGlMap.tenant_id == ctx.actor.tenant_id)
    ).all()
    journal = _journal(lines, gl, f"Nomina {period.code}")
    payload = {
        "payroll_run_id": run.id,
        "legal_entity_master_id": run.legal_entity_master_id,
        "posting_date": iso_date(period.pay_date),
        "aggregate_totals": run.aggregate_totals,
        "lines": journal,
    }
    _assert_aggregate_only(payload)
    try:
        journal_id = ctx.erp.post_payroll(idempotency_key=f"hcm-payroll:{run.id}", payload=payload)
    except ErpRejected as exc:
        raise ApiError(409, "ERP_POST_FAILED", "El ERP rechazó el asiento") from exc
    now = utcnow()
    run.status = "posted"
    run.erp_journal_id = journal_id
    run.dian_ne_status = "pending" if params.dian_ne_enabled else "none"
    run.version += 1
    run.updated_at = now
    run.updated_by = ctx.actor.user_id
    _advance_period(period, "posted")
    publish(
        ctx.db,
        ctx.actor,
        "payrollrun.posted",
        {"run_id": run.id, "erp_journal_id": journal_id},
        ctx.correlation_id,
    )
    audit(ctx.db, ctx.actor, "payroll.post", "payroll_run", run.id)
    return run_out(run)


def list_payslips(ctx: Ctx, employee_id: str | None, limit: int) -> dict:
    query = select(Payslip).where(Payslip.tenant_id == ctx.actor.tenant_id)
    if employee_id:
        query = query.where(Payslip.employee_id == employee_id)
    rows = ctx.db.scalars(query.order_by(Payslip.id).limit(limit + 1)).all()
    visible = rows[:limit]
    body = {"items": [payslip_out(row) for row in visible]}
    if len(rows) > limit:
        body["next_cursor"] = visible[-1].id
    return body


def get_gl_map(ctx: Ctx) -> dict:
    rows = ctx.db.scalars(
        select(PayrollGlMap).where(PayrollGlMap.tenant_id == ctx.actor.tenant_id)
    ).all()
    return {
        "items": [
            {"pay_element_id": row.pay_element_id, "account_code": row.account_code, "side": row.side}
            for row in rows
        ]
    }


def put_gl_map(ctx: Ctx, body: GlMapWrite) -> dict:
    ensure_seed(ctx.db, ctx.actor.tenant_id)
    known = set(
        ctx.db.scalars(select(PayElement.id).where(PayElement.tenant_id == ctx.actor.tenant_id)).all()
    )
    for item in body.items:
        if str(item.pay_element_id) not in known:
            raise ApiError(400, "VALIDATION_ERROR", "El concepto del mapa contable no existe")
    ctx.db.execute(delete(PayrollGlMap).where(PayrollGlMap.tenant_id == ctx.actor.tenant_id))
    seen: set[tuple[str, str, str]] = set()
    for item in body.items:
        key = (str(item.pay_element_id), item.account_code, item.side)
        if key in seen:
            continue
        seen.add(key)
        ctx.db.add(
            PayrollGlMap(
                tenant_id=ctx.actor.tenant_id,
                pay_element_id=str(item.pay_element_id),
                account_code=item.account_code,
                side=item.side,
            )
        )
    ctx.db.flush()
    audit(ctx.db, ctx.actor, "payroll.gl_map", "payroll_gl_map", ctx.actor.tenant_id)
    return get_gl_map(ctx)


def get_params(ctx: Ctx) -> dict:
    ensure_seed(ctx.db, ctx.actor.tenant_id)
    rows = ctx.db.scalars(
        select(PayrollParam)
        .where(PayrollParam.tenant_id == ctx.actor.tenant_id)
        .order_by(PayrollParam.key, PayrollParam.effective_from)
    ).all()
    return {"items": [_param_out(row) for row in rows]}


def put_params(ctx: Ctx, body: ParamsWrite) -> dict:
    seen: set[tuple[str, object]] = set()
    for item in body.items:
        marker = (item.key, item.effective_from)
        if marker in seen:
            raise ApiError(409, "CONFLICT", "Hay dos valores del mismo parámetro con la misma vigencia")
        seen.add(marker)
        if item.effective_to is not None and item.effective_to < item.effective_from:
            raise ApiError(400, "VALIDATION_ERROR", "La vigencia termina antes de empezar")
        _normalize_param(item.key, item.value)
    ctx.db.execute(delete(PayrollParam).where(PayrollParam.tenant_id == ctx.actor.tenant_id))
    for item in body.items:
        ctx.db.add(
            PayrollParam(
                tenant_id=ctx.actor.tenant_id,
                key=item.key,
                value_json=_normalize_param(item.key, item.value),
                effective_from=item.effective_from,
                effective_to=item.effective_to,
            )
        )
    ctx.db.flush()
    ensure_seed(ctx.db, ctx.actor.tenant_id)
    audit(ctx.db, ctx.actor, "payroll.params", "payroll_param", ctx.actor.tenant_id)
    return get_params(ctx)


def get_inputs(ctx: Ctx, run_id: str) -> dict:
    _run(ctx, run_id)
    rows = ctx.db.scalars(
        select(PayrollInput)
        .where(PayrollInput.tenant_id == ctx.actor.tenant_id, PayrollInput.payroll_run_id == run_id)
        .order_by(PayrollInput.employee_id, PayrollInput.code)
    ).all()
    return {
        "items": [
            {"employee_id": row.employee_id, "code": row.code, "quantity": money_str(row.quantity)}
            for row in rows
        ]
    }


def put_inputs(ctx: Ctx, run_id: str, body: InputsWrite) -> dict:
    run = _run(ctx, run_id)
    if run.status not in {"draft", "calculated"}:
        raise ApiError(409, "RUN_LOCKED", "La corrida ya no admite novedades")
    if run.run_kind != "regular":
        raise ApiError(400, "VALIDATION_ERROR", "Las horas solo entran en la nómina del periodo")
    known = set(
        ctx.db.scalars(
            select(Employee.id).where(
                Employee.tenant_id == ctx.actor.tenant_id,
                Employee.deleted_at.is_(None),
            )
        ).all()
    )
    ctx.db.execute(
        delete(PayrollInput).where(
            PayrollInput.tenant_id == ctx.actor.tenant_id,
            PayrollInput.payroll_run_id == run.id,
        )
    )
    for item in body.items:
        if str(item.employee_id) not in known:
            raise ApiError(404, "NOT_FOUND", "Empleado no encontrado")
        if item.code not in TIME_CODES:
            raise ApiError(400, "VALIDATION_ERROR", "El concepto de tiempo no existe")
        quantity = Decimal(item.quantity)
        if quantity <= 0:
            continue
        ctx.db.add(
            PayrollInput(
                tenant_id=ctx.actor.tenant_id,
                payroll_run_id=run.id,
                employee_id=str(item.employee_id),
                code=item.code,
                quantity=quantity,
            )
        )
    if run.status == "calculated":
        run.status = "draft"
        run.version += 1
        run.updated_at = utcnow()
        run.updated_by = ctx.actor.user_id
    ctx.db.flush()
    audit(ctx.db, ctx.actor, "payroll.inputs", "payroll_run", run.id)
    return get_inputs(ctx, run.id)


def _period(ctx: Ctx, period_id: str) -> PayrollPeriod:
    row = ctx.db.scalar(
        select(PayrollPeriod).where(
            PayrollPeriod.tenant_id == ctx.actor.tenant_id,
            PayrollPeriod.id == period_id,
        )
    )
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Periodo de nómina no encontrado")
    return row


def _run(ctx: Ctx, run_id: str) -> PayrollRun:
    row = ctx.db.scalar(
        select(PayrollRun).where(
            PayrollRun.tenant_id == ctx.actor.tenant_id,
            PayrollRun.id == run_id,
            PayrollRun.deleted_at.is_(None),
        )
    )
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Corrida de nómina no encontrada")
    return row


def _employments(ctx: Ctx, legal_entity_id: str, period: PayrollPeriod) -> list[Employment]:
    employees = ctx.db.scalars(
        select(Employee).where(
            Employee.tenant_id == ctx.actor.tenant_id,
            Employee.legal_entity_master_id == legal_entity_id,
            Employee.deleted_at.is_(None),
            Employee.hire_date <= period.end_date,
            or_(
                Employee.employment_status != "terminated",
                Employee.termination_date >= period.start_date,
            ),
        )
    ).all()
    people: list[Employment] = []
    for employee in employees:
        contract = ctx.db.scalar(
            select(Contract)
            .where(
                Contract.tenant_id == ctx.actor.tenant_id,
                Contract.employee_id == employee.id,
                Contract.start_date <= period.end_date,
                or_(Contract.end_date.is_(None), Contract.end_date >= period.start_date),
                or_(
                    Contract.status == "active",
                    and_(Contract.status == "ended", Contract.end_date >= period.start_date),
                ),
            )
            .order_by(Contract.start_date.desc())
        )
        if contract is None:
            continue
        balance = ctx.db.scalar(
            select(LeaveBalance).where(
                LeaveBalance.tenant_id == ctx.actor.tenant_id,
                LeaveBalance.employee_id == employee.id,
                LeaveBalance.leave_type == "vacation",
            )
        )
        people.append(
            Employment(
                employee_id=employee.id,
                employee_master_id=employee.employee_master_id,
                salary_base=contract.salary_base,
                hire_date=employee.hire_date,
                termination_date=employee.termination_date,
                contract_start=contract.start_date,
                contract_end=contract.end_date,
                vacation_days=balance.balance_days if balance is not None else Decimal("0"),
            )
        )
    return people


def _advance_period(period: PayrollPeriod, status: str) -> None:
    if PERIOD_RANK[status] > PERIOD_RANK.get(period.status, 0):
        period.status = status


def _param_out(row: PayrollParam) -> dict:
    data = {
        "key": row.key,
        "value": row.value_json,
        "effective_from": iso_date(row.effective_from),
    }
    if row.effective_to is not None:
        data["effective_to"] = iso_date(row.effective_to)
    return data


def _normalize_param(key: str, value: object) -> object:
    if key in BOOL_KEYS:
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes"}
        if isinstance(value, bool):
            return value
        raise ApiError(400, "VALIDATION_ERROR", f"{key} debe ser verdadero o falso")
    if key == BRACKET_KEY:
        return _normalize_brackets(value)
    if key in PARAM_DEFAULTS:
        try:
            number = Decimal(str(value))
        except Exception as exc:
            raise ApiError(400, "VALIDATION_ERROR", f"{key} debe ser un decimal") from exc
        return format(number, "f")
    if isinstance(value, (str, int, float, bool, list, dict)) or value is None:
        return value
    raise ApiError(400, "VALIDATION_ERROR", f"{key} no es un valor JSON")


def _normalize_brackets(value: object) -> list[dict]:
    if not isinstance(value, list):
        raise ApiError(400, "VALIDATION_ERROR", "La tabla de retención debe ser una lista")
    rows: list[dict] = []
    for item in value:
        if not isinstance(item, dict):
            raise ApiError(400, "VALIDATION_ERROR", "Cada tramo de retención necesita from, rate y subtract")
        try:
            start = Decimal(str(item["from"]))
            rate = Decimal(str(item["rate"]))
            subtract = Decimal(str(item.get("subtract", "0")))
            end_raw = item.get("to")
            end = None if end_raw in (None, "") else Decimal(str(end_raw))
        except Exception as exc:
            raise ApiError(400, "VALIDATION_ERROR", "Un tramo de retención no es numérico") from exc
        if end is not None and end <= start:
            raise ApiError(400, "VALIDATION_ERROR", "El tope del tramo debe ser mayor que el desde")
        if rate < 0 or subtract < 0 or start < 0:
            raise ApiError(400, "VALIDATION_ERROR", "La tabla de retención no admite valores negativos")
        rows.append(
            {
                "from": format(start, "f"),
                "to": None if end is None else format(end, "f"),
                "rate": format(rate, "f"),
                "subtract": format(subtract, "f"),
            }
        )
    rows.sort(key=lambda row: Decimal(row["from"]))
    return rows


def _journal(lines: list[PayrollLine], gl: list[PayrollGlMap], memo: str) -> list[dict]:
    totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    for line in lines:
        totals[line.pay_element_id] += line.amount
    mapped: dict[str, list[PayrollGlMap]] = defaultdict(list)
    for item in gl:
        mapped[item.pay_element_id].append(item)
    for element_id, amount in totals.items():
        if amount != 0 and element_id not in mapped:
            raise ApiError(409, "GL_MAP_INCOMPLETE", "Faltan cuentas para armar el asiento")
    buckets: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal("0"), Decimal("0")])
    for element_id, amount in totals.items():
        if amount == 0:
            continue
        for item in mapped[element_id]:
            slot = 0 if item.side == "debit" else 1
            buckets[item.account_code][slot] += amount
    journal: list[dict] = []
    debit_sum = Decimal("0")
    credit_sum = Decimal("0")
    for account in sorted(buckets):
        debit, credit = buckets[account]
        if debit != 0:
            journal.append(
                {"account_code": account, "debit": money_str(debit), "credit": "0", "memo": memo}
            )
            debit_sum += debit
        if credit != 0:
            journal.append(
                {"account_code": account, "debit": "0", "credit": money_str(credit), "memo": memo}
            )
            credit_sum += credit
    if not journal:
        raise ApiError(409, "GL_MAP_INCOMPLETE", "Faltan cuentas para armar el asiento")
    if debit_sum != credit_sum:
        raise ApiError(409, "UNBALANCED_PAYROLL_GL", "La agregación no cuadra débitos y créditos")
    return journal


def _assert_aggregate_only(payload: dict) -> None:
    allowed = {"payroll_run_id", "legal_entity_master_id", "posting_date", "aggregate_totals", "lines"}
    if set(payload) - allowed:
        raise ApiError(500, "PAYROLL_PRIVACY", "El asiento incluye campos fuera del contrato")
    blob = json.dumps(payload)
    if "employee_master_id" in blob or "salary_base" in blob:
        raise ApiError(500, "PAYROLL_PRIVACY", "El asiento incluye detalle salarial")
    for line in payload["lines"]:
        extra = set(line) - {"account_code", "debit", "credit", "memo", "cost_center_code"}
        if extra or "employee_id" in json.dumps(line):
            raise ApiError(500, "PAYROLL_PRIVACY", "Una línea del asiento identifica a un empleado")
