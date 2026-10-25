"""Tipo de corrida y novedades de tiempo. Idempotente si 0001 ya creó el modelo nuevo."""

from alembic import op
from sqlalchemy import inspect

from dio_hcm.models import PayrollInput

revision = "0002_payroll_inputs"
down_revision = "0001_hcm"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())
    if "hcm_payroll_run" in tables:
        columns = {column["name"] for column in inspector.get_columns("hcm_payroll_run")}
        if "run_kind" not in columns:
            op.execute(
                "ALTER TABLE hcm_payroll_run ADD COLUMN run_kind VARCHAR(20) NOT NULL DEFAULT 'regular'"
            )
    if "hcm_payroll_input" in tables:
        return
    PayrollInput.__table__.create(bind)
    if bind.dialect.name != "postgresql":
        return
    op.execute("ALTER TABLE hcm_payroll_input ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE hcm_payroll_input FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY hcm_payroll_input_tenant ON hcm_payroll_input
        USING (tenant_id = current_setting('dio.tenant_id', true))
        WITH CHECK (tenant_id = current_setting('dio.tenant_id', true))
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "hcm_payroll_input" in inspector.get_table_names():
        if bind.dialect.name == "postgresql":
            op.execute("DROP POLICY IF EXISTS hcm_payroll_input_tenant ON hcm_payroll_input")
        op.drop_table("hcm_payroll_input")
    columns = {column["name"] for column in inspector.get_columns("hcm_payroll_run")}
    if "run_kind" in columns:
        op.drop_column("hcm_payroll_run", "run_kind")
