from alembic import context

from dio_hcm.db import make_engine
from dio_hcm.models import Base
from dio_hcm.settings import Settings

config = context.config
target_metadata = Base.metadata


def run_migrations_online() -> None:
    settings = Settings()
    schema = settings.resolved_schema()
    engine = make_engine(settings.resolved_database_url(), schema)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, version_table_schema=schema)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
