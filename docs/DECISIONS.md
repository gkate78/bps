# Decisions Log

The technical and product decisions behind BPS, in short. This public log keeps the general idea of each
decision; the detailed records (the shop's own prices, fees, costs, owner choices and fixes to live data) are
kept privately.

When adding a decision, use the template, and keep shop-specific numbers out of this file: write "the shop's
fee" or "a set price", not the amount.

## Template
- Date: YYYY-MM-DD
- ID: DEC-###
- Related task: BPS-###
- Decision: <what was decided, in general terms>
- Why: <reason and tradeoff>

## Workflow and foundations
- **DEC-001**: Docs-based workflow: backlog, decision log and a helper script.
- **DEC-002**: The product roadmap is mapped into a prioritized backlog.
- **DEC-003**: Phone numbers have strict length rules, checked in the browser and on the server.
- **DEC-004**: Text fields are saved in uppercase; existing rows are normalized at start-up.
- **DEC-033**: SQLAlchemy and SQLModel are pinned to versions that work on Python 3.14.
- **DEC-034**: Live data lives in a folder outside the project, backed up on every start; the project database is for development only.
- **DEC-038**: Front-end libraries and fonts are served locally, so the app works with no internet.
- **DEC-040**: Databases, real CSV exports and backups are never committed (removed from history once).
- **DEC-042**: One shop computer serves the app to the others over the shop network (WSL mirrored networking, firewall limited to private networks).

## Bills: rules, entry and records
- **DEC-005**: Biller charges come from a `biller_rules` table edited in Admin Settings, not from code.
- **DEC-006**: A bill needs an active rule for its biller, and the account length the rule sets.
- **DEC-007**: An "urgent" view lists bills that are overdue or due within a few days.
- **DEC-008**: The receipt reference (generated) and the payment reference (typed by staff) are separate fields.
- **DEC-010**: Customer lookup by biller and account, with a fast direct lookup.
- **DEC-011–013**: Payment-channel routing was tried and then simplified to an urgency-first suggestion.
- **DEC-014**: Customer confirmations go through a provider-agnostic messaging service (local stub by default).
- **DEC-017**: Customers see only the bills for their own phone number.
- **DEC-020–023**: Payment method (how the customer paid) and payment channel (how the shop paid the biller) are separate, explicit fields; the operator who processed a bill is recorded.
- **DEC-025**: Duplicate checks compare the bill amount, not the computed total.
- **DEC-027**: `late_charge` is the canonical name; the old `amt2` column is kept for compatibility.
- **DEC-041**: Each record keeps who entered it (`created_by_user_id`), unchanged by later edits.
- **DEC-043**: Staff can add a rule for a new biller from the entry form; editing existing rules stays in Admin Settings.
- **DEC-044**: Biller rules set the account format: numbers only, or letters and numbers.
- **DEC-046**: A bill counts as paid to the biller (`settled_at`) when its payment reference is first entered.
- **DEC-053**: A bill with the same account and amount as one already entered that month is refused as a duplicate.
- **DEC-061**: A late charge can be a fixed amount, a percent of the bill, or both; the penalty printed on the bill can be typed in.
- **DEC-062**: Deleting a bill also deletes its links to register sales (SQLite reuses ids).
- **DEC-063**: Older bills saved before whole-peso cash can still be processed at their exact total.
- **DEC-064–065**: A bill noted as paid to the biller twice warns the cashier when that account comes up again, and the amount can be paid back in a sale (received, not income).
- **DEC-067–069, 073**: Bills records filters (due date, status), totals, sort, and printable lists, including a payment sheet for paying one biller in cash.
- **DEC-070**: Pending bills for one water district are matched against its public billing inquiry to fill in payment references.
- **DEC-071**: A bulk "mark as cash and download" action was removed in favour of the payment sheet and reference lookups.
- **DEC-072**: The Google Sheet backup has a payment-references tab that staff can fill in from home; BPS reads it back and marks the rows done.
- **DEC-074**: Billers have a category (electricity, water, internet, …) for reports.

## Imports and data quality
- **DEC-029–030**: CSV imports set processing defaults and keep every raw row, by batch, for traceability.
- **DEC-036**: Imports keep the amounts actually collected and flag rows that don't match the rules for review, instead of correcting them.
- **DEC-037**: Phone numbers are normalized (dropped leading zeros, `+63`, number-formatted cells).
- **DEC-076**: Data clean-ups are made after a backup, with the owner's approval, and every change is audit-logged; the customer list takes a corrected phone number from an older bill.

## Admin, reports and insights
- **DEC-009**: The registered business owner gets admin access.
- **DEC-015–016, 024, 032**: Reconciliation with optional cash count, per-user totals, and daily/monthly/yearly reports.
- **DEC-018–019, 026, 028**: Admin screens favour KPIs, load heavy tables on demand, and auto-refresh on filter changes.
- **DEC-031**: Customer accounts link to a user automatically by phone on sign-in.
- **DEC-035**: Insights are aggregated on the server and drawn as inline SVG charts in plain JavaScript.
- **DEC-039**: 58 mm receipt layout (font sizes, values only, amounts flush right).

## Shop register (`/pos`)
- **DEC-045**: The standalone shop register was merged into BPS as the `pos/` package, sharing sign-in, database and end of day.
- **DEC-047**: An unpaid sale can be parked to serve the next customer and resumed later.
- **DEC-048**: The register's tables show in Admin → Database; records can be backed up to a Google Sheet.
- **DEC-049**: Each GCash/Maya account can have a load discount (set in Settings), used in its balance and load income.
- **DEC-050**: Admins can mark their own transactions as personal (no fees; paid by them or from shop funds), shown separately.
- **DEC-051**: Cash is collected to the whole peso; the biller still receives the exact amount.
- **DEC-052, 054–057**: One sale can hold services, loads, cash-ins, cash-outs and bills, paid with one payment (cash, e-wallet, bank, or split), while each part is still saved in its own records with the right receipts.
- **DEC-058–059**: Unsaved register work is saved on the server as it's typed, so a brownout or closed browser loses nothing.
- **DEC-060**: The Load form picks the network from the mobile number.
- **DEC-066**: The Load form starts on a default sending account.
- Fees for loads and GCash/Maya are set in Settings as a fee per full block plus brackets for the remainder; a cash-out can have its fee deducted, paid in cash, or included in the amount sent (the one payout whose amount plus fee equals what was sent is found by binary search). The numbers in `pos/fees.py` are examples.
- Cashier controls: blind closing counts, voids only by a signed-in admin with their own PIN, a GCash/Maya reference accepted once across all transaction types, and drawer handovers split by time.

## Stock and costs
- **DEC-075**: Each service has a pick list of usual items and prices; the register suggests them first.
- **DEC-077**: Materials stock: pick list items use materials per unit (fractions allowed); sales take stock off, voids put it back, restocks average the cost, counts correct it; low-stock warnings; cost and profit per service.
- **DEC-078**: Rejects (misprints, paper jams, customer reprints with their sale) are recorded by cashiers, taken off stock at once and reported at cost by reason.
- **DEC-102**: Every page uses one shared header (shop name, Register / Bills sections, the section's pages, who's signed in), folding into one Menu button below 900 px; links show by role and rights, and the current page is found from the address. Page buttons that only repeated the menu were removed. The shop's name comes from the Business Profile.
- **DEC-103**: The Bills Reconciliation page was removed. Its cash-on-hand check compared the count with the day's bills only, which no longer fits now that the register takes all the money; End of day checks the drawer and wallets against everything. Pending and processed bills are listed in Records (Status filter and Pending count), across days. Old links to the page open Records.
- **DEC-104**: Bills keep the late charge in one column, `late_charge`. The old `amt2` copy was dropped by an Alembic revision that first copies any value found only there. CSV imports still accept an AMT2 heading as the late charge.
- **DEC-106**: Sales, Job orders, Design jobs and Rejects are tabs inside Register, not menu entries, to keep the menu short. End of day stays in the menu because only the cash drawer encoder and admins open it.
- **DEC-105**: The header lists every page a person may open in one row (no sections); Settings keeps its two pages as tabs of one menu entry; the register's Summary is Reports for everything (the bills-only Reports page stays only for installs without the register); Amounts to review lives in Records, where the bills are corrected. Every staff member has **Back up now**: a database copy on the computer, then the Google Sheet backup.
- **DEC-101**: The register is one screen, the shop sale. The admin's personal cash-ins and cash-outs moved to the shop sale's Personal choice (no fee; a cash-in from shop funds collects nothing; a cash-out can't be from shop funds), then the GCash/Maya tab went. Its and the Bills payment tab's page code are gone; the server's save endpoints for them stay for tests and the demo data.
- **DEC-100**: Bills are rung up only through BILL in the shop sale; the Bills payment tab is gone because the shop sale already did everything it did (several bills, every payment method, split, part payments, personal bills) and was used about 8 times as often. The GCash/Maya tab stays until the admin's personal cash-ins and cash-outs work in the shop sale.
- **DEC-099**: Encoders get loads, cash-ins, cash-outs, bills and End of day only when the admin turns each on for them (none by default, so a new encoder does shop sales only); admins and the business owner always have all four. Every save checks the right on the server, whichever screen it came from; the register only hides what's not allowed. End of day goes to one encoder at a time (the cash drawer's): giving it to one takes it from the others.
- **DEC-098**: Code no screen uses is removed rather than kept switched off: the payment-channel suggestion (DEC-011–013) went once nothing called it. The old bill entry form stays for when the register is off; with the register on, encoders and every link go to the register's Bills tab. Customer sign-up and the Customer dashboard stay although no customer uses them yet.
- **DEC-097**: Demo data must look made up at a glance: customers are famous artists from history (only ones who have died) and phone numbers are 0900 000 XXXX, a range no network gives out. Demo staff accounts stay DEMO OWNER, ANA DEMO and BEN DEMO.
- **DEC-096**: Customer SMS confirmations are off by default (`COMMS_ENABLED`): there's no real SMS provider yet, so the only effect was an audit log row per new bill. While off, nothing is sent or logged; the message code stays for BPS-209.
- **DEC-095**: Insights count register sales with the register Summary's rules (Summary's own totals are reused, so the two always agree): service sales + load income (charged less what GCash/Maya deducted) + GCash/Maya fees; voided sales and the admin's own sales from shop funds earn nothing; paybacks aren't income. Sales and transactions are dated by when they were entered. Picking one biller hides the register part.
- **DEC-094**: Card payments are reconciled against the bank's statements by reading a local BPI analytics database when the page is opened, not by importing it: nothing from the bank goes into BPS, the Google Sheet or the online demo. Cards are linked to channels in a file in the data folder, not in the code; one card can be listed with more than one channel (e.g. paid directly or through an app that adds a fee), and its payments through each are checked together. A line matches on the biller account number and the amount BPS took off the card (bill + fee, as saved at payment time).
- **DEC-093**: Schema changes are versioned Alembic revisions, run by the app at startup; a copy of the database is saved first. A new database is made from the models and marked up to date; one made before Alembic gets the old startup steps (now frozen) and is marked as the baseline.
- **DEC-092**: What a payment to the biller took from the drawer, wallet or card is saved when it's paid (bill amount + that channel's charge as it was then). Reports read the saved amount, so later fee or rule changes don't change past days.
- **DEC-091**: Money is stored in whole centavos everywhere (INTEGER columns named `_cents`), rounded half-up once on the way in; floating-point pesos are no longer stored.
- **DEC-090**: Cash for a sale or bills checkout is rounded to the peso once, on the whole total, instead of each part (the sale's services and loads, each bill) on its own. Each sale keeps the difference, which End of day and Summary add to the drawer (bills are still counted one by one).
- **DEC-089**: Each other payment channel can have a starting balance as of a day; Card balances lists what was paid through it since (bills by settled_at, payments in parts by paid_at, each with the fee), replenishments and corrections, and what's left. Earlier payments don't count once a starting balance is set.
- **DEC-130**: Owner-only pages that aren't for a demo are switched on per server by their own setting (`TAXES_PAGE=1` for Taxes), not only by the register being on, so a deployment shows them only when told to; the shop computer's `run_local.sh` sets it.
- **DEC-129**: Settings stays two pages (`/admin/settings` for business and bills, `/pos/settings` for the register) behind one shared side menu, rather than one merged page: each keeps its own route, forms and redirects, and the menu links across them, so nothing saved moves. One section shows at a time by the address's `#section` or the one last used; with no script, all of them show. Stock and Insights use the same menu (`_side_nav.html`), chosen for the pages with many parts; Reports and End of day stay one page, since they're read or worked through top to bottom.
- **DEC-128**: A shop-wide change to the bill service charge is a Settings value with a start date (`business_profiles.bill_charge_extra` from `bill_charge_extra_from`), added on top of every biller's charge rather than by editing each biller rule, since the minimum and the bigger-bill steps don't come from the rules. The bill's own date decides, so a rise can be set ahead of time and saved bills never change.
- **DEC-127**: The owner's Taxes page is in BPS's code but off by default and visible only to the business owner (`business_profiles.admin_user_id`); anyone else gets Not found. Deadlines come from general BIR rules in `pos/taxes.py`, worked out per year, never typed in; what was filed and its files are kept in the database only (not in Admin → Database or the sheet backup). Quarter figures use the same income as Reports and are a guide, not the return: on graduated rates the tax depends on expenses BPS doesn't keep.
- **DEC-126**: A load's "Deducted by the app" amount may be above the load, up to the load plus 10%, because some promos make the wallet app deduct more than the load sent; the limit still catches a mistyped amount.
- **DEC-125**: BPS refuses to start without its own session secret (`SESSION_SECRET`, not empty and not the old built-in value), instead of falling back to a key written in the code: that key is public in the repo, so a session cookie signed with it could make anyone an admin. `scripts/run_local.sh` creates one in the data folder's `.env`; the tests, the backup check's start-up and `dev.ps1 run` use one of their own, since they never serve a real sign-in.
- **DEC-124**: A processed bill recorded with the wrong day, channel or amount is corrected in place by an admin with a reason (`POST /api/records/{id}/payment-correction`), not by clearing and re-entering its reference: that stamps the time of the edit and works the payout out again from the biller rule, while what really left can include a late charge or reconnection fee. The stored payout is kept when set on purpose; the audit log keeps the old values (BPS-335).
- **DEC-123**: Saving a bill as already paid to the biller is a deliberate step on the register (a tick box, then the reference), the bill's summary says it will be marked processed, and the server refuses a payment reference that reads as an amount on the same sale and asks to confirm one of 5 characters or fewer. The box stays, because some bills (e.g. a card payment) really are paid on the spot. Refusing every number-only reference was not chosen: some billers' references are digits only (BPS-334).
- **DEC-122**: Real GCash, Maya and bank logos are uploaded by the shop in Settings, not bundled: they're those companies' trademarks and artwork, and the repo and online demo are public, so BPS ships only the emoji and each shop puts in the official files for its own counter. Uploads reuse the shop logo's checks (PNG, JPEG or WebP under 1 MB by magic bytes, no SVG) and live in the database (`pos_pay_logos`) so backups carry them. Loading the logos from the companies' sites was not chosen: the register must work offline (BPS-333).
- **DEC-121**: What the register's buttons show (text, icon or both) is a shop setting the admin sets, which each user may change for themselves (`user_accounts.button_labels`, empty = the shop's), so the counter looks the same by default and a cashier who reads icons faster can have them. Icon only never hides Paid with's names: banks share an icon and so do accounts of the same wallet, and picking the wrong one moves money to the wrong place. Hidden names stay for screen readers and as the hover title (BPS-332).
- **DEC-120**: The register's buttons show colour emoji under their labels, picked per service from a fixed set in `pos/icons.py` (stored in `pos_services.icon`, validated against the set) and guessed from the name while empty, so a new service gets one with no setup. Emoji rather than a bundled icon set because the owner chose them and they need no files; only Unicode 11 or older so Windows 10 has them all, with the colour emoji fonts named first. Uploaded pictures per service were not chosen (more work for each new service) (BPS-331).
- **DEC-119**: The Google Sheet script also returns the rows it skipped because STATUS holds something BPS didn't write there (not DONE, ALREADY IN BPS or NOT PENDING IN BPS), and Get Sheet References lists them with what to do instead of saying there's nothing new; backups grey the STATUS column and note on its header that the channel goes in CHANNEL. BPS doesn't guess: a channel found in STATUS isn't used automatically, since STATUS is how BPS knows a row is done. An older script sends no skipped rows and simply gives no warning (BPS-330).
- **DEC-118**: Security updates are taken when GitHub reports them, even when they mean a big framework step (FastAPI 0.111 → 0.168, Starlette 0.37 → 1.x): the online demo is public and the shop network isn't a guarantee. They go in their own PR, separate from feature work, so a problem at the counter afterwards points at one change. Every pin stays exact and hashed (DEC-109); `pip-audit -r requirements.txt` and `-r requirements-dev.txt` must find nothing before the PR. Templates are called the current way, request first, everywhere.
- **DEC-117**: A backup counts only once it has been shown to restore: every backup made at start-up is checked on a copy (integrity, today's migrations, row counts), and recovery follows `docs/recovery_runbook.md`. A few wrong rows are fixed in place (the app or a saved data-fix script), never by restoring the whole database, which would lose the rest of the day; a restore always sets the current database aside first. Rolling back an update means the previous code plus its before-migration backup, or fixing forward, not Alembic downgrades, since some migrations can't be undone. The backups still share the shop computer's disk; an off-computer copy is BPS-328.
- **DEC-116**: The register's LOAD, CASH-IN, CASH-OUT and BILL buttons follow the shop's colour (its tint instead of a second colour). The Insights charts keep their own colours: blue bars, purple, blue, orange and teal for the income sources, and the busy-times heatmap's blue ramp (as before the theme). They tell values apart better than shades of one colour and stay the same whatever colour the shop sets. Meaning colours stay their own: green for done, amber for warnings, red for errors.
- **DEC-115**: The admin sets the shop's look in Settings → Business & bills → Look: a logo (PNG, JPEG or WebP under 1 MB, checked by its first bytes; SVG refused because it can carry scripts) and a brand colour. Both are kept in `business_profiles`, so the `.db` backups carry the logo. Everything else is worked out from the one colour (app/branding.py): buttons and links darken it until it's 4.5:1 with white, tints and the heatmap follow its hue, so any colour picked stays readable. With no logo, the header and browser tab show the shop's initial on its colour; with no colour, theme.css's defaults apply (DEC-114).
- **DEC-114**: The app's look comes from the Ditto Digital PrintShop logo (red #f03612, yellow #ffed00, white, black), set once in `app/static/css/theme.css` for every page. The interface stays neutral (warm white and grey) with one action colour, a darker red (#c62d0d), because the logo red is too light for text on white (4.0:1); the logo red is kept for shapes (the strip on the header, the initial mark). Danger buttons are outlined in a deeper crimson so they never look like a red Save button. Printouts (receipts, payment sheets) stay black on white. The register's money buttons follow it too since DEC-116; the Insights charts, heatmap included, keep their own colours.
- **DEC-113**: How many copies of each bill's receipt print is the shop's choice, kept with the receipt settings in the business profile (1 to 3, default 2), and every bill receipt, on its own or with a sale, follows it.
- **DEC-112**: One time rule: every timestamp is stored as the shop's local time without a zone, the zone is set in one place (`app/clock.py`, Asia/Manila unless `BPS_TIMEZONE` says otherwise) and never taken from the computer, and every date or time is read through it, in the app, the pages (`shop_time.js`) and the tests.
- **DEC-111**: Tests run on a fixed clock and the schema is checked against the models: every database, new or upgraded, must match them exactly (a test, and migrations for any slip); the app reads the time for model defaults from one place (`app/clock.py`).
- **DEC-110**: Data changes only in reviewable, repeatable ways: schema and bulk data changes are Alembic revisions (backup first); text kept in uppercase is fixed when saved; one-off fixes to the live data are saved scripts with checks, a dry run, a backup and an audit row. The app changes no data at startup.
- **DEC-109**: Builds are reproducible: one Python version (3.14, the shop's) for the venv, Docker and CI; all packages locked with hashes from `.in` files with uv; CI on every push (lock check, ruff, tests, smoke test on an empty database, Docker build) using made-up data only. Lint starts with the rules that find mistakes; style rules come later.
- **DEC-108**: A double payment paid back can come in parts: each DOUBLE PAYMENT PAID BACK line holds the amount paid that day, up to what's left of the bill; the reminder stays until the parts add up to the bill amount. Same bill twice in one sale is refused.
- **DEC-107**: A biller rule can set its own fee for any Other payment channel; it replaces that channel's fee for that biller only (an empty box keeps the channel's fee). The fee is part of the payout fixed when the bill is paid to the biller.
- **DEC-088**: Channels to pay billers through can be added in Admin Settings (code, name, fee per payment, active), e.g. a credit card. They're offered wherever a settlement channel is chosen; each payment through one costs the amount plus its fee, for every biller. Their codes and fees live in the database, not the code.
- **DEC-087**: The Bills payment tab takes part of a cash payment by GCash/Maya, the rest in cash, the same way as the shop sale (same checks; the bills stay cash, the part sent is on the bills' sale).
- **DEC-086**: What leaves the drawer or wallet when a bill is paid to the biller is the bill amount plus the biller rule's system charge for the channel used (for Bayad, each biller rule has a Bayad fee added to the bill and a Bayad rebate that comes back to the shop: amount + fee − rebate; the charges report counts the rebate as the shop's and the fee as a cost). The service and late charges stay with the shop. Applies to End of day and Summary, for whole bills and each payment in parts.
- **DEC-085**: A bill can be paid to the biller in parts: each payment is kept with the bill and lowers its balance (the bill amount; the service and late charges aren't paid to the biller); the bill stays Pending until the balance is zero, then it's Processed with the last payment's reference; End of day counts each payment on its own day.
- **DEC-084**: The owner's own bills have no service charge and no late charge. Editing a bill keeps the charges set at entry (or typed in the edit) instead of computing them again from the biller rules; the edit can mark a bill as the owner's.
- **DEC-083**: Part payments: a bill can be paid a part at a time. Each part is its own bill (paid to the biller separately, charges on that part) that keeps the whole statement amount; payments with the same biller, account and statement add up, and a part can't be more than what's left.
- **DEC-082**: ID pictures are design jobs too: each sale with an ID picture goes to the same designer's list (renamed Design jobs) with the customer's specs; it skips the sent-to-print-shop step.
- **DEC-081**: Tarpaulin jobs: each sale with a tarpaulin goes to the designer set in Settings with the customer's specs typed at the register, who sees only their own jobs and marks the steps (layout, customer approval, sent to print shop, ready, claimed); claimed needs the balance paid; admins see all and reassign; setting the designer gives them the open unassigned jobs.
- **DEC-079**: Tarpaulins printed by another shop: the printing cost a sq ft and small-tarp price and cost are set in Settings; the cost is tracked as a never-counted material so profit shows correctly.

## Repository
- **DEC-080**: Business details (prices, fees, costs, discounts, live-data fixes) are kept in a private repo; the public docs are general, and the code and tests use example numbers, with the shop's own set in Settings.
