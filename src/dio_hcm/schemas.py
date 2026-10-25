from datetime import date
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmployeeWrite(Strict):
    employee_master_id: UUID | None = None
    legal_entity_master_id: UUID
    org_unit_id: UUID | None = None
    work_email: str | None = None
    work_phone: str | None = None
    hire_date: date
    position_title: str | None = None
    manager_employee_master_id: UUID | None = None
    person_doc_type: str = Field(pattern="^(CC|CE|PA|NIT|OTHER)$")
    person_doc_number: str = Field(min_length=1)
    first_name: str = Field(min_length=1)
    last_name: str = Field(min_length=1)
    email_work: str | None = None


class SensitiveWrite(Strict):
    employee_id: UUID | None = None
    bank_account_masked: str | None = None
    bank_code: str | None = None
    account_type: str | None = None
    updated_at: str | None = None
    updated_by: UUID | None = None


class TerminateWrite(Strict):
    termination_date: date


class ContractWrite(Strict):
    employee_id: UUID
    contract_type: str = Field(pattern="^(indefinite|fixed_term|apprentice|services_other)$")
    start_date: date
    end_date: date | None = None
    salary_base: str = Field(pattern=r"^-?(?:0|[1-9]\d*)(?:\.\d{1,4})?$")
    salary_currency: str = Field(pattern=r"^[A-Z]{3}$")
    pay_frequency: str = Field(pattern="^(monthly|biweekly|weekly)$")
    work_center: str | None = None
    city: str | None = None


class LeaveWrite(Strict):
    employee_id: UUID
    leave_type: str = Field(pattern="^(vacation|sick|unpaid|other)$")
    start_date: date
    end_date: date
    reason: str | None = None


class PayElementWrite(Strict):
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    element_class: str = Field(pattern="^(earning|deduction|employer_contrib|info)$")
    calc_method: str = Field(pattern="^(fixed|percent|formula_ref)$")
    taxable: bool


class PeriodWrite(Strict):
    legal_entity_master_id: UUID
    code: str = Field(min_length=1)
    start_date: date
    end_date: date
    pay_date: date


class RunWrite(Strict):
    period_id: UUID
    legal_entity_master_id: UUID
    run_kind: str = Field(default="regular", pattern="^(regular|prima|cesantias|final)$")


class ParamItem(Strict):
    key: str = Field(min_length=1, max_length=80)
    value: Any
    effective_from: date
    effective_to: date | None = None


class ParamsWrite(Strict):
    items: list[ParamItem]


class InputItem(Strict):
    employee_id: UUID
    code: str = Field(pattern="^(OVERTIME|OT_NIGHT|RECARGO_NOCTURNO|RECARGO_DOMINICAL)$")
    quantity: str = Field(pattern=r"^(?:0|[1-9]\d*)(?:\.\d{1,4})?$")


class InputsWrite(Strict):
    items: list[InputItem]


class GlItem(Strict):
    pay_element_id: UUID
    account_code: str = Field(min_length=1)
    side: str = Field(pattern="^(debit|credit)$")


class GlMapWrite(Strict):
    items: list[GlItem]


class MergeWrite(Strict):
    survivor_master_id: UUID
    loser_master_id: UUID
