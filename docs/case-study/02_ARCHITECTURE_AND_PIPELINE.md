# 02 · Architecture and pipeline

## Big picture

BPS is one FastAPI app with one SQLite database. The shop computer runs it, and every computer at the counter opens it in a browser. The register (`pos/`) is a package inside the same app that shares its sign-in, database and End of day. It is switched on by `POS_ENABLED=1`, which `run_local.sh` sets on the shop computer. The online demo runs with the register on too, with demo data; the owner's Taxes page is only where `TAXES_PAGE=1` is set, which `run_local.sh` does and the online demo doesn't.

```mermaid
flowchart LR
    subgraph Counter["Shop network"]
        B1["Cashier's browser"]
        B2["Owner's browser"]
        P["58 mm receipt printer"]
    end
    subgraph PC["Shop computer (WSL)"]
        APP["FastAPI app<br/>app/ (bills, auth, admin)<br/>pos/ (register)"]
        DB[("bills_admin.db<br/>SQLite")]
        BK[("backups/<br/>.db copies")]
    end
    GS["Shop's Google Sheet"]
    SMWD["Water district<br/>billing inquiry"]
    BANK[("Local bank<br/>statement database")]

    B1 & B2 -->|"HTTP on the shop network"| APP
    APP --> P
    APP <--> DB
    APP -->|"every start, Back up now,<br/>before migrations"| BK
    APP -->|"backup after End of day"| GS
    GS -->|"payment references"| APP
    SMWD -->|"payment lookups"| APP
    BANK -.->|"read only"| APP
```

The flow of one sale, from the counter to the reports:

```mermaid
flowchart LR
    S["Shop sale<br/>services, LOAD, CASH-IN,<br/>CASH-OUT, BILL"] --> V{"Server checks<br/>rights, duplicates,<br/>references, amounts"}
    V -->|refused| S
    V --> T1["pos_sales + lines<br/>+ payments"]
    V --> T2["pos_wallet_txns<br/>(cash-ins, cash-outs)"]
    V --> T3["bill_records<br/>(Pending)"]
    T3 -->|"payment reference entered"| T4["bill_records Processed<br/>+ payout fixed"]
    T1 & T2 & T3 & T4 --> R["End of day · Reports ·<br/>Insights · Card balances"]
```

Reports are not stored. They are calculated from the records each time a page opens, so they can't drift from the data. The exceptions are values that must not change afterwards: what a payment to the biller took out of the drawer, wallet or card is saved at the time it's paid ([DEC-092](../DECISIONS.md#stock-and-costs)), and End of day saves its counts.

## Tools and what each one does

| Tool | Role | Why this one |
|---|---|---|
| Python 3.14 | Everything on the server | The shop computer's version; the same in the venv, the Docker image and CI ([DEC-109](../DECISIONS.md#stock-and-costs)) |
| FastAPI + Uvicorn | Pages and JSON endpoints | Async, typed, light enough for one shop computer |
| SQLModel / SQLAlchemy (async, aiosqlite) | Models and queries | One class is both the table and the type the code uses |
| SQLite | The database, one file | No server to run or look after at the shop; a backup is a file copy ([04 · SQLite](04_DESIGN_DECISIONS.md#one-sqlite-file-on-the-shop-computer-not-a-hosted-database)) |
| Alembic | Versioned schema and data migrations | Every database change is a reviewed, repeatable step that runs at start-up ([DEC-093](../DECISIONS.md#stock-and-costs)) |
| Jinja templates + plain JavaScript | The pages | No build step; jQuery, DataTables and fonts are bundled so it works with no internet ([DEC-038](../DECISIONS.md#workflow-and-foundations)) |
| Inline SVG charts | Insights | Drawn in plain JavaScript from server totals, so no chart library is needed ([DEC-035](../DECISIONS.md#admin-reports-and-insights)) |
| Google Apps Script | The Google Sheet backup | Runs in the shop's own sheet; BPS posts tables to it (`pos/gsheets/backup_script.gs`) |
| pytest, ruff, GitHub Actions | Checks on every push | Same Python and the same locked packages as the shop |
| Docker, Dokploy | The online demo | The same image CI builds |

## Code layout

```text
main.py                     # The app: sign-in sessions, routers, the register when POS_ENABLED=1, /health
app/
  models/                   # Bills side: bill_records, bill_payments, biller_rules, user_accounts, ...
  controllers/
    bill_controller.py      # Bills: charges, duplicates, imports, Records, Reports, Insights
    card_reconcile_controller.py, channel_balance_controller.py, smwd_controller.py
  routes/                   # auth_routes.py (sign-in, OTP, PIN), bill_routes.py, branding_routes.py
  services/                 # OTP and customer messages (local stubs by default)
  migrations/versions/      # Alembic revisions 0001-0014
  clock.py                  # The only place the time is read (shop time)
  money.py, payouts.py      # Centavos; what left the drawer when a bill was paid out
  rights.py                 # What each encoder may do at the register
  branding.py, uppercase.py, database.py, migrate.py
  templates/, static/       # Pages, CSS, JavaScript, bundled libraries (static/vendor)
pos/                        # The shop register
  models/                   # pos_* tables: sales, wallets, End of day, stock, design jobs, drafts
  controllers/
    sale_controller.py      # The shop sale and its parts; day summaries
    bill_checkout_controller.py  # Bills paid in a sale
    eod_controller.py       # End of day and drawer handovers
    stock_controller.py, tarp_controller.py, gsheets_controller.py, sheet_refs_controller.py, ...
  fees.py                   # Load and GCash/Maya fee rules (example numbers; the shop's are in Settings)
  routes/, templates/, static/, gsheets/
scripts/                    # run_local.sh, backups, backup checks, demo data, one-off data scripts
tests/                      # pytest: each test on its own temporary database and a fixed clock
docs/                       # This case study, features, decisions, backlog, workflow, recovery runbook
```

## Run order

**Try it on made-up data (no shop data needed):**

```bash
python3.14 -m venv venv && source venv/bin/activate
pip install --require-hashes -r requirements-dev.txt
python scripts/make_demo_data.py --dir ~/bps-demo --force     # prints the demo sign-ins
PORT=8002 BPS_DATA_DIR=~/bps-demo ./scripts/run_local.sh       # http://localhost:8002
```

`make_demo_data.py` refuses to write into `~/bps-data` or the project folder.

**Develop:**

```bash
SESSION_SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))') POS_ENABLED=1 uvicorn main:app --reload --port 8001   # throwaway bills_admin.db in the project folder, and a throwaway session secret (BPS won't start without one)
```

**Check (what CI runs):**

```bash
ruff check .
python -m pytest -q                                    # about 250 tests, made-up data only
BPS_TEST_CLOCK="2026-12-31 10:00" python -m pytest -q  # the same tests on another day
scripts/smoke_test.sh                                  # starts on an empty data folder and checks it comes up
```

On Windows, `./scripts/dev.ps1 check` runs the checks.

**Every day at the shop:**

```bash
./scripts/run_local.sh lan     # back up, check the backup restores, then serve the shop network on port 8000
./scripts/run_local.sh backup  # back up and check only (after a git pull, before an update)
```

**What happens at each start:** `run_local.sh` copies the database to `backups/` (the newest 30 are kept) and checks that copy with `scripts/check_backup.py`: SQLite's integrity check, then the app started on a temporary copy, then row counts against the live database. Then the app starts. If an Alembic migration is due, the app saves another copy first and then runs it. A new database is built from the models and marked up to date.

**Online demo (Dokploy):** deploys the Docker image from the repository. The data is made up: rebuild it with `python scripts/make_demo_data.py --dir /data --force --random-pins` in the container, then restart ([recovery runbook](../recovery_runbook.md#the-online-demo-is-broken)).

## Checks on every push

CI (`.github/workflows/ci.yml`) runs on `main` and every `feature/`, `fix/` and `chore/` branch, and on pull requests:

| Job | What it proves |
|---|---|
| Locks | `requirements*.txt` match their `.in` files, and every package is installed by exact version and hash |
| Lint | `ruff check .` finds no real mistakes |
| Tests | All tests pass on a fixed day and time (Wednesday 2026-11-18 10:00) |
| Dates | The same tests on a month end, just after midnight, New Year's Eve and a leap day, on a UTC runner as the online server is |
| Smoke test | The app starts on an empty data folder at the newest migration |
| Backup | A backup of the demo database passes the same restore check the shop runs |
| Docker | The image builds and tells shop time |

Two tests guard the whole codebase. `tests/pos/test_time_zone.py` fails if any code reads the computer's clock instead of `app/clock.py`. `tests/pos/test_schema.py` builds a new database and upgrades a real old one (`tests/fixtures/schema_0001_baseline.sql`), and fails unless both match the models exactly.

## Where to start if something breaks

| Symptom | Layer | First check |
|---|---|---|
| The app won't start | Start-up / migration | The terminal running `run_local.sh`; [runbook: The app won't start](../recovery_runbook.md#the-app-wont-start) |
| Something broke after a `git pull` | Code or migration | [Runbook: An update went wrong](../recovery_runbook.md#an-update-went-wrong): go back to the last good commit; the copy saved before the migration matches that code |
| "Backup check failed" at start-up | Backup | [Runbook: Backup check failed](../recovery_runbook.md#backup-check-failed); BPS still starts |
| A few rows are wrong | Data | [Runbook: Data is wrong](../recovery_runbook.md#data-is-wrong): fix them in place (the app, or a reviewed script), never by a full restore |
| Other shop computers can't connect | Network | Started with `run_local.sh lan`? Windows set up with `scripts/windows-network-setup.ps1`, and the network marked Private? |
| End of day cash is over or short | Data entry | A bill paid out without its payment reference, a cash movement not recorded, or a late entry into a closed shift (flagged on End of day) |
| A bill stays Pending after it was paid | Data entry | Its payment reference isn't entered: Records → edit, Get Sheet References, or Get SMWD References |
| A bill is refused as a duplicate | Rules | Same account and amount already this month (Records); for part payments, use Paying now |
| A biller is refused | Settings | The biller needs an active rule; the New Biller popup adds one |
| Times or dates look 8 hours off | Clock | Something read the computer's clock; `tests/pos/test_time_zone.py` should catch it ([DEC-112](../DECISIONS.md#stock-and-costs)) |
| Google Sheet backup or Get Sheet References fails | Google Sheet | The Apps Script in the sheet is out of date: copy the script from Register Settings and deploy a new version |
| "readonly database" on the online demo | Demo | Restart the app after rebuilding the demo data |
| The shop computer is lost | Hardware | [Runbook: The shop computer is lost](../recovery_runbook.md#the-shop-computer-is-lost) |
