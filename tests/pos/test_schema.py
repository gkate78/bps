"""One schema, however the database was made (BPS-318): a new database (made from the models) and a real old one
(tests/fixtures/schema_0001_baseline.sql, upgraded by the app's own startup) both match the models exactly."""
import sqlite3
from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from app import database as app_database

BASELINE_SCHEMA = Path(__file__).resolve().parents[1] / "fixtures" / "schema_0001_baseline.sql"
HEAD = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()


def start_app(path: Path, monkeypatch) -> None:
    """Start BPS (bills and register) on this database file, as the shop computer does, then stop it."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    monkeypatch.setattr(app_database, "engine", engine)
    monkeypatch.setattr(app_database, "AsyncSessionLocal", async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False))
    from main import app

    with TestClient(app):
        pass


def differences(path: Path) -> list:
    import app.models  # noqa: F401  (all tables on SQLModel.metadata)
    import pos.models  # noqa: F401

    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn, opts={"compare_type": True})
            return compare_metadata(context, SQLModel.metadata)
    finally:
        engine.dispose()


def version(path: Path) -> str:
    with sqlite3.connect(path) as conn:
        return conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]


def test_a_new_database_matches_the_models(tmp_path, monkeypatch):
    db = tmp_path / "new.db"
    start_app(db, monkeypatch)
    assert version(db) == HEAD
    assert differences(db) == []


def test_an_old_database_once_upgraded_matches_the_models(tmp_path, monkeypatch):
    db = tmp_path / "old.db"
    with sqlite3.connect(db) as conn:
        conn.executescript(BASELINE_SCHEMA.read_text())
        conn.executescript("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY);"
                           "INSERT INTO alembic_version VALUES ('0001_baseline');")
    assert differences(db) != []  # the old shape really is different
    start_app(db, monkeypatch)
    assert version(db) == HEAD
    assert differences(db) == []
