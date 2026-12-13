"""
Backup to Google Sheets: a readable copy of bills and shop records in the shop's own Google Sheet.

BPS posts each table to an Apps Script web app in that sheet (pos/gsheets/backup_script.gs), which
replaces that table's tab. Only listed tables and columns are sent (no PINs, login codes or settings).
Not for restoring: the database backups in ~/bps-data/backups are.
"""
import asyncio
import json
import secrets
import urllib.error
import urllib.request
from datetime import datetime
from app import clock
from pathlib import Path

from sqlalchemy import text

from app import database as bps_db
from pos.controllers.settings_controller import add_audit, get_settings

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "gsheets" / "backup_script.gs"
URL_PREFIX = "https://script.google.com/macros/s/"
TIMEOUT_SECONDS = 120

BILL_AMOUNTS: set[str] = set()  # bills' money columns end in _cents now (app/money.py), so they're converted below

# (tab, SQL). Amount columns ending in _cents are sent in pesos without the suffix.
TABLES = (
    (
        "BILLS",
        "SELECT id, txn_datetime, txn_date, account, biller, customer_name, cp_number, bill_amt_cents,"
        " late_charge_cents, charge_cents, total_cents, cash_cents,"
        " change_amt_cents, due_date, notes, reference, confirmation_reference, payment_method, payment_channel,"
        " payment_reference, settled_at, biller_payout_cents, processed_by_user_id, created_by_user_id, amount_review,"
        " personal, statement_amt_cents, created_at, updated_at FROM bill_records ORDER BY id",
    ),
    ("BILL PAYMENTS TO BILLER", "SELECT * FROM bill_payments ORDER BY id"),
    ("CUSTOMERS", "SELECT * FROM customer_accounts ORDER BY id"),
    ("BILLERS", "SELECT * FROM biller_rules ORDER BY id"),
    ("STAFF", "SELECT id, first_name, last_name, role FROM user_accounts ORDER BY id"),
    ("SHOP SALES", "SELECT * FROM pos_sales ORDER BY id"),
    ("SHOP SALE LINES", "SELECT * FROM pos_sale_lines ORDER BY id"),
    ("JOB ORDER PAYMENTS", "SELECT * FROM pos_sale_payments ORDER BY id"),
    ("TARPAULIN JOBS", "SELECT * FROM pos_tarp_jobs ORDER BY id"),
    ("GCASH MAYA CASH-IN OUT", "SELECT * FROM pos_wallet_txns ORDER BY id"),
    ("END OF DAY", "SELECT * FROM pos_day_closes ORDER BY day"),
    ("END OF DAY GCASH MAYA", "SELECT * FROM pos_day_wallets ORDER BY day, wallet_id"),
    ("CASH MOVEMENTS", "SELECT * FROM pos_cash_movements ORDER BY id"),
    ("SHOP SERVICES", "SELECT * FROM pos_services ORDER BY id"),
    ("GCASH MAYA ACCOUNTS", "SELECT * FROM pos_wallets ORDER BY id"),
)

# Pending bills for the PAYMENT REFERENCES tab, oldest first (the sheet keeps what was typed beside them).
PENDING_SQL = (
    "SELECT txn_datetime, account, biller, bill_amt_cents, due_date, reference FROM bill_records"
    " WHERE TRIM(COALESCE(payment_reference, '')) = '' ORDER BY txn_datetime, id"
)

_running = asyncio.Lock()


class BackupError(Exception):
    pass


OLD_SCRIPT = (
    "The tabs were backed up, but PAYMENT REFERENCES needs the new script: Settings → Backup to Google Sheets → "
    "Set up (once) → Copy script, paste it in the sheet's Extensions → Apps Script, Save, then Deploy → Manage "
    "deployments → Edit → Version: New version → Deploy (the link stays the same)."
)


def valid_url(url: str) -> bool:
    return url.startswith(URL_PREFIX) and url.endswith("/exec") and len(url) <= 500


def new_password() -> str:
    return secrets.token_urlsafe(18)


def script_text(password: str) -> str:
    return SCRIPT_PATH.read_text(encoding="utf-8").replace("__PASSWORD__", password)


def _table(tab: str, columns: list[str], rows: list[tuple]) -> dict:
    names, formats, converters = [], [], []
    for i, name in enumerate(columns):
        values = [row[i] for row in rows if row[i] is not None]
        if name.endswith("_cents"):
            names.append(name[: -len("_cents")])
            formats.append("#,##0.00")
            converters.append(lambda v: v / 100)
            continue
        names.append(name)
        if name in BILL_AMOUNTS:
            formats.append("#,##0.00")
        elif any(isinstance(v, str) for v in values):
            formats.append("@")  # text: keeps phone numbers' leading 0 and dates as written
        else:
            formats.append("")
        converters.append(None)
    out_rows = [
        ["" if v is None else (convert(v) if convert else v) for v, convert in zip(row, converters)] for row in rows
    ]
    return {"tab": tab, "columns": names, "formats": formats, "rows": out_rows}


async def collect_tables() -> list[dict]:
    tables = []
    async with bps_db.AsyncSessionLocal() as db:
        for tab, sql in TABLES:
            result = await db.execute(text(sql))
            tables.append(_table(tab, list(result.keys()), [tuple(r) for r in result.fetchall()]))
    return tables


def _when(value, fmt: str) -> str:
    if not value:
        return ""
    if isinstance(value, str):
        for parse in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                value = datetime.strptime(value, parse)
                break
            except ValueError:
                continue
        else:
            return value
    return value.strftime(fmt)


async def collect_pending() -> list[list]:
    async with bps_db.AsyncSessionLocal() as db:
        rows = (await db.execute(text(PENDING_SQL))).fetchall()
    return [
        [_when(txn, "%m/%d/%Y %I:%M %p"), account or "", biller or "", round((amount or 0) / 100, 2),
         _when(due, "%m/%d/%Y"), reference or ""]
        for txn, account, biller, amount, due, reference in rows
    ]


def post_table(url: str, payload: dict) -> dict:
    """POST one table to the Apps Script web app (it answers through a redirect, which urllib follows)."""
    request = urllib.request.Request(
        url, data=json.dumps(payload, default=str).encode(), headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            body = response.read().decode("utf-8", "replace")
    except urllib.error.URLError as exc:
        raise BackupError(f"Couldn't reach Google ({getattr(exc, 'reason', exc)}). Check the internet connection.")
    except TimeoutError:
        raise BackupError("Google took too long to answer. Try again later.")
    try:
        answer = json.loads(body)
    except ValueError:
        raise BackupError("The link didn't answer like the BPS script. Check it's deployed as a Web app with access 'Anyone'.")
    if not answer.get("ok"):
        raise BackupError(f"Google Sheet said: {answer.get('error') or 'error'}")
    return answer


async def run_backup(trigger: str, user_id: int | None = None) -> str:
    """Send every table; records and returns the result message. Raises BackupError on failure."""
    if _running.locked():
        raise BackupError("A backup is already running.")
    async with _running:
        async with bps_db.AsyncSessionLocal() as db:
            s = await get_settings(db)
            url, password = s.gsheets_url or "", s.gsheets_password or ""
        if not url or not password:
            raise BackupError("Set up the Google Sheet link first.")
        sent_at = clock.now().strftime("%Y-%m-%d %H:%M")
        error, rows, pending = None, 0, []
        try:
            for table in await collect_tables():
                await asyncio.to_thread(post_table, url, {**table, "password": password, "sent_at": sent_at})
                rows += len(table["rows"])
            pending = await collect_pending()
            answer = await asyncio.to_thread(
                post_table, url, {"action": "pending_references", "rows": pending, "password": password, "sent_at": sent_at}
            )
            if "rows" not in answer:
                raise BackupError(OLD_SCRIPT)
        except BackupError as exc:
            error = str(exc)
            if "didn't answer like the BPS script" in error and rows:
                error = OLD_SCRIPT  # the tables went; only the new PAYMENT REFERENCES step failed
        message = error or f"Backed up {len(TABLES)} tabs ({rows:,} rows) and {len(pending):,} pending bills to PAYMENT REFERENCES"
        async with bps_db.AsyncSessionLocal() as db:
            s = await get_settings(db)
            s.gsheets_last_at = clock.now()
            s.gsheets_last_result = f"{'FAILED: ' if error else ''}{message} ({trigger})"[:500]
            db.add(s)
            add_audit(db, "gsheets", 1, "backup_failed" if error else "backup", user_id, {"trigger": trigger, "result": message})
            await db.commit()
        if error:
            raise BackupError(error)
        return message


async def backup_after_eod(user_id: int) -> None:
    """Background run after End of day is saved, when turned on; the result shows in Settings."""
    async with bps_db.AsyncSessionLocal() as db:
        s = await get_settings(db)
        if not (s.gsheets_after_eod and s.gsheets_url and s.gsheets_password):
            return
    try:
        await run_backup("after End of day", user_id)
    except BackupError:
        pass  # recorded in Settings


KEEP_COPIES = 30  # "Back up now" copies kept in the data folder's backups/ (oldest removed first)


def copy_database() -> str:
    """A full copy of the database next to it, in backups/ (SQLite's backup API: safe while the app runs)."""
    db_file = Path(bps_db.engine.url.database).resolve()
    folder = db_file.parent / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / f"{db_file.stem}-backup-now-{clock.now():%Y%m%d-%H%M%S}.db"
    import sqlite3

    src, dst = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True), sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    for old in sorted(folder.glob(f"{db_file.stem}-backup-now-*.db"))[:-KEEP_COPIES]:
        old.unlink()
    return target.name


async def backup_now(user_id: int) -> tuple[bool, str]:
    """The header's Back up now (any staff): a copy of the database on this computer, then the Google Sheet if set up."""
    try:
        name = await asyncio.to_thread(copy_database)
    except Exception as exc:  # disk full, folder not writable…
        return False, f"Couldn't copy the database: {exc}"
    parts = [f"Database copied on this computer ({name})."]
    async with bps_db.AsyncSessionLocal() as db:
        s = await get_settings(db)
        sheet = bool(s.gsheets_url and s.gsheets_password)
        add_audit(db, "backup", 1, "backup_now", user_id, {"file": name, "sheet": sheet})
        await db.commit()
    if not sheet:
        return True, parts[0] + " The Google Sheet backup isn't set up (admin: Settings → Register)."
    try:
        parts.append(await run_backup("Back up now", user_id) + ".")
    except BackupError as exc:
        return False, parts[0] + f" Google Sheet: {exc}"
    return True, " ".join(parts)
