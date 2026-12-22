# BPS

Operations-first billing and payment admin app for small businesses.

## Live App
- Production URL: [https://bps.apps.vibecamp.ph](https://bps.apps.vibecamp.ph)

## What BPS Does
BPS helps teams manage bill records end-to-end: encode customer bills, process settlement updates, track cash/online channels, and close each day with an End of day count and audit-ready history.

## Core Capabilities
- **Look**: the admin sets the shop's logo and brand colour in Settings → Business & bills → **Look** (DEC-115); the logo shows in the header and browser tab (the shop's initial until one is uploaded), and buttons, links and charts follow the colour, darkened where needed to stay readable. The default look is the Ditto Digital PrintShop red, in `app/static/css/theme.css` (DEC-107): warm white pages and one red action colour. Receipts and printouts stay black on white
- **One header on every page** (`app/templates/_app_header.html`, `app/static/css/shell.css`): the shop's logo and name from the Business Profile, one row of every page this person may open (Register and End of day, then the admin's Records, Reports, Insights, Stock, Card balances, Settings and Database; Sales, Design jobs, Rejects and Job orders are tabs inside Register, Job orders last as the least used), **Back up now** and who's signed in; on a phone it folds into one **Menu** button. On a phone the register also keeps the sale's item count, total and **Pay** at the bottom of the screen
- **Auth and roles**: phone + 4-digit PIN, OTP signup verification, PIN reset, lockout policy, auth logs, role-based routing (`admin`, `encoder`, `customer`); **Encoder access** (Settings): each encoder does shop sales, and loads, GCash/Maya cash-ins, cash-outs, bills and End of day only once the admin ticks them (End of day goes to one encoder at a time, the one with the cash drawer) (none by default; admins and the business owner can do everything; checked on every save, hidden on the register)
- **My Transactions** (button next to Save/Print/Clear on the entry form): each encoder sees the payments they entered (today by default, with a date range), their payment count and total collected, and can reprint receipts; based on `created_by_user_id`, which later admin edits don't change
- **Record operations**: create/edit/delete bill records, searchable/paginated table, due-status/date filters, duplicate prevention (`txn_date + account + biller + amount`)
- **Payment tracking**: separate `confirmation_reference` and `payment_reference`, explicit `payment_channel`, and operator tracking through `processed_by_user_id`
- **CSV import (curated + raw)**: import into `bill_records` with operational defaults and preserve immutable source rows in `bill_record_import_raw` with `import_batch_id`
- **Reports** (`/pos/summary`; with the register off, `/admin/reports`): one report for bills and shop sales over any dates, with quick ranges (today, this week, this month, last month, this year), a breakdown by day, month or year, and how many of the period's bills aren't paid to the biller yet (linking to Records). **Amounts to review** (Records): imported records whose file amounts differ from biller rules or don't add up
- **Settings**: one menu entry with two tabs, **Business & bills** (business profile, look (logo and colour), biller rules, other payment channels, encoder access) and **Register** (receipt, fees, services, wallets, tarpaulin, Google Sheet backup)
- **Back up now** (every staff member, in the header): a copy of the database in the data folder's `backups/` (the last 30 kept), then the Google Sheet backup when it's set up
- **Insights** (`/admin/insights`): KPI tiles with change vs the previous period, monthly/daily trend, biller share, late-payment rate by biller, weekday × hour busy-times heatmap, busiest days of the month, top customers, and regulars who haven't come back; with the shop register on, a **Shop register** section adds register income (service sales, load income, GCash/Maya fees, counted as in Reports), total income with the bills' service charges, income by day or month by source, top services, loads by network and GCash/Maya cash-in/cash-out
- **Admin visibility tools**: on-demand transaction audit log, read-only Database View with auto-load + row search, and KPI-focused dashboards
- **Account format per biller**: each biller rule sets the account type, *Numbers only* or *Letters and numbers* (e.g. SSS `1A000000000001`, PhilHealth `SPA0A0000000001`), plus an optional exact length (`ACCOUNT_DIGITS`, counting all characters); enforced on the entry form and by the API for new records and account/biller changes
- **New billers during entry**: entering a biller with no rule opens a **New Biller** popup (service charge, late charge, account type, optional account length) that saves the rule and continues the entry; admins and encoders can add new rules this way, existing rules are edited only in Settings, and each addition is audit-logged
- **Bills records filters**: biller, transaction date range, due status, **due date range** and **status** (Pending: not paid to the biller yet, or Processed), for the table and the KPIs; the totals of the filtered bills show under the table, and **Print** gives a landscape list of them with the totals; **Payment Sheet** (one biller) prints the sheet for paying them at the biller in cash: the bills' original amounts, cash to bring and change, blank O.R. no. and running balance (no due date)
- **SMWD references**: for STA MARIA WATER, **Get SMWD References** looks up the pending bills on Santa Maria Water District's Billing Inquiry (3 at a time, about a second per bill), previews each payment (O.R. or online reference, amount, date) with a match check, and applies the checked ones as payment references
- **Biller categories**: each biller has a category (Electricity, Water, Internet, Mobile postpaid, Government, Credit card, Toll, Other), set in Settings; Insights shows totals by category
- **Service pick lists**: Register Settings → Service items lists each service's usual items and prices; the register suggests them first when typing a description, so items are written the same way
- **Materials stock**: register → **Stock** (admins) tracks paper, photo paper and lamination film (an item can use a fraction of a sheet, e.g. several prints on one sheet): sales take stock off (by the pick list items' materials), voids put it back, restocks average the cost, counts correct it; low-stock warnings on the register; cost and profit per service
- **Design jobs**: every sale with a tarpaulin or an ID picture becomes a job for the designer set in Settings → Tarpaulin, with the customer's specs (for a tarpaulin the wording, colors and photos; for an ID picture the size, background, attire and name tag) typed at the register when one is in the sale. The designer sees their own jobs on register → **Design jobs** and moves each one through For layout → Approved by customer → Sent to print shop → Ready for pickup → Claimed (ID pictures skip Sent to print shop, as they're printed in the shop), with notes; a job with a balance can only be claimed once the balance is collected. Admins see every job and can reassign it; setting the designer also gives them the open jobs no one has yet
- **Rejects**: register → **Rejects** (cashiers too) records paper or film wasted on a misprint, a paper jam or a customer reprint (with its sale no.); it comes off the stock at once and shows at cost by reason on Stock
- **Tarpaulin**: sizes in the pick list; for tarps printed by another shop, the printing cost a sq ft and a small-tarp price and cost are set in register Settings → Tarpaulin, so Cost and profit shows the real profit
- **Sort and print**: Bills records has a **Sort** dropdown (newest, oldest, due date soonest or latest first), the same as clicking a column header; **Print** and **Payment Sheet** print in that order
- **References from home**: each Google Sheet backup lists the pending bills in a **PAYMENT REFERENCES** tab (txn date/time, account, biller, bill amount, due date, BPS reference); type the payment reference and channel beside them, and backups keep what you typed; **Get Sheet References** in Bills records previews them against the bills, puts the checked ones on bills still pending, and marks the rows DONE in the sheet. STATUS is BPS's column (grey in the sheet): a row with anything else there, such as a channel typed one column too far, is skipped, and Get Sheet References lists those rows instead of saying nothing
- **Double-payment reminder**: a bill noted "DOUBLE PAYMENT ..." in Bills records (paid to the biller twice) shows a warning in the register's bill form when the same account or CP number is entered. In the shop sale, **Add ₱… paid back to this sale** adds what's left of the earlier bill as a DOUBLE PAYMENT PAID BACK line, paid with the sale and on its receipt, counted as received but not income. A customer who pays back only a part types it in the line's amount (up to what's left); the warning stays, showing what was paid back so far and what's left, until it's all paid back (DEC-115)
- **Late charges**: each biller rule's late charge for an overdue bill is a fixed amount, a percent of the bill amount, or both. Overdue bills take the penalty printed on the bill when it's typed in, at the register (a **Late charge** field appears once the due date has passed; empty uses the rule) and on the entry form; editing a record keeps a late charge changed by hand
- **Biller rules and receipts**: popup biller-rule maintenance, per-field receipt visibility toggles, receipt footer controls, and how many copies of each bill's receipt print (1 to 3, default 2; Settings → Business & bills); 58mm thermal receipt in bold Arial (12px details, 14px business name, 16px total) with amounts flush right
- **Works offline**: jQuery, DataTables, and fonts are served from `app/static/vendor/` (see its README), so no internet connection is needed to run the app
- **Customer dashboard**: phone-scoped bill visibility with account/biller filters and automatic `customer_accounts.user_id` linking on auth success

## Shop Register (`/pos`)
The print shop's cash register runs inside BPS on the shop computer (on when `POS_ENABLED=1`, which `run_local.sh` sets; off on the online deployment). Use **Shop register →** in the top bar. The register is one screen, the shop sale: bills, cash-ins and cash-outs are its **BILL**, **CASH-IN** and **CASH-OUT** items (the separate Bills payment and GCash/Maya tabs were removed, BPS-300 and BPS-301). Encoders work it as cashiers; admins also get its Settings.
- **Register**: one button per shop service, each with an emoji under its name (guessed from the name, e.g. a printer for PRINTING, or picked in Settings → Register → Services; LOAD, CASH-IN, CASH-OUT and BILL have fixed ones, and Paid with shows one beside each choice); the admin sets whether the buttons show text, icon or both (Settings → Register), and each user can change that for themselves with **Buttons** on the register (in icon only, Paid with keeps its names); the admin can upload a logo for each Paid with choice (cash, each GCash/Maya account, BDO, BPI) in Settings → Register → **Paid with logos**, shown instead of its emoji (the official logos are the shop's own files, never part of BPS), and a picture for any service button in Settings → Register → Services, shown instead of the service's emoji; shop services with typed prices (suggestions from past sales), loading (sent from Maya by default; the network picked from the mobile no.: its last load here, else its prefix; fee added automatically; promos rounded up), each account's load discount (set in Settings) taken into its balance and the load income, paid in cash or to the shop's GCash/Maya; **job orders** with a down payment (tarpaulin, invitations, …)
- **Personal (admin only)**: the owner's own bills (no service charge and no late charge), shop sales, loads and GCash/Maya with no service charge or fees. Chosen on the shop sale for everything in it, cash-ins and cash-outs included. Choose **I pay** (money comes in as usual) or **From shop funds** (nothing is collected; a cash-out can't be from shop funds; End of day and Reports list these separately, while loads, cash-ins and bills paid to billers still lower the drawer or GCash/Maya). Receipts say PERSONAL. A personal cash-out can't be from shop funds (record cash taken out in End of day instead).
- **Sale + cash-out in one transfer**: a sale paid by GCash/Maya takes an optional **Amount sent**; anything above the amount due is a cash-out with its fee included (the load plus a ₱1,000 payout and its fee sent in one transfer → give ₱1,000). It is saved as the sale plus a linked cash-out under the same reference no., printed on one receipt, and voided with the sale. Amounts that don't fit are refused with the nearest total that works
- **Everything in one sale**: besides services and loads, the shop sale takes **CASH-IN**, **CASH-OUT** and **BILL** items, so a customer pays one total (e.g. ₱2,500 cash-in + ID picture + lamination, or a bill paid out of a ₱3,000 cash-out, the shop giving back the rest). Each is still saved in its own records (cash-ins/outs as GCash/Maya transactions, bills in the bills records with their own 2-copy receipts, printed with the sale receipt and marked PAID WITH SALE S-…), so Reports and End of day count them as before. A sale of **only bills** prints just each bill's 2-copy receipt, no sale receipt, showing the one payment: PAID VIA GCash/Maya or bank with its reference, the part paid by GCash/Maya, the cash handed over and the change, and with several bills PAID TOGETHER: n BILLS and their total (DEC-057). A sale with a cash-in or cash-out is settled in cash; otherwise it can be paid in cash, GCash/Maya, BDO or BPI. Not for job orders; cash-ins/outs not in personal sales. A sale with bills can't be voided until its bills are deleted or corrected in Bills records (DEC-055). **Part paid by GCash/Maya, the rest in cash**: a cash sale can take part of the total by GCash/Maya (whole pesos, its reference no. used once); the drawer expects only the cash part and the wallet the rest (DEC-056). The GCash / Maya and Bills payment tabs stay for now
- **Bills** (BILL in the shop sale; formerly the Bills payment tab): several bills (any billers and accounts) paid together with one cash, GCash, Maya, BDO or BPI payment. A cash payment can have **part paid by GCash/Maya, the rest in cash** (whole pesos, with its reference no.), as in the shop sale; the bills stay recorded as cash and End of day puts the part sent in that GCash/Maya account (DEC-087). Each bill is saved to the bills records like before (same charges, checks, reference and SMS) and prints its own 2-copy receipt with the one payment (cash handed over and change, or the GCash/Maya/bank reference). The checkout is saved as a sale of only bills, so it's listed in **Sales** too; Reports and End of day still count the bills from the bills records only (DEC-057). GCash/Maya bills share one reference no. that can't be used again. With the register on, the bills entry form opens the register instead (DEC-052). A bill for an account that already has a bill of the same amount this month (any biller) is refused as a duplicate (DEC-053). **Paying only part of the bill** (e.g. a credit card): the bill amount is the whole statement and **Paying now** is what goes to the biller today; charges are on what's paid now, and it can't be more than what's left. The receipt shows PART PAYMENT, the statement and what's left to pay, and the next time that account is entered the register shows the earlier part payments and what's left, with a button to pay part of it again. Part payments of one statement aren't duplicates of each other; a bill can also be **paid to the biller a part at a time**: in Bills records → edit, **Payments to the biller** lists each payment (amount, date, reference, channel) and the balance; the bill stays Pending (showing what's left) until the balance is zero, then it's Processed with the last payment's reference; End of day counts each payment on the day it was paid, and the Google Sheet backup has them (DEC-085). Editing a bill keeps the service and late charges set when it was entered (they can be typed in the edit) instead of computing them again, and **Owner's bill** in the edit removes both (DEC-084). **Bills I entered today** lists them for reprinting
- **Edit before saving**: each item in the current sale has ✎ (puts it back in its form; Update replaces it in place) and ✕ (removes it); a shop item's quantity is changed right in the sale (type it, or tap − and +)
- **Park** an unpaid sale to serve the next customer first, then **Resume** it (not counted anywhere until it's paid)
- **Unsaved work survives a brownout**: the shop sale being rung up is saved on the server a moment after each change (one copy per cashier, removed when the transaction is saved, parked or cleared) and filled back in when the register opens again, on any shop computer the cashier signs in on (DEC-059). An item still being typed in its form isn't kept. A UPS for the register PC, router and printer is still recommended
- **GCash / Maya cash-in and cash-out** (CASH-IN and CASH-OUT in the shop sale, each saved as its own transaction), with step-by-step instructions and the shop's fee rule (a fee per full block plus brackets for the remainder, and a fee for small loads, all set in Settings; `pos/fees.py` has example numbers). A cash-out fee can be deducted from the payout, included in the amount sent (the customer sends the payout plus its fee to get an exact amount), or paid in cash. Typing a mobile number used before (register or bill customers) fills in the customer name; a GCash/Maya reference no. is accepted only once across cash-ins, cash-outs and shop sales or job order payments paid by GCash/Maya (ignoring case and spaces; voided ones excluded), with a warning as soon as it is typed.
- **Job orders**: balances collected later, in parts if needed; **Sales** list (encoders see only their own transactions) with reprint (not for voided transactions: the button is greyed out and the receipt refused), and void (admins only, confirmed with their own PIN); **Reports** of shop income and bills
- **End of day** (`/pos/eod`): one count for the whole counter. Expected cash = starting cash + bills paid in cash + shop cash + GCash/Maya cash-in − cash-out payouts − bills paid to billers in cash − cash taken out (± moves to/from GCash/Maya). Each GCash/Maya account gets an expected balance too. Bills count as paid to the biller when their payment reference is first entered (`settled_at`), for the bill amount plus the biller rule's system charge for the channel (for Bayad: the bill amount plus the rule's **Bayad fee**, less the **Bayad rebate** that comes back to the shop); the service and late charges stay in the drawer or wallet (DEC-086); **Other payment channels** (Settings, e.g. a credit card) are settlement channels with a fixed fee per payment, whatever the biller: a ₱1,000 bill through one with a ₱10 fee takes ₱1,010 from those funds (DEC-088). A biller rule can set its own fee for any of these channels, used for that biller instead of the channel's (e.g. ₱10 for a water bill through a credit line: a ₱300 bill takes ₱310; DEC-107). **Card balances** (`/admin/channel-balances`) shows what's left in each: a starting balance as of a day, less each bill paid through it (amount + fee), plus replenishments and corrections, with a running balance (DEC-089). **Card reconciliation** (`/admin/card-reconciliation`) checks those payments against the bank's card statements, read from a local BPI analytics database named in `bpi_link.json` in the data folder (DEC-094); Bayad/bank settlements are listed for reference. Encoders do a blind closing count for today: they enter the cash counted and each app balance and see the expected GCash/Maya balances, but not the expected cash or over/short; starting cash and opening balances stay admin-only, as does **Reports**. **Hand over drawer**: when the drawer is turned over mid-day, the outgoing cashier encodes every transaction of the shift (no parked ones left), counts the drawer and each app balance, and the reliever starts from that count; the admin sees each shift's expected, counted and over/short (adding up to the day's), and late entries into a closed shift are flagged.
- **Admin → Database** also shows the register's tables. **Backup to Google Sheets** (Settings → Register): paste the given Apps Script into your own Google Sheet, deploy it as a web app, and save its link; BPS then copies bills and shop records there with **Back up now** and after each End of day. It's a copy for viewing; restore from the `.db` backups.
- 58mm receipts, 1 copy, with the BPS business details and the footer "THIS IS NOT AN OFFICIAL RECEIPT" (the BIR invoice booklet is still used). Money is stored as integer centavos.
- Code in `pos/` (tables `pos_*` in the same database); design notes in DEC-045/DEC-046 and the register's plan (`cashreg/docs/PLAN.md`).

## Payment Method and Channel Rules
- Customer payment mode options: `CASH`, `GCASH`, `MAYA`, `BDO`, `BPI`
- Admin settlement channel options: `CASH`, `GCASH`, `MAYA`, `BAYAD`, `BPICC`, `BPI`
- `payment_method` and `payment_channel` are intentionally independent fields for operational auditability
- Cash is collected to the whole peso: under 50 centavos rounds down, 50 and up rounds up (₱1,025.45 → ₱1,025, so ₱1,100 gets ₱75 change; ₱1,025.50 → ₱1,026, ₱74 change). Bills paid in cash, shop sales and job order payments; End of day expects the rounded amounts. GCash/Maya/bank are not rounded, and totals stay exact (DEC-051). A sale or bills checkout with several items is rounded once on its whole total, not item by item (₱1,938.46 + ₱843.16 = ₱2,781.62 → ₱2,782, so ₱3,000 gets ₱218 change); End of day shows that rounding as its own line (DEC-090).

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
POS_ENABLED=1 uvicorn main:app --reload --port 8001
```

Open locally: `http://localhost:8001/auth/signin`. `POS_ENABLED=1` turns on the shop register (`/pos`); leave it out to test the bills-only version that runs online. This uses the throwaway `bills_admin.db` in the project folder (test data only, never your real data). Port 8000 is left for everyday use (`run_local.sh`, below), so both can run at once. Use `localhost` for testing and `127.0.0.1` for everyday use: the browser keeps their sign-ins apart (on the same host, signing in on one port signs you out of the other).

### Everyday local use (Linux/WSL)
Keep real data separate from development so code changes and test imports never touch it:

```bash
./scripts/run_local.sh          # start on http://127.0.0.1:8000, backing up first and checking the backup restores
./scripts/run_local.sh backup   # back up and check the backup restores, without starting (use it after a git pull)
```

- Data lives in `~/bps-data/` (override with `BPS_DATA_DIR`): `bills_admin.db`, `.env` (generated with a random `SESSION_SECRET`), and `backups/` (last 30 kept, set `BPS_BACKUP_KEEP` to change).
- For development, run `POS_ENABLED=1 uvicorn main:app --reload --port 8001` and open `http://localhost:8001`; it uses the throwaway `bills_admin.db` in the project folder.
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

## Project Docs
The public docs keep general information only; the detailed business records (prices, fees, costs and fixes to live data) are kept in a private repo.

- `docs/WORKFLOW.md` - development loop and definition of done
- `docs/BACKLOG.md` - current priority queue (`NOW/NEXT/LATER/DONE`)
- `docs/DECISIONS.md` - architecture and product tradeoff history
- `docs/recovery_runbook.md` - what to do when BPS breaks: restore a backup, roll back an update, fix wrong data, rebuild a lost shop computer
