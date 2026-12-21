"""Backups proven restorable (BPS-320): scripts/check_backup.py copies a backup to a temporary folder, checks it, runs
the app on the copy and compares row counts with the live database, never changing either."""
import hashlib
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from app import clock
from app.models import BillRecord
from scripts import check_backup
from scripts.backup_db import backup

BASELINE_SCHEMA = Path(__file__).resolve().parents[1] / "fixtures" / "schema_0001_baseline.sql"
# Tables the shop's database didn't have yet in mid-November, before Alembic took over the schema (11-29).
ADDED_LATER = ("payment_channel_entries", "payment_channels", "bill_payments", "pos_tarp_jobs")


def bill(account: str) -> BillRecord:
    on = clock.today()
    return BillRecord(txn_date=on, txn_datetime=datetime.combine(on, datetime.min.time()), account=account,
                      biller="MERALCO", customer_name="SAMPLE", cp_number="", due_date=on, bill_amt=100, total=100,
                      cash=100, reference=f"REF-{account[-4:]}")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def live_with_bills(shop, tmp_path: Path, count: int = 3) -> Path:
    shop.add(*[bill(f"100000000{i}") for i in range(count)])
    return tmp_path / "bills_admin.db"


def test_a_good_backup_is_restorable_and_nothing_is_changed(shop, tmp_path, capsys):
    live = live_with_bills(shop, tmp_path)
    copy = backup(live, tmp_path / "backups", keep=30)
    before = (digest(live), digest(copy))

    assert check_backup.check(copy, live) is True
    out = capsys.readouterr().out
    assert "OK    integrity check" in out
    assert "already at" in out and "matches the models" in out
    assert "RESTORABLE" in out and "WARN" not in out
    assert (digest(live), digest(copy)) == before  # the live database and the backup are only read


def test_the_newest_backup_is_the_one_checked(tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    old, new = folder / "bills_admin-20261201-090000.db", folder / "bills_admin-before-migration-x.db"
    old.write_bytes(b"x")
    new.write_bytes(b"x")
    os.utime(old, (1, 1_000))
    os.utime(new, (1, 2_000))
    assert check_backup.newest_backup(folder) == new
    assert check_backup.newest_backup(tmp_path / "missing") is None


def test_a_damaged_backup_is_not_restorable(shop, tmp_path, capsys):
    live = live_with_bills(shop, tmp_path)
    copy = backup(live, tmp_path / "backups", keep=30)
    data = bytearray(copy.read_bytes())
    data[4096:8192] = b"\xff" * 4096  # a page in the middle overwritten, as a failing disk does
    copy.write_bytes(bytes(data))

    assert check_backup.check(copy, live) is False
    assert "NOT RESTORABLE" in capsys.readouterr().out


def test_a_file_that_isnt_a_database_is_not_restorable(tmp_path, capsys):
    junk = tmp_path / "bills_admin.db"
    junk.write_bytes(b"not a database" * 100)
    assert check_backup.check(junk, None) is False
    assert "FAIL" in capsys.readouterr().out


def test_an_empty_backup_of_a_shop_with_bills_is_not_restorable(shop, tmp_path, capsys):
    copy = backup(tmp_path / "bills_admin.db", tmp_path / "backups", keep=30)  # tables, but no bills and no sales
    live = live_with_bills(shop, tmp_path)
    assert check_backup.check(copy, live) is False
    assert "no bills and no sales, while the live database has them" in capsys.readouterr().out
    assert check_backup.check(copy, None) is False  # nothing to compare with: an empty file can't vouch for itself


def test_a_new_shop_with_no_bills_yet_is_not_a_failure(shop, tmp_path, capsys):
    live = tmp_path / "bills_admin.db"
    copy = backup(live, tmp_path / "backups", keep=30)
    assert check_backup.check(copy, live) is True
    out = capsys.readouterr().out
    assert "a new shop" in out and out.rstrip().endswith("RESTORABLE")


def test_start_up_backups_never_delete_the_other_kinds_or_themselves(shop, tmp_path):
    """Back up now and before-migration copies share the folder; the start-up copy prunes only its own kind."""
    live = live_with_bills(shop, tmp_path)
    folder = tmp_path / "backups"
    folder.mkdir()
    others = [folder / f"bills_admin-backup-now-20261201-{i:06d}.db" for i in range(30)]
    others += [folder / f"bills_admin-before-migration-{v}-20261201-090000.db" for v in ("0002_a", "0005_b", "0010_c")]
    for path in others:
        path.write_bytes(b"")
    for day in range(1, 6):  # earlier than the test clock (2026-11-18), as older start-up copies are
        (folder / f"bills_admin-202611{day:02d}-080000.db").write_bytes(b"")

    made = backup(live, folder, keep=3)

    assert made.exists()
    assert all(path.exists() for path in others)
    start_up = sorted(p.name for p in folder.glob("bills_admin-[0-9]*.db"))
    assert start_up == ["bills_admin-20261104-080000.db", "bills_admin-20261105-080000.db", made.name]


def test_a_backup_from_newer_code_cant_be_opened_by_this_code(shop, tmp_path, capsys):
    live = live_with_bills(shop, tmp_path)
    copy = backup(live, tmp_path / "backups", keep=30)
    with sqlite3.connect(copy) as conn:
        conn.execute("UPDATE alembic_version SET version_num = '9999_from_newer_code'")

    assert check_backup.check(copy, live) is False
    assert "FAIL  starting the app on the copy (9999_from_newer_code)" in capsys.readouterr().out


def a_backup_from_before_alembic(path: Path) -> Path:
    """The 11-29 tables without the ones added in November and with no migration history: a mid-November backup."""
    with sqlite3.connect(path) as conn:
        conn.executescript(BASELINE_SCHEMA.read_text())
        for table in ADDED_LATER:
            conn.execute(f"DROP TABLE {table}")
        required = [(name, kind) for _, name, kind, notnull, default, pk in conn.execute("PRAGMA table_info(bill_records)")
                    if notnull and default is None and not pk]
        values = [clock.today().isoformat() if "DATE" in kind.upper() else 0 if kind.upper() in ("INTEGER", "FLOAT", "BOOLEAN")
                  else "SAMPLE" for _, kind in required]
        conn.execute(f"INSERT INTO bill_records ({', '.join(n for n, _ in required)}) VALUES ({', '.join('?' * len(required))})",
                     values)
    return path


def test_a_backup_from_before_alembic_is_restorable(tmp_path, capsys):
    # The app adds the missing tables and columns at start-up and then runs the migrations; running the migrations
    # alone left these backups "NOT RESTORABLE" although the app opens them.
    old = a_backup_from_before_alembic(tmp_path / "bills_admin-before-cleanup-20261118-081000.db")
    before = digest(old)

    assert check_backup.check(old, None) is True
    out = capsys.readouterr().out
    assert "from None to" in out and "matches the models" in out and out.rstrip().endswith("RESTORABLE")
    assert digest(old) == before


def test_fewer_rows_live_than_in_the_backup_is_a_warning(shop, tmp_path, capsys):
    live = live_with_bills(shop, tmp_path, count=5)
    copy = backup(live, tmp_path / "backups", keep=30)
    with sqlite3.connect(live) as conn:
        conn.execute("DELETE FROM bill_records WHERE id > 2")

    assert check_backup.check(copy, live) is True  # the backup itself is fine
    out = capsys.readouterr().out
    assert "WARN  the live database has fewer rows than the backup in: bill_records (5 → 2)" in out


def test_a_good_backup_is_still_restorable_when_the_live_database_is_damaged(shop, tmp_path, capsys):
    live = live_with_bills(shop, tmp_path)
    copy = backup(live, tmp_path / "backups", keep=30)
    data = bytearray(live.read_bytes())
    data[8192:16384] = b"\xff" * 8192  # the live file damaged: the case a restore is for
    live.write_bytes(bytes(data))

    assert check_backup.check(copy, live) is True
    out = capsys.readouterr().out
    assert "WARN  the live database can't be read" in out and out.rstrip().endswith("RESTORABLE")


def test_no_backups_means_nothing_to_check(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["check_backup.py", "--db", str(tmp_path / "bills_admin.db")])
    assert check_backup.main() == 2
    assert "nothing to check" in capsys.readouterr().out
