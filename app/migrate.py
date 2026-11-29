"""
Runs the database migrations (app/migrations) at startup.

- A new, empty database is made from the models and marked as up to date.
- A database made before Alembic is marked as the baseline, then brought up to date.
- Before any migration changes a database that has data, a copy is saved in <database folder>/backups/.
"""
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

BASELINE = "0001_baseline"
MIGRATIONS = Path(__file__).resolve().parent / "migrations"


def _config(sync_url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    config.set_main_option("sqlalchemy.url", sync_url)
    return config


def database_state(sync_url: str) -> str:
    """'fresh' (no tables yet), 'pre_alembic' (tables but no migration history) or 'managed'."""
    engine = create_engine(sync_url)
    try:
        names = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    if "alembic_version" in names:
        return "managed"
    return "pre_alembic" if "bill_records" in names else "fresh"


def _current(sync_url: str):
    engine = create_engine(sync_url)
    try:
        with engine.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()


def _backup(db_file: str, target: str) -> str:
    folder = Path(db_file).resolve().parent / "backups"
    folder.mkdir(exist_ok=True)
    stem = Path(db_file).stem
    path = folder / f"{stem}-before-migration-{target}-{datetime.now():%Y%m%d-%H%M%S}.db"
    src, dst = sqlite3.connect(db_file), sqlite3.connect(path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return str(path)


def run_migrations(sync_url: str, db_file: str, state: str) -> None:
    config = _config(sync_url)
    head = ScriptDirectory.from_config(config).get_current_head()
    if state == "fresh":
        command.stamp(config, "head")  # made from the models just now: already in the newest form
        return
    if state == "pre_alembic":
        command.stamp(config, BASELINE)
    if _current(sync_url) != head:
        if os.path.exists(db_file) and os.path.getsize(db_file):
            print(f"Database backup before migrating to {head}: {_backup(db_file, head)}")
        command.upgrade(config, "head")
