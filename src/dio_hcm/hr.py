from decimal import Decimal

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from dio_hcm.catalog import SEED_EFFECTIVE_FROM
from dio_hcm.deps import Ctx
from dio_hcm.errors import ApiError
from dio_hcm.events import audit, publish
from dio_hcm.models import Contract, Employee, EmployeeSensitive, LeaveBalance, LeaveRequest
from dio_hcm.money import iso_date, money_str, parse_money, q2, utcnow
from dio_hcm.ports import MdmError
from dio_hcm.present import (
    balance_out,
    contract_out,
    decode_cursor,
    employee_out,
    leave_out,
    page,
    sensitive_out,
)
from dio_hcm.schemas import ContractWrite, EmployeeWrite, LeaveWrite, SensitiveWrite, TerminateWrite
from dio_hcm.seed import params_for


def _employee(db: Session, tenant_id: str, employee_id: str) -> Employee:
    row = db.scalar(
        select(Employee).where(
            Employee.tenant_id == tenant_id,
            Employee.id == employee_id,
            Employee.deleted_at.is_(None),
        )
    )
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Empleado no encontrado")
    return row


def _cursor_filter(model, cursor: str | None):
    if not cursor:
        return None
    stamp, entity_id = decode_cursor(cursor)
    return or_(model.created_at > stamp, and_(model.created_at == stamp, model.id > entity_id))


def list_employees(ctx: Ctx, cursor: str | None, limit: int) -> dict:
    query = select(Employee).where(
        Employee.tenant_id == ctx.actor.tenant_id,
        Employee.deleted_at.is_(None),
    )
    clause = _cursor_filter(Employee, cursor)
    if clause is not None:
        query = query.where(clause)
    rows = db_all(ctx.db, query.order_by(Employee.created_at, Employee.id).limit(limit + 1))
    return page(rows, limit, employee_out, lambda row: (row.created_at, row.id))


def create_employee(ctx: Ctx, body: EmployeeWrite) -> dict:
    try:
        master = ctx.mdm.upsert_employee(
            tenant_id=ctx.actor.tenant_id,
            doc_type=body.person_doc_type,
            doc_number=body.person_doc_number,
            first_name=body.first_name,
            last_name=body.last_name,
            hire_date=body.hire_date.isoformat(),
            master_id=str(body.employee_master_id) if body.employee_master_id else None,
        )
    except MdmError as exc:
        raise ApiError(422, "EMPLOYEE_MASTER_REQUIRED", "El alta no pudo anclar la identidad en MDM") from exc
    if not master:
        raise ApiError(422, "EMPLOYEE_MASTER_REQUIRED", "El alta no pudo anclar la identidad en MDM")
    existing = ctx.db.scalar(
        select(Employee).where(
            Employee.tenant_id == ctx.actor.tenant_id,
            Employee.employee_master_id == master,
            Employee.deleted_at.is_(None),
        )
    )
    if existing is not None:
        raise ApiError(409, "EMPLOYEE_ALREADY_EXISTS", "Ya existe un empleado para esa identidad")
    now = utcnow()
    row = Employee(
        tenant_id=ctx.actor.tenant_id,
        employee_master_id=master,
        legal_entity_master_id=str(body.legal_entity_master_id),
        org_unit_id=str(body.org_unit_id) if body.org_unit_id else None,
        work_email=body.work_email or body.email_work,
        work_phone=body.work_phone,
        hire_date=body.hire_date,
        employment_status="active",
        position_title=body.position_title,
        manager_employee_master_id=str(body.manager_employee_master_id) if body.manager_employee_master_id else None,
        person_doc_type=body.person_doc_type,
        person_doc_number=body.person_doc_number,
        first_name=body.first_name,
        last_name=body.last_name,
        version=1,
        created_at=now,
        updated_at=now,
        created_by=ctx.actor.user_id,
        updated_by=ctx.actor.user_id,
    )
    ctx.db.add(row)
    ctx.db.flush()
    _open_vacation(ctx, row)
    data = {"master_id": row.employee_master_id, "legal_entity_master_id": row.legal_entity_master_id, "hire_date": row.hire_date.isoformat()}
    if row.org_unit_id:
        data["org_unit_id"] = row.org_unit_id
    publish(ctx.db, ctx.actor, "employee.hired", data, ctx.correlation_id)
    audit(ctx.db, ctx.actor, "employee.hired", "employee", row.id)
    return employee_out(row)


def get_employee(ctx: Ctx, employee_id: str) -> dict:
    return employee_out(_employee(ctx.db, ctx.actor.tenant_id, employee_id))


def patch_employee(ctx: Ctx, employee_id: str, body: EmployeeWrite, if_match: str | None) -> dict:
    row = _employee(ctx.db, ctx.actor.tenant_id, employee_id)
    _check_version(row.version, if_match)
    try:
        master = ctx.mdm.upsert_employee(
            tenant_id=ctx.actor.tenant_id,
            doc_type=body.person_doc_type,
            doc_number=body.person_doc_number,
            first_name=body.first_name,
            last_name=body.last_name,
            hire_date=body.hire_date.isoformat(),
            master_id=str(body.employee_master_id) if body.employee_master_id else row.employee_master_id,
        )
    except MdmError as exc:
        raise ApiError(422, "EMPLOYEE_MASTER_REQUIRED", "El cambio no pudo anclar la identidad en MDM") from exc
    row.employee_master_id = master
    row.legal_entity_master_id = str(body.legal_entity_master_id)
    row.org_unit_id = str(body.org_unit_id) if body.org_unit_id else None
    row.work_email = body.work_email or body.email_work
    row.work_phone = body.work_phone
    row.hire_date = body.hire_date
    row.position_title = body.position_title
    row.manager_employee_master_id = str(body.manager_employee_master_id) if body.manager_employee_master_id else None
    row.person_doc_type = body.person_doc_type
    row.person_doc_number = body.person_doc_number
    row.first_name = body.first_name
    row.last_name = body.last_name
    row.version += 1
    row.updated_at = utcnow()
    row.updated_by = ctx.actor.user_id
    audit(ctx.db, ctx.actor, "employee.updated", "employee", row.id)
    return employee_out(row)


def terminate_employee(ctx: Ctx, employee_id: str, body: TerminateWrite) -> dict:
    row = _employee(ctx.db, ctx.actor.tenant_id, employee_id)
    if row.employment_status == "terminated":
        if row.termination_date == body.termination_date:
            return employee_out(row)
        raise ApiError(409, "ALREADY_TERMINATED", "El empleado ya está terminado")
    row.employment_status = "terminated"
    row.termination_date = body.termination_date
    row.version += 1
    row.updated_at = utcnow()
    row.updated_by = ctx.actor.user_id
    contracts = ctx.db.scalars(
        select(Contract).where(
            Contract.tenant_id == ctx.actor.tenant_id,
            Contract.employee_id == row.id,
            Contract.status == "active",
        )
    ).all()
    for contract in contracts:
        contract.status = "ended"
        contract.end_date = contract.end_date or body.termination_date
        contract.updated_at = utcnow()
        contract.updated_by = ctx.actor.user_id
        contract.version += 1
    try:
        ctx.mdm.terminate(row.employee_master_id, body.termination_date.isoformat())
    except MdmError as exc:
        raise ApiError(422, "EMPLOYEE_MASTER_REQUIRED", "MDM no confirmó la terminación") from exc
    publish(
        ctx.db,
        ctx.actor,
        "employee.terminated",
        {"master_id": row.employee_master_id, "termination_date": body.termination_date.isoformat()},
        ctx.correlation_id,
    )
    audit(ctx.db, ctx.actor, "employee.terminated", "employee", row.id)
    return employee_out(row)


def get_sensitive(ctx: Ctx, employee_id: str) -> dict:
    _employee(ctx.db, ctx.actor.tenant_id, employee_id)
    row = ctx.db.scalar(
        select(EmployeeSensitive).where(
            EmployeeSensitive.tenant_id == ctx.actor.tenant_id,
            EmployeeSensitive.employee_id == employee_id,
        )
    )
    if row is None:
        raise ApiError(404, "NOT_FOUND", "El empleado no tiene datos sensibles")
    return sensitive_out(row)


def put_sensitive(ctx: Ctx, employee_id: str, body: SensitiveWrite) -> dict:
    _employee(ctx.db, ctx.actor.tenant_id, employee_id)
    raw = body.bank_account_masked or ""
    masked = mask_account(raw) if raw else None
    encrypted = ctx.fernet.encrypt(raw.encode("utf-8")).decode("ascii") if raw else None
    row = ctx.db.scalar(
        select(EmployeeSensitive).where(
            EmployeeSensitive.tenant_id == ctx.actor.tenant_id,
            EmployeeSensitive.employee_id == employee_id,
        )
    )
    now = utcnow()
    if row is None:
        row = EmployeeSensitive(
            tenant_id=ctx.actor.tenant_id,
            employee_id=employee_id,
            updated_by=ctx.actor.user_id,
        )
        ctx.db.add(row)
    row.bank_account_masked = masked
    row.bank_account_enc = encrypted
    row.bank_code = body.bank_code
    row.account_type = body.account_type
    row.updated_at = now
    row.updated_by = ctx.actor.user_id
    audit(ctx.db, ctx.actor, "sensitive.updated", "employee", employee_id)
    return sensitive_out(row)


def list_contracts(ctx: Ctx, employee_id: str | None, cursor: str | None, limit: int) -> dict:
    query = select(Contract).where(Contract.tenant_id == ctx.actor.tenant_id, Contract.deleted_at.is_(None))
    if employee_id:
        query = query.where(Contract.employee_id == employee_id)
    clause = _cursor_filter(Contract, cursor)
    if clause is not None:
        query = query.where(clause)
    rows = db_all(ctx.db, query.order_by(Contract.created_at, Contract.id).limit(limit + 1))
    return page(rows, limit, contract_out, lambda row: (row.created_at, row.id))


def create_contract(ctx: Ctx, body: ContractWrite) -> dict:
    _employee(ctx.db, ctx.actor.tenant_id, str(body.employee_id))
    salary = parse_money(body.salary_base)
    if salary <= 0:
        raise ApiError(400, "VALIDATION_ERROR", "El salario base debe ser mayor que cero")
    if body.end_date and body.end_date < body.start_date:
        raise ApiError(400, "VALIDATION_ERROR", "La fecha fin del contrato es anterior al inicio")
    now = utcnow()
    row = Contract(
        tenant_id=ctx.actor.tenant_id,
        employee_id=str(body.employee_id),
        contract_type=body.contract_type,
        start_date=body.start_date,
        end_date=body.end_date,
        salary_base=q2(salary),
        salary_currency=body.salary_currency,
        pay_frequency=body.pay_frequency,
        work_center=body.work_center,
        city=body.city,
        status="active",
        version=1,
        created_at=now,
        updated_at=now,
        created_by=ctx.actor.user_id,
        updated_by=ctx.actor.user_id,
    )
    ctx.db.add(row)
    ctx.db.flush()
    audit(ctx.db, ctx.actor, "contract.created", "contract", row.id)
    return contract_out(row)


def list_balances(ctx: Ctx, employee_id: str | None) -> dict:
    query = select(LeaveBalance).where(LeaveBalance.tenant_id == ctx.actor.tenant_id)
    if employee_id:
        query = query.where(LeaveBalance.employee_id == employee_id)
    rows = db_all(ctx.db, query.order_by(LeaveBalance.employee_id, LeaveBalance.leave_type))
    return {"items": [balance_out(row) for row in rows]}


def list_leave(ctx: Ctx, employee_id: str | None, cursor: str | None, limit: int) -> dict:
    query = select(LeaveRequest).where(LeaveRequest.tenant_id == ctx.actor.tenant_id)
    if employee_id:
        query = query.where(LeaveRequest.employee_id == employee_id)
    rows = db_all(ctx.db, query.order_by(LeaveRequest.start_date, LeaveRequest.id).limit(limit + 1))
    visible = rows[:limit]
    body = {"items": [leave_out(row) for row in visible]}
    if len(rows) > limit:
        body["next_cursor"] = visible[-1].id
    return body


def create_leave(ctx: Ctx, body: LeaveWrite) -> dict:
    _employee(ctx.db, ctx.actor.tenant_id, str(body.employee_id))
    if body.end_date < body.start_date:
        raise ApiError(400, "VALIDATION_ERROR", "El rango de la ausencia no es válido")
    days = Decimal((body.end_date - body.start_date).days + 1)
    row = LeaveRequest(
        tenant_id=ctx.actor.tenant_id,
        employee_id=str(body.employee_id),
        leave_type=body.leave_type,
        start_date=body.start_date,
        end_date=body.end_date,
        days=days,
        status="pending",
        reason=body.reason,
    )
    ctx.db.add(row)
    ctx.db.flush()
    return leave_out(row)


def approve_leave(ctx: Ctx, leave_id: str) -> dict:
    row = ctx.db.scalar(
        select(LeaveRequest).where(
            LeaveRequest.tenant_id == ctx.actor.tenant_id,
            LeaveRequest.id == leave_id,
        )
    )
    if row is None:
        raise ApiError(404, "NOT_FOUND", "Solicitud de ausencia no encontrada")
    if row.status != "pending":
        raise ApiError(409, "LEAVE_NOT_PENDING", "La solicitud no está pendiente")
    employee = _employee(ctx.db, ctx.actor.tenant_id, row.employee_id)
    if row.leave_type == "vacation":
        balance = ctx.db.scalar(
            select(LeaveBalance).where(
                LeaveBalance.tenant_id == ctx.actor.tenant_id,
                LeaveBalance.employee_id == row.employee_id,
                LeaveBalance.leave_type == "vacation",
            )
        )
        if balance is None or balance.balance_days < row.days:
            raise ApiError(409, "LEAVE_BALANCE_INSUFFICIENT", "El saldo de vacaciones no alcanza")
        balance.balance_days = q2(balance.balance_days - row.days)
        balance.as_of_date = row.end_date
    row.status = "approved"
    row.approver_user_id = ctx.actor.user_id
    publish(
        ctx.db,
        ctx.actor,
        "leave.approved",
        {
            "employee_master_id": employee.employee_master_id,
            "leave_type": row.leave_type,
            "start_date": iso_date(row.start_date),
            "end_date": iso_date(row.end_date),
            "days": money_str(row.days),
        },
        ctx.correlation_id,
    )
    audit(ctx.db, ctx.actor, "leave.approved", "leave", row.id)
    return leave_out(row)


def merge_employee(ctx: Ctx, survivor: str, loser: str) -> dict:
    from dio_hcm.models import PayrollLine, PayrollRun

    employees = ctx.db.scalars(
        select(Employee).where(
            Employee.tenant_id == ctx.actor.tenant_id,
            Employee.employee_master_id == loser,
        )
    ).all()
    for row in employees:
        row.employee_master_id = survivor
        row.updated_at = utcnow()
        row.updated_by = ctx.actor.user_id
        row.version += 1
    managers = ctx.db.scalars(
        select(Employee).where(
            Employee.tenant_id == ctx.actor.tenant_id,
            Employee.manager_employee_master_id == loser,
        )
    ).all()
    for row in managers:
        row.manager_employee_master_id = survivor
    open_run_ids = ctx.db.scalars(
        select(PayrollRun.id).where(
            PayrollRun.tenant_id == ctx.actor.tenant_id,
            PayrollRun.status.in_(("draft", "calculated", "approved")),
        )
    ).all()
    lines = []
    if open_run_ids:
        lines = ctx.db.scalars(
            select(PayrollLine).where(
                PayrollLine.tenant_id == ctx.actor.tenant_id,
                PayrollLine.employee_master_id == loser,
                PayrollLine.payroll_run_id.in_(open_run_ids),
            )
        ).all()
        for line in lines:
            line.employee_master_id = survivor
    if employees:
        audit(ctx.db, ctx.actor, "employee.merged", "employee", employees[0].id)
    return {"updated_employees": len(employees), "updated_lines": len(lines)}


def mask_account(raw: str) -> str:
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) <= 4:
        return raw
    hidden = "*" * (len(digits) - 4)
    return hidden + digits[-4:]


def _check_version(version: int, if_match: str | None) -> None:
    if if_match is None or not if_match.strip():
        raise ApiError(428, "PRECONDITION_REQUIRED", "Falta If-Match")
    token = if_match.strip().strip('"')
    if token != str(version):
        raise ApiError(412, "VERSION_CONFLICT", "La versión del empleado cambió")


def _open_vacation(ctx: Ctx, row: Employee) -> None:
    on = row.hire_date if row.hire_date >= SEED_EFFECTIVE_FROM else SEED_EFFECTIVE_FROM
    params = params_for(ctx.db, ctx.actor.tenant_id, on)
    ctx.db.add(
        LeaveBalance(
            tenant_id=ctx.actor.tenant_id,
            employee_id=row.id,
            leave_type="vacation",
            balance_days=params.vacation_days_year,
            as_of_date=row.hire_date,
        )
    )


def db_all(db: Session, query):
    return db.scalars(query).all()
