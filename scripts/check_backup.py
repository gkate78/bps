#!/usr/bin/env python3
"""
Prove a database backup can be restored (BPS-320): copy it to a temporary folder and check the copy.

1. SQLite's own integrity check finds no damage.
2. The app starts on the copy, as it would after a restore (its own start-up in a separate process: tables and
   columns a database from before 11-29 lacks, then the migrations), and the result matches the app's models
   exactly (so today's code can open it).
3. Row counts, backup next to live: the live database normally has as many rows or more. Fewer is shown as a
   warning, not a failure: deleting a bill is allowed, losing a day of sales is not.

Reads the backup and the live database only (the live one read-only); everything else happens in a temporary
folder that is removed afterwards. Exit code 0: restorable; 1: not; 2: nothing to check.

    venv/bin/python scripts/check_backup.py --db ~/bps-data/bills_admin.db               # newest backup
    venv/bin/python scripts/check_backup.py --db ~/bps-data/bills_admin.db --backup FILE  # a chosen one
"""
import argparse
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# The app's start-up (main.lifespan: bills, then the register), run in a child process whose DATABASE_DIR is the
# temporary folder, so it opens the copy exactly as it would open a restored database.
START_APP = """
import asyncio
import main

async def start():
    async with main.lifespan(main.app):
        pass

asyncio.run(start())
"""

# Tables worth naming when the live database has fewer rows than the backup: the money and the work.
KEY_TABLES = ("bill_records", "bill_payments", "pos_sales", "pos_sale_lines", "pos_wallet_txns", "pos_day_closes",
              "pos_stock_moves", "user_accounts")


def newest_backup(folder: Path) -> Path | None:
    backups = [p for p in folder.glob("*.db") if p.is_file()]
    return max(backups, key=lambda p: p.stat().st_mtime) if backups else None


def _copy(source: Path, target: Path) -> None:
    """SQLite's backup API, reading the source read-only: a consistent copy, and the backup file is never touched."""
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def row_counts(path: Path) -> dict[str, int]:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {name: conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0] for name in names}
    finally:
        conn.close()


def integrity(path: Path) -> list[str]:
    conn = sqlite3.connect(path)
    try:
        result = [r[0] for r in conn.execute("PRAGMA integrity_check")]
    except sqlite3.Error as exc:  # damaged badly enough that the check itself can't run
        return [str(exc)]
    finally:
        conn.close()
    return [] if result == ["ok"] else result


def version(path: Path) -> str | None:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def start_app(path: Path) -> None:
    """Start the app (bills and register) on the copy, then stop it. Migrations alone aren't enough: a database from
    before Alembic (11-29) also needs the tables and columns the app adds at start-up before the baseline."""
    if path.name != "bills_admin.db":
        raise ValueError(f"the copy must be named bills_admin.db, not {path.name}")
    env = {**os.environ, "DATABASE_DIR": str(path.parent), "POS_ENABLED": "1"}
    # The app only starts and stops here, so no cookie is ever signed: a throwaway key when none is set (BPS-340).
    env.setdefault("SESSION_SECRET", secrets.token_hex(32))
    result = subprocess.run([sys.executable, "-c", START_APP], cwd=ROOT, env=env, capture_output=True, text=True)
    if result.returncode != 0:
        last = (result.stderr or result.stdout).strip().splitlines()[-1:] or ["no output"]
        raise RuntimeError(f"the app didn't start on the copy: {last[0]}")


def upgrade_and_compare(path: Path) -> list:
    """Start the app on the copy, then compare it with the models (as tests/pos/test_schema.py)."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from sqlalchemy import create_engine
    from sqlmodel import SQLModel

    import app.models  # noqa: F401  (all tables on SQLModel.metadata)
    import pos.models  # noqa: F401

    start_app(path)
    url = f"sqlite:///{path}"
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), SQLModel.metadata)
    finally:
        engine.dispose()


def _check(backup: Path, live: Path | None) -> bool:
    print(f"Backup: {backup} ({backup.stat().st_size / 1024 / 1024:.1f} MB)")
    ok = True
    with tempfile.TemporaryDirectory(prefix="bps-restore-check-") as tmp:
        copy = Path(tmp) / "bills_admin.db"
        try:
            _copy(backup, copy)
        except sqlite3.Error as exc:
            print(f"FAIL  can't be read as a database: {exc}")
            return False

        damage = integrity(copy)
        if damage:
            print(f"FAIL  integrity check: {'; '.join(damage[:5])}")
            return False
        print("OK    integrity check")

        counts = row_counts(copy)
        if not counts.get("bill_records") and not counts.get("pos_sales"):
            if _has_work(live):
                print("FAIL  no bills and no sales, while the live database has them: not a backup of this shop")
                return False
            print("      no bills or sales yet (a new shop): checked as an empty database")

        before = version(copy)
        try:
            differences = upgrade_and_compare(copy)
        except Exception as exc:  # any failure here means today's code can't open the restored database
            print(f"FAIL  starting the app on the copy ({before}): {exc}")
            return False
        after = version(copy)
        moved = f"from {before} to {after}" if before != after else f"already at {after}"
        if differences:
            print(f"FAIL  migrations ran ({moved}) but {len(differences)} difference(s) from the models remain:")
            for diff in differences[:5]:
                print(f"        {diff}")
            ok = False
        else:
            print(f"OK    opens with today's code (migrations {moved}; matches the models)")
        if integrity(copy):
            print("FAIL  integrity check after the migrations")
            ok = False

    if live is None or not live.exists():
        print("      (no live database given: row counts not compared)")
    elif live.resolve() == backup.resolve():
        print("      (the backup is the live database: row counts not compared)")
    else:
        try:
            now = row_counts(live)
        except sqlite3.Error as exc:  # the live database is the damaged one: the backup's verdict still stands
            print(f"WARN  the live database can't be read ({exc}): it may be damaged.")
            print("      If this backup is RESTORABLE, restore it (docs/recovery_runbook.md, \"Restore a backup\").")
            return ok
        fewer = [t for t in counts if t in now and now[t] < counts[t]]
        print(f"      rows: {sum(counts.values()):,} in the backup, {sum(now.values()):,} live")
        for table in KEY_TABLES:
            if table in counts or table in now:
                print(f"        {table:<18} {counts.get(table, 0):>9,} backup  {now.get(table, 0):>9,} live")
        if fewer:
            named = ", ".join(f"{t} ({counts[t]:,} → {now[t]:,})" for t in fewer)
            print(f"WARN  the live database has fewer rows than the backup in: {named}")
            print("      Deleted bills or cleared drafts explain a few; a big drop means data went missing:")
            print("      see docs/recovery_runbook.md before anything else changes.")

    return ok


def _has_work(live: Path | None) -> bool:
    """Whether the live database holds any bill or sale (unreadable counts as yes: the backup must stand on its own)."""
    if live is None or not live.exists():
        return True
    try:
        counts = row_counts(live)
    except sqlite3.Error:
        return True
    return bool(counts.get("bill_records") or counts.get("pos_sales"))


def check(backup: Path, live: Path | None) -> bool:
    ok = _check(backup, live)
    print("RESTORABLE" if ok else "NOT RESTORABLE: use an older backup (docs/recovery_runbook.md)")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="Check that a BPS database backup can be restored.")
    parser.add_argument("--db", default="bills_admin.db", help="The live database (read only; its backups/ folder is searched)")
    parser.add_argument("--backup", default=None, help="The backup to check (default: the newest in <db folder>/backups)")
    args = parser.parse_args()

    live = Path(args.db).expanduser()
    if args.backup:
        backup = Path(args.backup).expanduser()
        if not backup.is_file():
            print(f"No backup at {backup}.")
            return 2
    else:
        backup = newest_backup(live.parent / "backups")
        if backup is None:
            print(f"No backups in {live.parent / 'backups'}: nothing to check.")
            return 2
    return 0 if check(backup, live) else 1


if __name__ == "__main__":
    sys.exit(main())
