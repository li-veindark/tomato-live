"""Model sanity checks. No database needed.

Importing catches errors like a missing import (NameError).
Compiling the Postgres DDL catches errors that only show up when SQLAlchemy
builds the SQL, such as a bad index condition.
"""

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable


def test_models_import_and_compile_to_postgres_ddl():
    import app.models  # noqa: F401  (registers every table on Base.metadata)
    from app.db import Base

    dialect = postgresql.dialect()
    for table in Base.metadata.sorted_tables:
        str(CreateTable(table).compile(dialect=dialect))
        for index in table.indexes:
            str(CreateIndex(index).compile(dialect=dialect))

    assert len(Base.metadata.tables) == 8
