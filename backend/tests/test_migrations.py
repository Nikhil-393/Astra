import pytest
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import Base
from app.db.models import Spacecraft
from app.db.session import (
    SchemaRevisionError,
    check_schema_revision,
    initialize_database,
)


@pytest.fixture
def migration_database(tmp_path, monkeypatch):
    database_path = tmp_path / "migration_test.db"
    database_url = URL.create("sqlite", database=str(database_path)).render_as_string(
        hide_password=False
    )
    test_engine = create_engine(database_url)
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setattr("app.db.session.engine", test_engine)
    get_settings.cache_clear()
    yield test_engine
    get_settings.cache_clear()
    test_engine.dispose()


def test_startup_migrates_an_empty_database(migration_database):
    initialize_database()
    check_schema_revision()

    with migration_database.connect() as connection:
        assert MigrationContext.configure(connection).get_current_heads() == (
            "300e70068dce",
        )
    assert set(Base.metadata.tables).issubset(
        set(inspect(migration_database).get_table_names())
    )


def test_startup_stamps_matching_legacy_schema_without_losing_data(migration_database):
    Base.metadata.create_all(migration_database)
    with Session(migration_database) as db:
        db.add(Spacecraft(name="Preserved legacy record"))
        db.commit()

    initialize_database()
    check_schema_revision()

    with Session(migration_database) as db:
        assert db.query(Spacecraft).filter_by(name="Preserved legacy record").count() == 1


def test_startup_refuses_to_stamp_mismatched_non_empty_schema(migration_database):
    with migration_database.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE unrelated_legacy_table (id INTEGER PRIMARY KEY)")

    with pytest.raises(SchemaRevisionError, match="Refusing to modify"):
        initialize_database()

    assert "unrelated_legacy_table" in inspect(migration_database).get_table_names()
    assert "alembic_version" not in inspect(migration_database).get_table_names()
