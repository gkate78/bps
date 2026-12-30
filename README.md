# BPS

Bills payment and shop register for a small business: a print shop that also takes bill payments, mobile loads and GCash/Maya cash-ins and cash-outs at one counter.

## Live App
- Online demo, with made-up data only: [https://bps.apps.vibecamp.ph](https://bps.apps.vibecamp.ph). The shop's own copy runs on the shop computer (see [Everyday local use](#everyday-local-use-linuxwsl)).

## What BPS Does
BPS keeps every peso at the counter accounted for:

- **Bills**: encode customers' bills with each biller's charges, prevent double entry, and track each bill until it's paid to the biller, with its reference, channel and who handled it.
- **Shop register** (`/pos`): one sale for services, loads, GCash/Maya cash-ins and cash-outs and bills, paid in one go (cash, e-wallet, bank or split), with 58 mm receipts.
- **End of day**: one count for the cash drawer and each GCash/Maya account, expected against counted, with drawer handovers between cashiers.
- **Reports and Insights**: income by source and period, which billers and customers matter, when the counter is busiest, and late payments.
- **Stock, design jobs and job orders** for the print shop side.
- **Safe data**: backups on every start that are checked by restoring them, a Google Sheet copy, audit logs, and versioned database migrations.

The full list is in [docs/FEATURES.md](docs/FEATURES.md).

## Documentation
The public docs keep general information only; the detailed business records (prices, fees, costs and fixes to live data) are kept in a private repo.

- [Case study](docs/case-study/README.md): the problem, the data, the architecture, the data model, the design decisions, the reports, and what's next. Start here to understand or take over the project.
- [docs/FEATURES.md](docs/FEATURES.md): every feature in detail.
- [docs/recovery_runbook.md](docs/recovery_runbook.md): what to do when BPS breaks.
- [docs/WORKFLOW.md](docs/WORKFLOW.md), [docs/BACKLOG.md](docs/BACKLOG.md), [docs/DECISIONS.md](docs/DECISIONS.md): how work is planned, what's next, and why things are the way they are.

## Local Development
Runs on Python 3.14 (`.python-version`; the Docker image and CI use the same). Every package is locked to an exact version and hash in `requirements.txt` (tools for tests and checks: `requirements-dev.txt`), so each install gets the same code. `sqlmodel` is pinned to 0.0.44: later versions reject the timezone-naive datetimes the app stores.

To add or upgrade a package, edit `requirements.in` (or `requirements-dev.in`) and lock again:
```bash
uv pip compile requirements.in --generate-hashes --python-version 3.14 -o requirements.txt
uv pip compile requirements-dev.in --generate-hashes --python-version 3.14 -o requirements-dev.txt
venv/bin/pip install --require-hashes -r requirements-dev.txt
```
CI fails when a `.in` file was changed without locking.

### Run (Linux/macOS)
```bash
python3.14 -m venv venv
source venv/bin/activate
pip install --require-hashes -r requirements.txt
SESSION_SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))') POS_ENABLED=1 uvicorn main:app --reload --port 8001
```

Open locally: `http://localhost:8001/auth/signin`. `POS_ENABLED=1` turns on the shop register (`/pos`); leave it out to test the bills-only version. `TAXES_PAGE=1` adds the owner's Taxes page (the shop computer only; the online demo leaves it out). This uses the throwaway `bills_admin.db` in the project folder (test data only, never your real data). Port 8000 is left for everyday use (`run_local.sh`, below), so both can run at once. Use `localhost` for testing and `127.0.0.1` for everyday use: the browser keeps their sign-ins apart (on the same host, signing in on one port signs you out of the other).

### Everyday local use (Linux/WSL)
Keep real data separate from development so code changes and test imports never touch it:

```bash
./scripts/run_local.sh          # start on http://127.0.0.1:8000, backing up first and checking the backup restores
./scripts/run_local.sh backup   # back up and check the backup restores, without starting (use it after a git pull)
```

- Data lives in `~/bps-data/` (override with `BPS_DATA_DIR`): `bills_admin.db`, `.env` (generated with a random `SESSION_SECRET`), and `backups/` (last 30 kept, set `BPS_BACKUP_KEEP` to change).
- For development, run `SESSION_SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))') POS_ENABLED=1 uvicorn main:app --reload --port 8001` and open `http://localhost:8001`; it uses the throwaway `bills_admin.db` in the project folder.
- `PORT` changes the port, e.g. `PORT=8002 ./scripts/run_local.sh`.
- Each start checks the backup it just made (`scripts/check_backup.py`: SQLite's integrity check, then the app started on a copy, then row counts against the live database) and warns if it couldn't be restored; BPS starts either way.
- To restore a backup, or for anything else that breaks, follow [docs/recovery_runbook.md](docs/recovery_runbook.md): it sets the current database and its journal file aside first, so nothing is lost by a restore.
- New model columns reach existing databases through an Alembic revision (see Database changes below), never a step in `app/database.py`.

### Using BPS from other shop computers
One computer runs BPS and keeps the database; other computers on the shop network use a browser.

One-time setup on the computer that runs BPS:
1. In PowerShell **as Administrator**, from the project folder (e.g. `\\wsl.localhost\Ubuntu\home\<you>\projects\bps`):
   `powershell -ExecutionPolicy Bypass -File scripts\windows-network-setup.ps1`
   It switches WSL to mirrored networking, asks before marking the current network Private (answer yes only on the shop's own network), and opens port 8000 on Private networks to local-network addresses only. Undo the firewall rules with `-Remove`.
2. Run `wsl --shutdown`, reopen WSL, then start BPS with `./scripts/run_local.sh lan`. It prints the address for shop computers, e.g. `http://192.168.1.20:8000`.

Notes: traffic on the shop network is plain HTTP, so only use `lan` mode on a network you control. The BPS computer must stay on and awake while others use it. `./scripts/run_local.sh` without `lan` stays this-computer-only. Remote access from outside the shop is not set up (see DEC-042); the script's `-AllowTailscale` switch exists for if Tailscale is adopted later.

### Maintenance scripts
Run from the project root with `venv/bin/python`. Data-changing scripts are dry runs unless `--apply` is passed; back up first with `./scripts/run_local.sh backup`.

| Script | Purpose |
|---|---|
| `scripts/backup_db.py --db <path>` | Consistent SQLite backup (used by `run_local.sh`) |
| `scripts/check_backup.py --db <path> [--backup <file>]` | Proves a backup can be restored, reading only: integrity check and the app started on a temporary copy, row counts against the live database; the newest backup unless `--backup` names one (used by `run_local.sh` and CI) |
| `scripts/repair_txn_times.py --db <path>` | Restore time of day on records imported before DATE values with times were kept |
| `scripts/clean_phone_numbers.py --db <path>` | Normalize stored phone numbers (blank `NA`, restore dropped leading 0) and fill customers' missing phones |
| `scripts/apply_file_amounts.py --db <path>` | Put the import file's own amounts back on records imported before file amounts were kept, flagging differences for review |
| `scripts/db_view.py` | Read-only database preview |
| `scripts/make_demo_data.py [--dir ~/bps-demo] [--days 120] [--force] [--random-pins]` | Build a separate demo database with synthetic bills, two weeks of register data (pick list, stock with restocks and counts, sales with bills, split and GCash/Maya payments, tarpaulins and ID pictures, design jobs, rejects, days closed at End of day), demo accounts and a messy CSV for the import demo (customers are famous artists from history and every phone number is 0900 000 XXXX, so no one takes them for real customers); run it with `PORT=8002 BPS_DATA_DIR=~/bps-demo ./scripts/run_local.sh` and open `http://localhost:8002`. Refuses `~/bps-data` and the project folder. For an online demo, run it in the app's container with `--dir` set to `DATABASE_DIR`, `--force --random-pins` (the PINs in the script are public), then restart the app |
| `scripts/import_cashreg.py --from <cashreg.db> --db <path>` | One-time move of the standalone shop register's data into BPS (users matched by phone; backs up first; refuses if BPS already has register sales) |

### Windows (PowerShell) quickstart
```powershell
./scripts/dev.ps1 setup
./scripts/dev.ps1 run
```

### Quick checks
```powershell
./scripts/dev.ps1 check
```

### Tests
```bash
venv/bin/pip install --require-hashes -r requirements-dev.txt
venv/bin/python -m pytest -q
venv/bin/ruff check .        # lint: real mistakes only for now (pyproject.toml)
scripts/smoke_test.sh        # starts the app on an empty data folder and checks it comes up
```
**CI** (`.github/workflows/ci.yml`) runs all of these on every push to `main` or a `feature/`, `fix/` or `chore/` branch and on pull requests, with the locked packages, and checks the locks match the `.in` files and that the Docker image builds. It uses only made-up data.
Each test runs the app against its own temporary database (`tests/conftest.py`), on a fixed day and time (Wednesday 2026-11-18 10:00, the clock still ticking from there), so results don't depend on when they're run. To check day, month and year boundaries, run them on another day: `BPS_TEST_CLOCK="2026-12-31 10:00" venv/bin/python -m pytest -q` (CI does this for a month end, just after midnight, New Year's Eve and a leap day). Every date and time is read through `app/clock.py`, in the app and the tests: timestamps are stored as the shop's local time and days are cut on the shop's zone (`BPS_TIMEZONE`, default Asia/Manila), whatever zone the computer is set to (the online server runs on UTC). `tests/pos/test_time_zone.py` fails if anything reads the computer's clock directly. `tests/pos/test_schema.py` checks that a new database and a real old one (`tests/fixtures/schema_0001_baseline.sql`, table definitions only), once upgraded, both match the models exactly.

### Database changes (Alembic)
Schema changes are Alembic revisions in `app/migrations/versions/`. The app runs them at startup (`app/migrate.py`) and saves a copy of the database in `<database folder>/backups/` before any runs. A new database is made from the models and marked as up to date. To add a change, write a revision (`venv/bin/alembic revision -m "what changes"`), fill in `upgrade()` and `downgrade()`, and add a test that runs it on an old-style database (see `tests/pos/test_data_practices.py`). `DATABASE_DIR=~/bps-data venv/bin/alembic current` shows where a database stands. Don't add columns in `app/database.py`: its old column steps are frozen. Data changes the same way: an Alembic revision, never a step at startup (the app changes no data when it starts, DEC-110). Text kept in uppercase (names, accounts, notes, references) is uppercased and trimmed when it's saved (`app/uppercase.py`). Fixes to the live data are saved, reviewed scripts with a dry run, a backup and an audit row, kept privately with the business records.

Money is stored in whole centavos (`<name>_cents` INTEGER columns, `app/money.py`); the code reads and writes pesos and each value is rounded half-up to the centavo. When a bill or a part is paid to the biller, what left the drawer, wallet or card is saved with it (`app/payouts.py`).

## Environment Notes
### Session secret (required)
BPS won't start without `SESSION_SECRET`, the key that signs sign-in cookies. `scripts/run_local.sh` creates one in `~/bps-data/.env`; anywhere else (Docker, Dokploy), set it to a long random value:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Changing it signs everyone out.

### OTP development mode
Signup uses OTP verification before account creation. By default, OTP runs in local stub mode and logs OTP codes in server output.

```bash
export OTP_PROVIDER=local
export OTP_TTL_SECONDS=300
export PIN_MAX_FAILED_ATTEMPTS=5
export PIN_LOCKOUT_MINUTES=15
export PIN_WEAK_LIST=0000,1111,1234,4321
export COMMS_ENABLED=0   # customer SMS confirmations: off until a provider is set up (1 = on)
export COMMS_PROVIDER=local
export COMMS_DEFAULT_CHANNEL=sms
```

PIN recovery is available at `Forgot PIN` (`/auth/pin/reset`).

### Role phone configuration
Set admin phones (comma-separated):

```bash
export ADMIN_PHONES=09171234567,09179998888
```

Set encoder phones (comma-separated):

```bash
export ENCODER_PHONES=09175556666,09174443333
```

If a signed-up phone is not configured as admin/encoder, it is treated as `customer`.

## CSV Import Format
Headers are matched ignoring case and extra spaces. `DATE` (or `DATE/TIME`), `ACCOUNT`, `BILLER`, and `NAME` are required: a file missing any of them is rejected before import with a message naming the missing columns. Columns with no usable header (blank or `#NAME?`) are ignored and reported as a warning.

Supported headers:
- `DATE` or `DATE/TIME` (a `DATE` value may include a time, e.g. `1/2/2026 9:14:12`, which is kept)
- `ACCOUNT`
- `BILLER`
- `NAME`
- `NUMBER` or `CP NUM`
- `AMT` or `BILL AMT`
- `LATE_CHARGE`, `LATE CHARGE`, or legacy `AMT2`
- `CHARGE` or `SERVICE CHARGE`
- `TOTAL`
- `CASH`
- `CHANGE`
- `DUE DATE`
- `NOTES`
- `REFERENCE`
- `confirmation_reference` (optional)
- `payment_reference` (optional)
- `payment_method` (optional)
- `payment_channel` (optional)

Import behavior:
- The file's own late charge, charge, total, and change are kept (they are what was actually collected); blank cells fall back to the biller rules. Rows whose amounts don't add up or differ from the rules are imported and flagged in **Records → Amounts to review**. Editing such a record keeps its amounts unless an amount-related field changes.
- Spreadsheet placeholders (`#N/A`, `#NAME?`, `NA`, ...) are treated as blank.
- Phone numbers are normalized: a dropped leading 0 is restored (`9171234567` → `09171234567`), `+63` becomes `0`, number-formatted cells like `9,171,234,567.00` are read correctly, and placeholders or dates become blank.
- Saved customer details are never overwritten with blank values or with rows older than the account's latest payment, so importing an older file can't revert newer names or phone numbers.
- Rows for billers without an active rule are skipped; the result lists each skipped or duplicate row with its reason.
- If `payment_reference` is blank and `REFERENCE` exists, `payment_reference` falls back to `REFERENCE`
- Import sets operational defaults for curated records (`payment_method=CASH`, `payment_channel=CASH`, and missing references fallback to `reference`)
- Every row is also persisted to immutable `bill_record_import_raw` with `import_batch_id` for traceability

Sample files:
- `import_bill_records_starter.csv`
- `sample_biller_rules.csv`

`sample_biller_rules.csv` headers:
- `BILLER`, `SERVICE_CHARGE`, `CASH`, `GCASH`, `MAYA`, `BAYAD`, `BPI CREDIT CARD`, `BPI`, `LATE_CHARGE`, `ACCOUNT_DIGITS`, `IS_ACTIVE`, `ACCOUNT_FORMAT` (optional: `NUMERIC` or `ALPHANUMERIC`; when omitted, existing rules keep their format and new ones are `NUMERIC`)
