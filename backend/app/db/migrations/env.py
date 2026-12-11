from __future__ import annotations

from alembic import context
from sqlalchemy import text

import app.db.models  # noqa: F401  (register tables)
from app.db.base import Base
from app.db.session import engine

target_metadata = Base.metadata


def run_migrations_online() -> None:
    with engine.connect() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        connection.commit()
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
