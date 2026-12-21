# 04 · Design decisions: why X and not Y

[DECISIONS.md](../DECISIONS.md) records over 120 decisions, one line each. This chapter picks the ones that shaped the whole app and explains what they were chosen over. The DEC numbers link back to the log.

## Summary

| Area | Chosen | Over | Main reason |
|---|---|---|---|
| Where it runs | The shop computer, served over the shop network | A cloud app | Works through internet outages; the data stays in the shop |
| Database | One SQLite file | Postgres or a hosted database | Nothing to run or look after; a backup is a file copy |
| Front end | Server-rendered pages, plain JavaScript, bundled libraries | A JavaScript framework, CDNs | No build step; works with no internet |
| Register | Inside BPS | A separate register app | One sign-in, one database, one End of day |
| Entry | One shop sale for everything | A tab per kind of transaction | The customer pays once; the cashier types once |
| Money | Integer centavos | Floating-point pesos | Totals add up exactly |
| Cash | Rounded to the peso once, on the whole total | Exact centavos, or rounding each item | The drawer has no centavo coins; one rounding per sale |
| Payouts | Saved when a bill is paid out | Worked out again from today's rules | Past days don't change when fees do |
| Time | Shop time, read in one place | The computer's clock | The online server runs on UTC |
| Imports | Keep what was collected and flag differences | Correct to the rules | The file is the record of what really happened |
| Duplicates | Refused at entry | Found later in a report | A duplicate paid out is money gone |
| Rights | Checked by the server on every save | Hidden buttons | A hidden button doesn't stop a request |
| Data changes | Alembic revisions and reviewed scripts | Fixes at start-up or by hand | Every change is reviewable and repeatable |
| Backups | Proved by restoring | Assumed to work | A backup that doesn't restore is no backup |
| Business numbers | In Settings and a private repo | In the code and public docs | The repo and demo are public |

## Architecture and stack

### On the shop computer, not in the cloud

- **Options:** a hosted web app; a desktop app; a web app on the shop computer.
- **Why:** the counter has to keep working when the internet drops, and customers' bills and phone numbers should stay in the shop. A web app on one computer, opened in a browser on the others, needs no install on each computer ([DEC-034](../DECISIONS.md#workflow-and-foundations), [DEC-042](../DECISIONS.md#workflow-and-foundations)).
- **Trade-off:** the shop computer must stay on, and its disk holds every copy of the data until off-site backups exist (BPS-328). Remote access is not set up yet (BPS-226).

### One SQLite file on the shop computer, not a hosted database

- **Why:** one shop and a few cashiers make a light load. SQLite needs no server, survives power cuts with its journal, and a backup is one file that can be checked by opening it.
- **Trade-off:** one writer at a time and one machine. It would need Postgres before several shops shared one BPS.

### Server-rendered pages with bundled libraries, not a front-end framework

- **Why:** Jinja templates and plain JavaScript need no build step, so a change is a file edit. jQuery, DataTables and fonts are served from `app/static/vendor/`, so nothing loads from the internet ([DEC-038](../DECISIONS.md#workflow-and-foundations)). Insights charts are inline SVG drawn from server totals ([DEC-035](../DECISIONS.md#admin-reports-and-insights)).
- **Trade-off:** the register's JavaScript is large and has no unit tests of its own. The server checks everything, so mistakes there are caught when saving, not lost.

### The register inside BPS, not beside it

- **Before:** a separate register app with its own database and sign-in.
- **Why:** End of day needs bills and shop sales together, since both put cash in the same drawer. Merging meant one sign-in, one database and one count ([DEC-045](../DECISIONS.md#shop-register-pos)). `POS_ENABLED` keeps a bills-only version for the online demo.

## Money

### One shop sale for everything, not a tab per kind of transaction

- **Before:** separate tabs for bills, GCash/Maya and shop sales.
- **Why:** customers often do several things at once (a cash-out that pays a bill, plus prints). One sale takes one payment, and BPS saves each part to its own table, so reports still see bills as bills ([DEC-052, 054–057](../DECISIONS.md#shop-register-pos)). The separate tabs were removed once the sale did everything they did ([DEC-100](../DECISIONS.md#stock-and-costs), [DEC-101](../DECISIONS.md#stock-and-costs)).

### Integer centavos, not floating-point pesos

- **Why:** floating-point money drifts (0.1 + 0.2 ≠ 0.3), and End of day compares totals to the centavo. Every amount is stored as whole centavos, rounded half-up once on the way in ([DEC-091](../DECISIONS.md#stock-and-costs)).
- **How:** migration 0002 converted every bills-side money column.

### Cash rounded once on the whole total

- **Why:** the drawer has no centavo coins, but billers must receive exact amounts. Cash is collected to the whole peso ([DEC-051](../DECISIONS.md#shop-register-pos)), once per sale, not item by item. Each sale keeps its rounding, and End of day adds it to the drawer ([DEC-090](../DECISIONS.md#stock-and-costs)).

### Payouts fixed when paid, not worked out again

- **Why:** what a bill took from the drawer, wallet or card depends on the channel's charge on the day it was paid. Recomputing it from today's rules would quietly rewrite past End of days. So it's saved once, when the bill is paid out ([DEC-092](../DECISIONS.md#stock-and-costs)), and a wrong one is corrected with a reason ([DEC-124](../DECISIONS.md#stock-and-costs)).

### How the customer paid and how the shop paid out are separate fields

- **Why:** a customer can pay in cash while the shop pays the biller by card, days later. Merging the two would lose half of the story ([DEC-020–023](../DECISIONS.md#bills-rules-entry-and-records)).

## Data quality and integrity

### Refuse duplicates at entry, not report them later

- **Why:** a duplicate bill that gets paid out twice is money the shop has to chase. The server refuses a bill with the same account and amount as one already entered that month ([DEC-053](../DECISIONS.md#bills-rules-entry-and-records)), and a reference number used before ([shop register controls](../DECISIONS.md#shop-register-pos)).
- **Trade-off:** a real second bill of the same amount needs the part-payment flow or an owner's edit.

### Keep imported amounts, flag the differences

- **Why:** an old spreadsheet row records what was actually collected, even if it doesn't match today's rules. Correcting it would invent history. Rows are kept as they were and listed in Amounts to review ([DEC-036](../DECISIONS.md#imports-and-data-quality)), and every raw row is kept by batch ([DEC-029–030](../DECISIONS.md#imports-and-data-quality)).

### Shop time, read in one place

- **Why:** the online server runs on UTC, eight hours behind the shop, so its date changes at 8 a.m. shop time and a sale at 7 a.m. would land on yesterday. Every time is read through `app/clock.py` and stored as shop time. A test fails if any code reads the computer's clock, and CI runs every test on month ends, just after midnight and a leap day ([DEC-111](../DECISIONS.md#stock-and-costs), [DEC-112](../DECISIONS.md#stock-and-costs)).

### Data changes only through reviewed, repeatable steps

- **Why:** live money data must never change in ways nobody can review. Schema and bulk data changes are Alembic revisions that save a copy first. One-off fixes are saved scripts with a dry run, a backup and an audit row. The app changes no data when it starts ([DEC-093](../DECISIONS.md#stock-and-costs), [DEC-110](../DECISIONS.md#stock-and-costs)).

## Security and control

### Server-checked rights, not hidden buttons

- **Why:** the owner decides what each cashier may do (loads, cash-ins, cash-outs, bills, End of day). The register hides what isn't allowed, but the server checks the right on every save, whichever screen the request came from ([DEC-099](../DECISIONS.md#stock-and-costs)).

### Blind counts and admin-only voids

- **Why:** a cashier who sees the expected cash can make the count match it. Cashiers count without seeing the expected cash or the over/short, and voids need a signed-in admin with their own PIN ([shop register controls](../DECISIONS.md#shop-register-pos)).

### Phone and PIN, not email and password

- **Why:** everyone at the counter has a phone number, and a 4-digit PIN is quick between customers. Weak PINs are refused, failed attempts lock the account for a while, and every sign-in is logged ([DEC-003](../DECISIONS.md#workflow-and-foundations), [auth test matrix](../AUTH_TEST_MATRIX.md)).
- **Trade-off:** a PIN is weak on its own, so the app is only reachable on the shop network (plain HTTP there; HTTPS on the online demo).

### Business numbers in Settings and a private repo

- **Why:** the repository and the online demo are public. The shop's prices, fees and costs are set in Settings and documented privately. The code and tests use example numbers ([DEC-080](../DECISIONS.md#repository)), and the shop's payment logos are uploaded, not bundled ([DEC-122](../DECISIONS.md#stock-and-costs)).

## Reliability

### A backup counts only once it restores

- **Why:** copies that were never tested are a guess. Every backup made at start-up is opened, upgraded and counted on a temporary copy, and CI does the same for the demo data. A few wrong rows are fixed in place, never by restoring the whole database, which would lose the rest of the day ([DEC-117](../DECISIONS.md#stock-and-costs), [recovery runbook](../recovery_runbook.md)).

### Unsaved work is saved as it's typed

- **Why:** brownouts happen. The sale being rung up is saved on the server a moment after each change and comes back when the register opens again, on any shop computer ([DEC-058–059](../DECISIONS.md#shop-register-pos)).

### Reproducible builds

- **Why:** what passes CI must be what runs at the shop. One Python version everywhere, every package locked by version and hash, and CI on every push with made-up data only ([DEC-109](../DECISIONS.md#stock-and-costs)). Security updates are taken when GitHub reports them, in their own pull request ([DEC-118](../DECISIONS.md#stock-and-costs)).
