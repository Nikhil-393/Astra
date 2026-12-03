from concurrent.futures import ThreadPoolExecutor

from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.security import get_actor
from app.db.base import Base
from app.db.models import User


def test_concurrent_local_actor_creation_is_idempotent(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "researcher_api_token", None)
    monkeypatch.setattr(settings, "approver_api_token", None)
    monkeypatch.setattr(settings, "admin_api_token", None)
    engine = create_engine(
        URL.create("sqlite", database=str(tmp_path / "actors.db")),
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials="development-researcher")

    def resolve_actor(_):
        with session_factory() as db:
            return get_actor(credentials=credentials, db=db)

    try:
        with ThreadPoolExecutor(max_workers=8) as executor:
            actors = list(executor.map(resolve_actor, range(16)))

        assert len({actor.id for actor in actors}) == 1
        with session_factory() as db:
            assert db.scalar(select(func.count()).select_from(User)) == 1
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
