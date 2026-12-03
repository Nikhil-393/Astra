from collections.abc import Generator

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.autogenerate import compare_metadata
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.base import Base
from app.db import models as _models  # noqa: F401


class SchemaRevisionError(RuntimeError):
    pass


def build_engine(database_url: str) -> Engine:
    if database_url.startswith("postgresql://"):
        database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    if database_url.startswith("sqlite:///") and not database_url.startswith("sqlite:////"):
        database_path = database_url.removeprefix("sqlite:///")
        if database_path != ":memory:":
            Path(database_path).parent.mkdir(parents=True, exist_ok=True)
    database_engine = create_engine(
        database_url,
        connect_args=connect_args,
        pool_pre_ping=True,
    )
    if database_url.startswith("sqlite"):
        @event.listens_for(database_engine, "connect")
        def enable_sqlite_foreign_keys(dbapi_connection, connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return database_engine


engine = build_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session


def check_database_connection() -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    check_schema_revision()


def _migration_config() -> Config:
    config_path = Path(__file__).resolve().parents[2] / "alembic.ini"
    config = Config(str(config_path))
    database_url = get_settings().database_url
    if database_url.startswith("postgresql://"):
        database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


def _schema_differences() -> list:
    with engine.connect() as connection:
        migration_context = MigrationContext.configure(connection)
        return compare_metadata(migration_context, Base.metadata)


def check_schema_revision() -> None:
    config = _migration_config()
    expected_heads = ScriptDirectory.from_config(config).get_heads()
    with engine.connect() as connection:
        current_heads = MigrationContext.configure(connection).get_current_heads()
    if set(current_heads) != set(expected_heads):
        current = ", ".join(current_heads) if current_heads else "unversioned"
        expected = ", ".join(expected_heads) if expected_heads else "no migration head"
        raise SchemaRevisionError(
            f"Database schema revision is {current}; expected {expected}. "
            "Run the documented Alembic migration procedure before serving requests."
        )


def initialize_database() -> None:
    config = _migration_config()
    with engine.connect() as connection:
        migration_context = MigrationContext.configure(connection)
        current_heads = migration_context.get_current_heads()
        application_tables = set(inspect(connection).get_table_names()) - {"alembic_version"}

    if not current_heads:
        if not application_tables:
            command.upgrade(config, "head")
        else:
            differences = _schema_differences()
            if differences:
                details = "; ".join(repr(difference) for difference in differences[:5])
                raise SchemaRevisionError(
                    "Refusing to modify an unversioned, non-empty database whose schema "
                    f"does not match the migration baseline: {details}"
                )
            command.stamp(config, "head")

    check_schema_revision()
