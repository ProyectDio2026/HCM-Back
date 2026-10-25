"""Esquema HCM. En PostgreSQL activa aislamiento por tenant."""

from alembic import op

from dio_hcm.models import Base

revision = "0001_hcm"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind)
    if bind.dialect.name != "postgresql":
        return
    for table in Base.metadata.tables.values():
        name = table.name
        op.execute(f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {name} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {name}_tenant ON {name}
            USING (tenant_id = current_setting('dio.tenant_id', true))
            WITH CHECK (tenant_id = current_setting('dio.tenant_id', true))
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table in Base.metadata.tables.values():
            op.execute(f"DROP POLICY IF EXISTS {table.name}_tenant ON {table.name}")
    Base.metadata.drop_all(bind)
