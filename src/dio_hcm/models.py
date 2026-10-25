from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from dio_hcm.money import utcnow


class MoneyAmount(TypeDecorator):
    impl = String(32)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        text = format(Decimal(value), "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return Decimal(value)


def new_id() -> str:
    from uuid import uuid4

    return str(uuid4())


class Base(DeclarativeBase):
    pass


class Employee(Base):
    __tablename__ = "hcm_employee"
    __table_args__ = (
        UniqueConstraint("tenant_id", "employee_master_id", name="uq_hcm_employee_master"),
        UniqueConstraint("tenant_id", "person_doc_type", "person_doc_number", name="uq_hcm_employee_doc"),
        Index("ix_hcm_employee_tenant", "tenant_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    employee_master_id: Mapped[str] = mapped_column(String(36), nullable=False)
    legal_entity_master_id: Mapped[str] = mapped_column(String(36), nullable=False)
    org_unit_id: Mapped[str | None] = mapped_column(String(36))
    work_email: Mapped[str | None] = mapped_column(String(320))
    work_phone: Mapped[str | None] = mapped_column(String(40))
    hire_date: Mapped[date] = mapped_column(Date, nullable=False)
    termination_date: Mapped[date | None] = mapped_column(Date)
    employment_status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    position_title: Mapped[str | None] = mapped_column(String(200))
    manager_employee_master_id: Mapped[str | None] = mapped_column(String(36))
    person_doc_type: Mapped[str] = mapped_column(String(10), nullable=False)
    person_doc_number: Mapped[str] = mapped_column(String(64), nullable=False)
    first_name: Mapped[str] = mapped_column(String(200), nullable=False)
    last_name: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(36), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmployeeSensitive(Base):
    __tablename__ = "hcm_employee_sensitive"
    __table_args__ = (UniqueConstraint("tenant_id", "employee_id", name="uq_hcm_sensitive_employee"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hcm_employee.id"), nullable=False)
    bank_account_masked: Mapped[str | None] = mapped_column(String(64))
    bank_account_enc: Mapped[str | None] = mapped_column(Text)
    bank_code: Mapped[str | None] = mapped_column(String(20))
    account_type: Mapped[str | None] = mapped_column(String(40))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_by: Mapped[str] = mapped_column(String(36), nullable=False)


class Contract(Base):
    __tablename__ = "hcm_contract"
    __table_args__ = (Index("ix_hcm_contract_employee", "tenant_id", "employee_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hcm_employee.id"), nullable=False)
    contract_type: Mapped[str] = mapped_column(String(30), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date)
    salary_base: Mapped[Decimal] = mapped_column(MoneyAmount, nullable=False)
    salary_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    pay_frequency: Mapped[str] = mapped_column(String(20), nullable=False)
    work_center: Mapped[str | None] = mapped_column(String(200))
    city: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(36), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LeaveBalance(Base):
    __tablename__ = "hcm_leave_balance"
    __table_args__ = (
        UniqueConstraint("tenant_id", "employee_id", "leave_type", name="uq_hcm_leave_balance"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hcm_employee.id"), nullable=False)
    leave_type: Mapped[str] = mapped_column(String(20), nullable=False)
    balance_days: Mapped[Decimal] = mapped_column(MoneyAmount, nullable=False)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)


class LeaveRequest(Base):
    __tablename__ = "hcm_leave_request"
    __table_args__ = (Index("ix_hcm_leave_request_tenant", "tenant_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hcm_employee.id"), nullable=False)
    leave_type: Mapped[str] = mapped_column(String(20), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    days: Mapped[Decimal] = mapped_column(MoneyAmount, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    approver_user_id: Mapped[str | None] = mapped_column(String(36))
    reason: Mapped[str | None] = mapped_column(String(500))


class PayElement(Base):
    __tablename__ = "hcm_pay_element"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_hcm_pay_element_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    element_class: Mapped[str] = mapped_column(String(30), nullable=False)
    calc_method: Mapped[str] = mapped_column(String(20), nullable=False)
    taxable: Mapped[bool] = mapped_column(nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")


class PayrollParam(Base):
    __tablename__ = "hcm_payroll_param"
    __table_args__ = (Index("ix_hcm_payroll_param_key", "tenant_id", "key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    value_json: Mapped[object] = mapped_column(JSON, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)


class PayrollPeriod(Base):
    __tablename__ = "hcm_payroll_period"
    __table_args__ = (
        UniqueConstraint("tenant_id", "legal_entity_master_id", "code", name="uq_hcm_period_code"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    legal_entity_master_id: Mapped[str] = mapped_column(String(36), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    pay_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")


class PayrollRun(Base):
    __tablename__ = "hcm_payroll_run"
    __table_args__ = (Index("ix_hcm_payroll_run_period", "tenant_id", "period_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    period_id: Mapped[str] = mapped_column(ForeignKey("hcm_payroll_period.id"), nullable=False)
    legal_entity_master_id: Mapped[str] = mapped_column(String(36), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    run_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="regular")
    calculated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    calculated_by: Mapped[str | None] = mapped_column(String(36))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[str | None] = mapped_column(String(36))
    erp_journal_id: Mapped[str | None] = mapped_column(String(36))
    dian_ne_status: Mapped[str | None] = mapped_column(String(20))
    aggregate_totals: Mapped[dict] = mapped_column(JSON, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(36), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PayrollInput(Base):
    __tablename__ = "hcm_payroll_input"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "payroll_run_id",
            "employee_id",
            "code",
            name="uq_hcm_payroll_input",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    payroll_run_id: Mapped[str] = mapped_column(ForeignKey("hcm_payroll_run.id"), nullable=False)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hcm_employee.id"), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(MoneyAmount, nullable=False)


class PayrollLine(Base):
    __tablename__ = "hcm_payroll_line"
    __table_args__ = (Index("ix_hcm_payroll_line_run", "tenant_id", "payroll_run_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    payroll_run_id: Mapped[str] = mapped_column(ForeignKey("hcm_payroll_run.id"), nullable=False)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hcm_employee.id"), nullable=False)
    employee_master_id: Mapped[str] = mapped_column(String(36), nullable=False)
    pay_element_id: Mapped[str] = mapped_column(ForeignKey("hcm_pay_element.id"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MoneyAmount, nullable=False)
    quantity: Mapped[Decimal | None] = mapped_column(MoneyAmount)
    rate: Mapped[Decimal | None] = mapped_column(MoneyAmount)


class Payslip(Base):
    __tablename__ = "hcm_payslip"
    __table_args__ = (Index("ix_hcm_payslip_employee", "tenant_id", "employee_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    payroll_run_id: Mapped[str] = mapped_column(ForeignKey("hcm_payroll_run.id"), nullable=False)
    employee_id: Mapped[str] = mapped_column(ForeignKey("hcm_employee.id"), nullable=False)
    net_pay: Mapped[Decimal] = mapped_column(MoneyAmount, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    document_ref: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="generated")


class PayrollGlMap(Base):
    __tablename__ = "hcm_payroll_gl_map"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "pay_element_id",
            "account_code",
            "side",
            name="uq_hcm_gl_map_item",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    pay_element_id: Mapped[str] = mapped_column(ForeignKey("hcm_pay_element.id"), nullable=False)
    account_code: Mapped[str] = mapped_column(String(40), nullable=False)
    side: Mapped[str] = mapped_column(String(10), nullable=False)


class OutboxEvent(Base):
    __tablename__ = "hcm_outbox"
    __table_args__ = (Index("ix_hcm_outbox_pending", "tenant_id", "published_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Idempotency(Base):
    __tablename__ = "hcm_idempotency"
    __table_args__ = (UniqueConstraint("tenant_id", "idempotency_key", name="uq_hcm_idempotency"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    etag: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    __tablename__ = "hcm_audit"
    __table_args__ = (Index("ix_hcm_audit_tenant", "tenant_id", "at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    entity: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(36), nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
