# 01 · Data sources

Almost all of BPS's data is typed in at the counter. A few sources feed it from outside, and a few copies go out. Each is listed here with how often it changes and who owns it.

## Sources coming in

| Source | Goes into | What it holds | When | Owner | Notes |
|---|---|---|---|---|---|
| The register (`/pos`) | `pos_sales`, `pos_sale_lines`, `pos_sale_payments`, `pos_wallet_txns`, `bill_records`, `pos_sale_bills` | Every sale: services, loads, cash-ins, cash-outs, bills, job orders and their payments | Each transaction | Cashiers | One sale can hold several kinds of item, and each is saved to its own table ([DEC-052](../DECISIONS.md#shop-register-pos)) |
| Bill entry form | `bill_records` | One bill at a time | Each bill | Cashiers | Used when the register is off, as on the online demo; with the register on, bill entry opens the register |
| Records → edit | `bill_records`, `bill_payments`, `record_audit_logs` | Payment references, channels, payments to the biller in parts, corrections | When a bill is paid to the biller | Owner | Every edit is audit-logged |
| End of day (`/pos/eod`) | `pos_day_closes`, `pos_day_wallets`, `pos_drawer_handovers`, `pos_cash_movements` | Starting cash, counts, cash taken out or added, drawer handovers | Daily, and at each handover | The cashier with the drawer; owner | Cashiers count blind |
| Settings | `biller_rules`, `payment_channels`, `pos_settings`, `pos_fee_brackets`, `pos_wallets`, `pos_services`, `pos_service_items`, `pos_materials`, `business_profiles` | Biller charges, fees, wallets, services and pick lists, materials, receipt options, the shop's look | When the owner changes them | Owner | The shop's own numbers live here, not in the code ([DEC-005](../DECISIONS.md#bills-rules-entry-and-records), [DEC-080](../DECISIONS.md#repository)) |
| Stock page | `pos_stock_moves`, `pos_materials` | Restocks, counts, rejects | When stock arrives, is counted or is wasted | Owner, cashiers (rejects) | Sales take stock off automatically |
| CSV import (Records) | `bill_record_import_raw`, `bill_records`, `customer_accounts` | Bills from the spreadsheet years | One-off, per file | Owner | Format in the [README](../../README.md#csv-import-format); every raw row kept by batch |
| Biller rules CSV | `biller_rules` | Charges per biller and channel, late charge, account format | One-off | Owner | Sample: `sample_biller_rules.csv` |
| Google Sheet, PAYMENT REFERENCES tab | `bill_records` | Payment references the owner types in the sheet, for example from home | When the owner presses **Get Sheet References** | Owner | Previewed and checked against pending bills before anything is applied ([DEC-072](../DECISIONS.md#bills-rules-entry-and-records)) |
| Santa Maria Water District's Billing Inquiry (public website) | `bill_records` | The latest payment for each pending water bill | When the owner presses **Get SMWD References** | The water district | Three lookups at a time, at most 100 bills; previewed with a match check before applying ([DEC-070](../DECISIONS.md#bills-rules-entry-and-records)) |
| The bank's card statements, through a local statement database | Nothing: read only | Card payments to billers, to match against BPS | When Card reconciliation is opened | The shop | Named in `bpi_link.json` in the data folder; nothing from the bank is copied into BPS ([DEC-094](../DECISIONS.md#stock-and-costs)) |
| The old standalone register | `pos_*` | Its sales and settings | Once, when the register moved into BPS | Owner | `scripts/import_cashreg.py`; refuses if BPS already has register sales |

## Copies going out

| Copy | Where | When | What's in it |
|---|---|---|---|
| Receipts | 58 mm thermal printer | Each sale and each bill | Bill receipts print in the number of copies set in Settings; sale receipts once |
| Database backups | `backups/` in the data folder | Every start, every **Back up now**, before each migration | The whole database, checked by restoring it ([recovery runbook](../recovery_runbook.md#what-exists-to-recover-from)) |
| Google Sheet backup | The shop's own Google Sheet | After End of day and with **Back up now** | Listed tables and columns only: no PINs, login codes or settings. A readable copy, not for restoring |

## Data quality rules

| Issue | Example | How BPS handles it |
|---|---|---|
| The same bill entered twice | A cashier rings up a bill that was paid this morning | Refused: same account and bill amount already entered that month ([DEC-053](../DECISIONS.md#bills-rules-entry-and-records)). Part payments of one statement are not duplicates |
| A reference number used twice | One GCash transfer claimed for two sales | A GCash/Maya reference is accepted once across cash-ins, cash-outs and sale payments, ignoring case and spaces; voided ones don't count |
| Phone numbers in many shapes | `9171234567`, `+639171234567`, `9,171,234,567.00`, `NA` | Normalised to 11 digits starting with 0; placeholders blanked ([DEC-037](../DECISIONS.md#imports-and-data-quality)) |
| Inconsistent text | `Meralco`, `MERALCO ` | Names, accounts, notes and references are trimmed and uppercased when saved (`app/uppercase.py`) |
| Account numbers that don't fit the biller | A letter in a numbers-only account, wrong length | Each biller rule sets the account format and length, checked in the form and by the API ([DEC-044](../DECISIONS.md#bills-rules-entry-and-records)) |
| Imported amounts that differ from the rules | An old row charged a different service charge | Kept as collected and flagged in **Records → Amounts to review**, not corrected ([DEC-036](../DECISIONS.md#imports-and-data-quality)) |
| Spreadsheet placeholders | `#N/A`, `#NAME?`, `NA` | Treated as blank; a column with no usable header is ignored and reported |
| An older file overwriting newer details | Re-importing last year's sheet | Customer details are never overwritten with blanks or with rows older than the account's latest payment |
| Rows for unknown billers | A biller with no active rule | Skipped, and the import result lists each skipped or duplicate row with its reason |
| Floating-point money | ₱0.10 + ₱0.20 ≠ ₱0.30 | Money is stored in whole centavos (`*_cents` integers), rounded half-up once on the way in ([DEC-091](../DECISIONS.md#stock-and-costs)) |
| Dates cut on the wrong day | The online server runs on UTC, eight hours behind the shop | Every time is read through `app/clock.py` and stored as shop time (Asia/Manila); a test fails if code reads the computer's clock ([DEC-112](../DECISIONS.md#stock-and-costs)) |
| Fixes to live data | A bill recorded on the wrong day | Fixed in place through the app (for example a payment correction with a reason, [DEC-124](../DECISIONS.md#stock-and-costs)) or by a reviewed script with a dry run, a backup and an audit row; never by restoring a whole database ([DEC-110](../DECISIONS.md#stock-and-costs), [DEC-117](../DECISIONS.md#stock-and-costs)) |

## Privacy

- Databases, real CSV exports and backups are never committed ([DEC-040](../DECISIONS.md#workflow-and-foundations)). Sample files and demo data use invented names and accounts. Demo customers are famous artists from history, and demo phone numbers are in a range no network gives out ([DEC-097](../DECISIONS.md#stock-and-costs)).
- PINs and login codes are stored only as salted hashes, and are never sent to the Google Sheet.
- Customer SMS is off by default (`COMMS_ENABLED=0`), so no customer data leaves the shop that way ([DEC-096](../DECISIONS.md#stock-and-costs)).
- The bank's statement data is read when the page opens and never copied into BPS, the Google Sheet or the online demo.
- The shop's own payment logos are uploaded in Settings and stored in the database, not in this public repo ([DEC-122](../DECISIONS.md#stock-and-costs)).
- Open question: which customer details (names, phone numbers) the Google Sheet backup should carry is still to be decided (BPS-294 in the backlog).
