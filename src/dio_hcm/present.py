import base64
from datetime import datetime

from dio_hcm.errors import ApiError
from dio_hcm.money import iso_date, iso_dt, money_str


def dec_str(value) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def employee_out(row) -> dict:
    data = {
        "tenant_id": row.tenant_id,
        "id": row.id,
        "employee_master_id": row.employee_master_id,
        "legal_entity_master_id": row.legal_entity_master_id,
        "hire_date": iso_date(row.hire_date),
        "employment_status": row.employment_status,
        "version": row.version,
        "created_at": iso_dt(row.created_at),
        "updated_at": iso_dt(row.updated_at),
        "created_by": row.created_by,
        "updated_by": row.updated_by,
    }
    _put(data, "org_unit_id", row.org_unit_id)
    _put(data, "work_email", row.work_email)
    _put(data, "work_phone", row.work_phone)
    _put(data, "termination_date", iso_date(row.termination_date) if row.termination_date else None)
    _put(data, "position_title", row.position_title)
    _put(data, "manager_employee_master_id", row.manager_employee_master_id)
    if row.deleted_at:
        data["deleted_at"] = iso_dt(row.deleted_at)
    return data


def sensitive_out(row) -> dict:
    data = {"employee_id": row.employee_id, "updated_at": iso_dt(row.updated_at)}
    _put(data, "bank_account_masked", row.bank_account_masked)
    _put(data, "bank_code", row.bank_code)
    _put(data, "account_type", row.account_type)
    _put(data, "updated_by", row.updated_by)
    return data


def contract_out(row) -> dict:
    data = {
        "tenant_id": row.tenant_id,
        "id": row.id,
        "employee_id": row.employee_id,
        "contract_type": row.contract_type,
        "start_date": iso_date(row.start_date),
        "salary_base": money_str(row.salary_base),
        "salary_currency": row.salary_currency,
        "pay_frequency": row.pay_frequency,
        "status": row.status,
        "version": row.version,
        "created_at": iso_dt(row.created_at),
        "updated_at": iso_dt(row.updated_at),
        "created_by": row.created_by,
        "updated_by": row.updated_by,
    }
    _put(data, "end_date", iso_date(row.end_date) if row.end_date else None)
    _put(data, "work_center", row.work_center)
    _put(data, "city", row.city)
    if row.deleted_at:
        data["deleted_at"] = iso_dt(row.deleted_at)
    return data


def leave_out(row) -> dict:
    data = {
        "tenant_id": row.tenant_id,
        "id": row.id,
        "employee_id": row.employee_id,
        "leave_type": row.leave_type,
        "start_date": iso_date(row.start_date),
        "end_date": iso_date(row.end_date),
        "days": money_str(row.days),
        "status": row.status,
    }
    _put(data, "approver_user_id", row.approver_user_id)
    _put(data, "reason", row.reason)
    return data


def balance_out(row) -> dict:
    return {
        "employee_id": row.employee_id,
        "leave_type": row.leave_type,
        "balance_days": money_str(row.balance_days),
        "as_of_date": iso_date(row.as_of_date),
    }


def element_out(row) -> dict:
    return {
        "tenant_id": row.tenant_id,
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "element_class": row.element_class,
        "calc_method": row.calc_method,
        "taxable": bool(row.taxable),
        "status": row.status,
    }


def period_out(row) -> dict:
    return {
        "tenant_id": row.tenant_id,
        "id": row.id,
        "legal_entity_master_id": row.legal_entity_master_id,
        "code": row.code,
        "start_date": iso_date(row.start_date),
        "end_date": iso_date(row.end_date),
        "pay_date": iso_date(row.pay_date),
        "status": row.status,
    }


def totals_out(raw: dict) -> dict:
    data = {
        "employee_net": str(raw["employee_net"]),
        "employer_cost": str(raw["employer_cost"]),
    }
    if raw.get("total_earnings") is not None:
        data["total_earnings"] = str(raw["total_earnings"])
    if raw.get("total_deductions") is not None:
        data["total_deductions"] = str(raw["total_deductions"])
    return data


def run_out(row) -> dict:
    data = {
        "tenant_id": row.tenant_id,
        "id": row.id,
        "period_id": row.period_id,
        "legal_entity_master_id": row.legal_entity_master_id,
        "run_kind": row.run_kind or "regular",
        "status": row.status,
        "aggregate_totals": totals_out(row.aggregate_totals),
        "version": row.version,
        "created_at": iso_dt(row.created_at),
        "updated_at": iso_dt(row.updated_at),
        "created_by": row.created_by,
        "updated_by": row.updated_by,
    }
    if row.calculated_at:
        data["calculated_at"] = iso_dt(row.calculated_at)
    _put(data, "approved_at", iso_dt(row.approved_at) if row.approved_at else None)
    _put(data, "approved_by", row.approved_by)
    _put(data, "erp_journal_id", row.erp_journal_id)
    _put(data, "dian_ne_status", row.dian_ne_status)
    if row.deleted_at:
        data["deleted_at"] = iso_dt(row.deleted_at)
    return data


def line_out(row) -> dict:
    data = {
        "tenant_id": row.tenant_id,
        "id": row.id,
        "payroll_run_id": row.payroll_run_id,
        "employee_id": row.employee_id,
        "pay_element_id": row.pay_element_id,
        "amount": money_str(row.amount),
        "employee_master_id": row.employee_master_id,
    }
    if row.quantity is not None:
        data["quantity"] = dec_str(row.quantity)
    if row.rate is not None:
        data["rate"] = dec_str(row.rate)
    return data


def payslip_out(row) -> dict:
    data = {
        "tenant_id": row.tenant_id,
        "id": row.id,
        "payroll_run_id": row.payroll_run_id,
        "employee_id": row.employee_id,
        "net_pay": money_str(row.net_pay),
        "currency": row.currency,
        "status": row.status,
    }
    _put(data, "document_ref", row.document_ref)
    return data


def _put(data: dict, key: str, value) -> None:
    if value is not None and value != "":
        data[key] = value


def encode_cursor(stamp: datetime, entity_id: str) -> str:
    raw = f"{iso_dt(stamp)}|{entity_id}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def decode_cursor(value: str) -> tuple[datetime, str]:
    try:
        raw = base64.urlsafe_b64decode(value.encode()).decode()
        stamp, entity_id = raw.split("|", 1)
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")), entity_id
    except (ValueError, UnicodeError) as exc:
        raise ApiError(400, "VALIDATION_ERROR", "El cursor no es válido") from exc


def page(rows: list, limit: int, present, stamped) -> dict:
    visible = rows[:limit]
    body: dict = {"items": [present(row) for row in visible]}
    if len(rows) > limit and visible:
        last = visible[-1]
        body["next_cursor"] = encode_cursor(*stamped(last))
    return body
