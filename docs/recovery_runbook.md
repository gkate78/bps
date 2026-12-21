# Recovery runbook

What to do when BPS breaks: the app won't start, an update went wrong, data is wrong or damaged, or the shop
computer is lost. Each section starts with what to do; the reasons come after.

Commands run in the WSL (Ubuntu) terminal on the shop computer, from the project folder (`cd ~/projects/bps`).
The live data is in `~/bps-data` (`BPS_DATA_DIR` if set), never in the project folder.

## First, in every case

1. **Don't make it worse.** Before changing anything, keep a copy of the database as it is now, even if it
   looks broken: `./scripts/run_local.sh backup` (or, if that fails, copy the file:
   `cp ~/bps-data/bills_admin.db ~/bps-data/broken-$(date +%Y%m%d-%H%M).db`).
2. **Keep the counter working on paper.** Write receipts and bills by hand with the time, and enter them once BPS
   is back. Customers can still pay; nothing in BPS is needed to take money.
3. **Write down what happened**, with times, in the private business records: what you saw, what you did, what
   was lost and re-entered.

## What exists to recover from

| Copy | Where | When it's made | Kept | Restorable? |
|---|---|---|---|---|
| Start-up backup | `~/bps-data/backups/bills_admin-<date>-<time>.db` | every start of `run_local.sh` | newest 30 | yes; checked on every start (BPS-320) |
| Back up now | `~/bps-data/backups/bills_admin-backup-now-<date>-<time>.db` | the header's **Back up now** button | newest 30 | yes |
| Before a migration | `~/bps-data/backups/bills_admin-before-migration-<version>-<date>-<time>.db` | before an update changes the database | all | yes, but only with the code from before that update |
| Google Sheet | the shop's Google Sheet | after End of day and with Back up now | the latest | **no**: a readable copy for re-entering by hand, not a database |

All the `.db` copies are on the **same disk** as the live database. If the shop computer's disk fails, they go with
it. See [The shop computer is lost](#the-shop-computer-is-lost).

**What a restore loses:** everything entered after the backup was made. The app runs all day, so a start-up backup
from the morning misses the whole day. Press **Back up now** after End of day, and before any update or data fix.

## Check a backup

```bash
venv/bin/python scripts/check_backup.py --db ~/bps-data/bills_admin.db                    # the newest backup
venv/bin/python scripts/check_backup.py --db ~/bps-data/bills_admin.db --backup <file>    # a chosen one
ls -lt ~/bps-data/backups | head -15                                                        # what's there, newest first
```

It copies the backup to a temporary folder, runs SQLite's integrity check, starts the app on the copy (as it
would after a restore: tables and columns a backup from before 11-29 lacks, then the migrations) and checks the
result matches today's code, then compares row counts with the live database. It never
changes the backup or the live database. It ends with **RESTORABLE** or **NOT RESTORABLE**; a **WARN** line means
the live database has fewer rows than the backup in some table (see [Data is wrong](#data-is-wrong)).

## Restore a backup

Use this for a damaged database or a lost day of work, not for a few wrong rows (see [Data is wrong](#data-is-wrong)).
Aim: back at the counter within 15 minutes.

1. **Stop BPS**: press `Ctrl+C` in the terminal running `run_local.sh`. Tell the other computers it's down.
2. **Pick the backup**: the newest one made *before* the problem, and check it:
   ```bash
   ls -lt ~/bps-data/backups | head -15
   venv/bin/python scripts/check_backup.py --db ~/bps-data/bills_admin.db --backup ~/bps-data/backups/<file>
   ```
   If it says NOT RESTORABLE, check the next older one.
3. **Set the current database aside** (never delete it: it may hold the day's work):
   ```bash
   ASIDE=~/bps-data/set-aside-$(date +%Y%m%d-%H%M) && mkdir "$ASIDE" && mv ~/bps-data/bills_admin.db* "$ASIDE"/
   ```
   `bills_admin.db*` also moves the `-journal` file SQLite may leave after a crash: it belongs to the old database
   and must not be applied to the restored one.
4. **Put the backup in place**:
   ```bash
   cp ~/bps-data/backups/<file> ~/bps-data/bills_admin.db
   ```
5. **Start BPS**: `./scripts/run_local.sh lan`. If the backup is older than the code, its migrations run first
   (backing up again). The start-up check should say RESTORABLE.
6. **Check it**: sign in; Records shows the newest bills up to the backup's time; Register → Sales shows the
   day's sales; End of day opens.
7. **Re-enter what's missing**: everything after the backup's time, from the paper receipts, the Google Sheet and
   the set-aside database (look inside a copy of it: `cp "$ASIDE"/bills_admin.db /tmp/aside.db && venv/bin/python scripts/db_view.py --db /tmp/aside.db`).

## The app won't start

Read the last lines `run_local.sh` printed.

| It says | Do |
|---|---|
| `venv not found` | Make it once: `python3.14 -m venv venv && venv/bin/pip install --require-hashes -r requirements.txt` |
| `address already in use` | BPS is already running in another terminal, or something else took port 8000. Use that one, or stop it. |
| `Can't locate revision identified by '<version>'` | The database is newer than the code: the code was rolled back past an update. Go forward again (`git switch feature/register-bills && git pull`: the branch the shop runs), or see [An update went wrong](#an-update-went-wrong). |
| a migration error (`alembic`, `sqlite3.OperationalError` during start-up) | The update's migration failed. The database was backed up just before it (`...before-migration-...`). Go back to the previous code and restore that backup (see [An update went wrong](#an-update-went-wrong)). |
| `database disk image is malformed` | The database file is damaged. [Restore a backup](#restore-a-backup). |
| `attempt to write a readonly database` (on saving) | The database file was replaced while BPS was running. Stop and start BPS. |

`curl http://127.0.0.1:8000/health` answers `{"status":"ok"}` when the app is up.

## An update went wrong

An update is a `git pull` and a restart; the restart runs any new migration, after a backup.

1. **Go back to the code that worked**:
   ```bash
   git log --oneline -10                 # find the commit before the update
   git switch --detach <commit>
   ./scripts/run_local.sh lan
   ```
2. **If the update ran a migration**, the older code can't open the newer database (`Can't locate revision`).
   Choose one:
   - **Fix forward** (best when the day has data in it): return to the newest code (`git switch feature/register-bills`),
     fix the bug, release again. Nothing entered is lost.
   - **Restore the before-migration backup** (`...before-migration-<version>-...db`) with the older code, using
     [Restore a backup](#restore-a-backup). Everything entered after the update is lost and must be re-entered.
   Alembic's downgrades aren't a safe way back on live data: some can't undo their change (0008 moves times to the
   shop's zone and can't split them again).
3. Before the next try: run the update on a copy of the live data first, as every migration so far was.

**Catch it before it happens:** update in this order, so a migration that would fail is found on a copy first:

```bash
# Ctrl+C in the terminal running BPS, then:
git pull
./scripts/run_local.sh backup    # backs up, then runs the new code's migrations on a copy of that backup
./scripts/run_local.sh lan       # only if the line above ended with RESTORABLE
```

If the check prints NOT RESTORABLE with a migration error, the live database hasn't been touched: go back to the
previous code (`git switch --detach <commit>`) and start that instead.

## Data is wrong

A few wrong rows (a wrong amount, a bill on the wrong account, a restock on the wrong material): **don't restore**.
A restore throws away the rest of the day's work. Instead:

1. Find the right values: for bills, in the audit log (Records → **Open Audit Logs**); for anything else (the
   register's own log is `pos_audit_log`), in a backup from before the mistake: copy it to `/tmp` and look with
   `venv/bin/python scripts/db_view.py --db /tmp/<copy>.db`, so the backup itself is never opened.
2. Fix them in the app where it can (edit the bill, void the sale, count the stock).
3. Where it can't: a saved data-fix script, kept privately with the business records (dry run by default, backup
   and audit row on `--apply`, DEC-110). Never type SQL into the live database.

A **WARN** from the backup check (fewer rows live than in the backup) needs a look the same day: a few deleted bills
or cleared drafts are normal; a big drop means rows went missing.

## Backup check failed

The start-up check printed NOT RESTORABLE for the copy it just made (BPS still started). A brand-new shop with no
bills or sales yet passes as an empty database; this section is for a shop with data.

1. Run it again on that file: `venv/bin/python scripts/check_backup.py --db ~/bps-data/bills_admin.db`.
2. **Integrity check failed**: the live database may be damaged too. Press **Back up now** and check that copy. If it
   fails as well, the live database is damaged: [Restore a backup](#restore-a-backup) from the newest one that passes,
   before more work goes into a damaged file. Then have the disk checked (Windows: `chkdsk` on the drive that holds WSL).
3. **Migrations or "matches the models" failed**: the code and the database disagree (often a branch switched to
   older code). Return to the newest code and start again.

## The shop computer is lost

Dead disk, theft, or a Windows reinstall that took the WSL disk with it. **Today the only copy away from the shop
computer is the Google Sheet**, which can't be restored, only re-entered from. Until an off-computer copy exists
(BPS-328), copy `~/bps-data/backups/` to a USB drive or cloud folder each week, and after any big day.

Rebuilding on another Windows computer:

1. Install WSL with Ubuntu, then `git clone https://github.com/gkate78/bps ~/projects/bps`, `cd ~/projects/bps`,
   `git switch feature/register-bills`.
2. Make the venv: `python3.14 -m venv venv && venv/bin/pip install --require-hashes -r requirements.txt`.
3. Put the newest off-computer backup in place: `mkdir -p ~/bps-data && cp <backup> ~/bps-data/bills_admin.db`,
   and check it (`venv/bin/python scripts/check_backup.py --db ~/bps-data/bills_admin.db --backup ~/bps-data/bills_admin.db`).
4. Start it: `./scripts/run_local.sh` makes a new `~/bps-data/.env` with a new session secret (everyone signs in
   again; nothing else is lost by it).
5. For the other shop computers, the one-time network setup in the README ("Using BPS from other shop
   computers"), then `./scripts/run_local.sh lan`.
6. Re-enter what's missing since the backup from the Google Sheet and the paper receipts. Set up the Google Sheet
   backup again in Settings if its link was lost.

## The online demo is broken

The online copy on Dokploy holds made-up demo data only, so it is rebuilt rather than restored:

1. In Dokploy, open the BPS application's **Terminal** (the container's, with `/app` and `/data`).
2. `cd /app && python scripts/make_demo_data.py --dir /data --force --random-pins`, and keep the PINs it prints.
3. Restart the application (**Reload**, or **Stop** then **Start**), else saving gives "readonly database".

If a deploy broke it, redeploy the previous commit in Dokploy, then rebuild the demo data as above.

## After a recovery

- Press **Back up now**, so the next restore starts from the recovered state.
- Write down in the private business records: what happened, which backup was used, what was re-entered.
- If the cause was in the code, add a test that would have caught it.
