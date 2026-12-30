# 03 · Data model

BPS keeps everything in one SQLite file, `bills_admin.db`, in the data folder (`~/bps-data` on the shop computer). It has 37 tables. Those without a prefix are the bills side (`app/models/`), and the `pos_*` tables are the register (`pos/models/`). The models are the source of truth. `tests/pos/test_schema.py` fails if a new or an upgraded database differs from them in any way.

Conventions that hold in every table:

- **Money** is whole centavos in INTEGER columns ending in `_cents` (`app/money.py`). ₱1,025.50 is `102550`.
- **Times** are the shop's local time (Asia/Manila), stored without a zone, read through `app/clock.py`.
- **Text** that is kept in uppercase (names, accounts, notes, references) is uppercased and trimmed when saved.
- **Register transactions are voided, not deleted.** Sales, cash-ins, cash-outs, cash movements and handovers keep who voided them, when and why. A bill can be deleted (with its links to sales, [DEC-062](../DECISIONS.md#bills-rules-entry-and-records)), and the deletion is audit-logged.
- **Names are copied, not only linked.** A sale line keeps `service_name`, `wallet_name` and `network_name` beside their ids, so a receipt or report still reads correctly after something is renamed or removed.

## Bills

```mermaid
erDiagram
    BILLER_RULES ||--o{ BILL_RECORDS : "charges for (by biller name)"
    BILL_RECORDS ||--o{ BILL_PAYMENTS : "paid to the biller in"
    BILL_RECORDS ||--o{ RECORD_AUDIT_LOGS : "changes logged in"
    CUSTOMER_ACCOUNTS ||--o{ BILL_RECORDS : "account (by account no.)"
    USER_ACCOUNTS ||--o| CUSTOMER_ACCOUNTS : "linked by phone"
    USER_ACCOUNTS ||--o{ BILL_RECORDS : "created / processed"
    PAYMENT_CHANNELS ||--o{ PAYMENT_CHANNEL_ENTRIES : "replenished / adjusted"
    PAYMENT_CHANNELS ||--o{ BILL_RECORDS : "paid out through (by code)"
    BILL_RECORD_IMPORT_RAW }o--o| BILL_RECORDS : "raw row of"

    BILL_RECORDS {
        int id PK
        datetime txn_datetime
        text account
        text biller
        int bill_amt_cents
        int charge_cents
        int late_charge_cents
        int total_cents
        text payment_method "how the customer paid"
        text payment_channel "how the shop paid the biller"
        text payment_reference "set = Processed"
        datetime settled_at
        int biller_payout_cents "fixed when paid out"
    }
    BILL_PAYMENTS {
        int id PK
        int record_id FK
        date paid_on
        int amount_cents
        int payout_cents
        text reference
        text channel
    }
    BILLER_RULES {
        int id PK
        text biller UK
        int service_charge_cents
        int late_charge_cents
        float late_charge_rate
        text channel_fees_json
        text account_format
        text category
    }
    PAYMENT_CHANNELS {
        int id PK
        text code UK
        int fee_cents
        int starting_balance_cents
    }
    USER_ACCOUNTS {
        int id PK
        text phone UK
        text role "admin | encoder | customer"
        text register_rights
    }
```

## Register

```mermaid
erDiagram
    POS_SALES ||--o{ POS_SALE_LINES : "lines"
    POS_SALES ||--o{ POS_SALE_PAYMENTS : "job order payments"
    POS_SALES ||--o{ POS_SALE_BILLS : "bills paid in the sale"
    POS_SALE_BILLS }o--|| BILL_RECORDS : "bill"
    POS_SALES ||--o{ POS_WALLET_TXNS : "cash-ins / cash-outs in the sale"
    POS_SALES ||--o| POS_TARP_JOBS : "design job"
    POS_WALLETS ||--o{ POS_WALLET_TXNS : "account used"
    POS_WALLETS ||--o{ POS_DAY_WALLETS : "daily balance"
    POS_SERVICES ||--o{ POS_SERVICE_ITEMS : "pick list"
    POS_SERVICE_ITEMS ||--o{ POS_ITEM_MATERIALS : "uses"
    POS_MATERIALS ||--o{ POS_ITEM_MATERIALS : "used by"
    POS_MATERIALS ||--o{ POS_STOCK_MOVES : "moves"
    POS_SALES ||--o{ POS_STOCK_MOVES : "takes stock"

    POS_SALES {
        int id PK
        text sale_no UK
        int cashier_user_id
        int total_cents
        text payment_method "cash | wallet | shop"
        int split_cents "part paid by GCash/Maya"
        int rounding_cents
        bool is_job_order
        text status "completed | voided"
    }
    POS_SALE_LINES {
        int id PK
        int sale_id FK
        text kind "service | load | payback"
        int line_total_cents
        int load_cents
        int wallet_cost_cents
    }
    POS_WALLET_TXNS {
        int id PK
        text txn_no UK
        text kind "cash_in | cash_out"
        int wallet_id
        int amount_cents
        int fee_cents
        text fee_mode
        text reference
        text status
    }
    POS_DAY_CLOSES {
        int id PK
        date day UK
        int opening_cash_cents
        int expected_cash_cents
        int counted_cash_cents
    }
```

End of day's tables (`pos_day_closes`, `pos_day_wallets`, `pos_drawer_handovers`, `pos_cash_movements`) join to the rest by day and time, not by key: a day's expected cash is worked out from every record dated that day.

## Keys the database enforces, and keys it doesn't

The database enforces these: primary keys; unique `biller_rules.biller`, `user_accounts.phone`, `customer_accounts.account`, `payment_channels.code`, `pos_sales.sale_no`, `pos_wallet_txns.txn_no`, `pos_sale_payments.payment_no`, `pos_day_closes.day`, `pos_tarp_jobs.sale_id`, `(day, wallet_id)` in `pos_day_wallets` and `(form, period)` in `pos_tax_filings`; and foreign keys from `bill_payments`, `payment_channel_entries`, `pos_sale_lines`, `pos_sale_payments`, `pos_sale_bills.sale_id`, `pos_tarp_jobs`, `pos_tax_files`, `pos_item_materials`, `pos_stock_moves`, `customer_accounts.user_id`, `auth_event_logs` and `record_audit_logs`.

The code enforces the rest. A bill finds its biller rule by name and its channel by code. Most `*_user_id` and `wallet_id` columns are plain integers. The duplicate-bill and reference-used-once rules are checked by the server before saving. Moving these into the database is BPS-293 in the backlog ([06](06_LIMITATIONS_AND_NEXT_STEPS.md)).

## Table dictionary

### Bills side

| Table | One row is | Key columns and rules |
|---|---|---|
| `bill_records` | A customer's bill | `bill_amt_cents` is what goes to the biller; `charge_cents` (service charge) and `late_charge_cents` stay with the shop; `total_cents` is what the customer paid. `payment_method` (how the customer paid) and `payment_channel` (how the shop paid the biller) are separate on purpose ([DEC-020–023](../DECISIONS.md#bills-rules-entry-and-records)). Pending until `payment_reference` is set; `settled_at` is when it was first entered ([DEC-046](../DECISIONS.md#bills-rules-entry-and-records)), and `biller_payout_cents` is what left the drawer, wallet or card then ([DEC-092](../DECISIONS.md#stock-and-costs)). `statement_amt_cents` is set on part payments ([DEC-083](../DECISIONS.md#stock-and-costs)). `personal` marks the owner's own bills. `created_by_user_id` never changes ([DEC-041](../DECISIONS.md#bills-rules-entry-and-records)). `amount_review` holds why an imported row was flagged |
| `bill_payments` | One payment of a bill to the biller, when it's paid in parts | `amount_cents` and `payout_cents` for that payment; the bill stays Pending until they add up to the bill amount ([DEC-085](../DECISIONS.md#stock-and-costs)) |
| `bill_record_import_raw` | One row of an imported CSV, exactly as it was | `import_batch_id`, `row_number`, `raw_row_json`; `ingest_status` and `ingest_note` say whether it was imported, skipped or a duplicate, and why. Never edited ([DEC-029–030](../DECISIONS.md#imports-and-data-quality)) |
| `biller_rules` | A biller and its charges | Unique `biller`; `service_charge_cents`; the shop's cost per channel (`system_charge_*_cents`, `bayad_fee_cents`); `channel_fees_json` overrides an other channel's fee for this biller ([DEC-107](../DECISIONS.md#stock-and-costs)); late charge as a fixed amount, a rate, or both ([DEC-061](../DECISIONS.md#bills-rules-entry-and-records)); `account_format` and `account_digits`; `category` for reports; `is_active` |
| `payment_channels` | An "other" channel the shop pays billers through, such as a credit card | Unique `code`; `fee_cents` per payment ([DEC-088](../DECISIONS.md#stock-and-costs)); `starting_balance_cents` as of `balance_since` for Card balances ([DEC-089](../DECISIONS.md#stock-and-costs)) |
| `payment_channel_entries` | A replenishment or correction of a channel's balance | `kind` is `replenish` or `adjust` |
| `customer_accounts` | A customer's account with a biller | Unique `account`; latest name and phone, never overwritten by blanks or older rows; `user_id` set when a customer with that phone signs in ([DEC-031](../DECISIONS.md#admin-reports-and-insights)) |
| `user_accounts` | A person who signs in | Unique 11-digit `phone`; `pin_hash` + `pin_salt`; `role` (`admin`, `encoder`, `customer`); failed attempts and `locked_until` for the lockout; `register_rights` (load, cash_in, cash_out, bills, eod) for encoders ([DEC-099](../DECISIONS.md#stock-and-costs)); `button_labels` |
| `business_profiles` | The shop's profile | Name, address, receipt options, `receipt_copies` (1–3), `brand_color`, `logo_data`; `admin_user_id` is the owner; `tax_page` and `tax_tracking_from` for the owner's Taxes page ([DEC-127](../DECISIONS.md#stock-and-costs)); `bill_charge_extra_cents` and `bill_charge_extra_from`, an extra charge on every bill from a date ([DEC-128](../DECISIONS.md#stock-and-costs)) |
| `record_audit_logs` | One change to a bill | Who (`user_id`, `actor_name`, `actor_role`), `action`, `channel`, `status`, `detail` |
| `auth_event_logs` | One sign-in event | Sign-ins, failures, lockouts, OTP and PIN resets |

### Register side

| Table | One row is | Key columns and rules |
|---|---|---|
| `pos_sales` | A shop sale or job order | Unique `sale_no`; `payment_method` `cash`, `wallet` or `shop` (the owner's personal sale from shop funds); `split_*` for the part paid by GCash/Maya ([DEC-056](../DECISIONS.md#shop-register-pos)); `rounding_cents` from rounding the whole total to the peso ([DEC-090](../DECISIONS.md#stock-and-costs)); job orders have `is_job_order`, `job_status`, `promised_date`, `amount_paid_cents`; voided with reason and who |
| `pos_sale_lines` | One line of a sale | `kind` `service`, `load` or `payback` (a double payment paid back, [DEC-108](../DECISIONS.md#stock-and-costs)); loads keep `load_cents`, `wallet_cost_cents` (what left the wallet after its discount) and `fee_cents` |
| `pos_sale_payments` | A payment toward a job order | Unique `payment_no`; `balance_after_cents` |
| `pos_sale_bills` | A bill paid within a sale | `sale_id` → `pos_sales`; `bill_record_id` → `bill_records`; deleted with the bill ([DEC-062](../DECISIONS.md#bills-rules-entry-and-records)) |
| `pos_wallet_txns` | A GCash/Maya cash-in or cash-out | Unique `txn_no`; `kind`; `fee_mode` (`added`, `deducted`, `paid_in_cash`, `included`, or `none` for personal); `collect_cents` and `give_cents` are what changed hands; `reference` accepted once; `sale_id` when it was part of a sale |
| `pos_wallets` | One of the shop's GCash/Maya accounts | `provider` `GCASH` or `MAYA`; `load_discount_bp` (basis points) ([DEC-049](../DECISIONS.md#shop-register-pos)) |
| `pos_day_closes` | A day's End of day | Unique `day`; opening, expected and counted cash; who closed it and when |
| `pos_day_wallets` | A wallet's balance for a day | Unique `(day, wallet_id)`; opening, expected and counted |
| `pos_drawer_handovers` | The drawer handed to the next cashier mid-day | Counted and expected cash, `wallet_counts`; the reliever starts from this count |
| `pos_cash_movements` | Cash taken out of or added to the drawer, or moved to or from a wallet | `kind` `take_out`, `add`, `to_wallet`, `from_wallet`; a `reason` is required |
| `pos_services`, `pos_service_items` | A service button and its pick list of usual items and prices | `icon` from a fixed emoji set ([DEC-120](../DECISIONS.md#stock-and-costs)) |
| `pos_materials`, `pos_item_materials` | A material (paper, film) and how much of it each pick list item uses | `qty_per_unit` can be a fraction; `avg_cost` is a moving average; `low_stock_at` |
| `pos_stock_moves` | One change to a material's stock | `kind` `sale`, `void`, `restock`, `count`, `adjust` or `reject`; `stock_after`; rejects have a `reason` ([DEC-077–078](../DECISIONS.md#stock-and-costs)) |
| `pos_tarp_jobs` | A design job (tarpaulin or ID picture) | One per sale; `status` steps from `layout` to `claimed`; `specs`; `designer_user_id` ([DEC-081–082](../DECISIONS.md#stock-and-costs)) |
| `pos_networks` | A mobile network for loads | Picked from the mobile number ([DEC-060](../DECISIONS.md#shop-register-pos)) |
| `pos_fee_brackets` | A bracket of the GCash/Maya fee rule | `min_cents`, `max_cents`, `fee_cents` |
| `pos_settings` | The register's settings (one row) | Fee block, small-load fee, promo rounding, default starting cash, Google Sheet link, tarpaulin costs, designer |
| `pos_parked_txns` | A sale put on hold | `data_json` holds the screen; counted nowhere until paid ([DEC-047](../DECISIONS.md#shop-register-pos)) |
| `pos_drafts` | Unsaved register work | One per cashier, saved as it's typed and removed when the sale is saved ([DEC-058–059](../DECISIONS.md#shop-register-pos)) |
| `pos_button_images` | An uploaded picture for a button | Payment logos and service pictures, checked by their first bytes ([DEC-122](../DECISIONS.md#stock-and-costs)) |
| `pos_tax_years` | The owner's choices for one tax year | `year`; `income_option` `graduated` or `8pct`; `employees`, `expanded` (which withholding forms apply) |
| `pos_tax_filings` | One BIR return or payment as filed | Unique `(form, period)`, as `pos/taxes.py` names them; `due_date`, `filed_on`, `amount_cents`, channel and reference. Owner only: not in Admin → Database or the sheet backup ([DEC-127](../DECISIONS.md#stock-and-costs)) |
| `pos_tax_files` | A file kept with a filing | `filing_id` → `pos_tax_filings`; a PDF or picture under 5 MB, checked by its first bytes |
| `pos_audit_log` | One register action | `entity`, `entity_id`, `action`, `detail_json`, `user_id` |

## How money moves

Each kind of transaction moves money between the customer, the drawer, the shop's wallets and cards, and the billers. End of day adds these up ([05](05_REPORTS_AND_INSIGHTS.md#end-of-day)):

| Transaction | Drawer | Shop's GCash/Maya | Biller | Shop's income |
|---|---|---|---|---|
| Service sale, paid in cash | + total | | | + total |
| Load, paid in cash | + price | − load after discount | | + price − wallet cost |
| Cash-in (customer gives cash, gets e-money) | + amount + fee | − amount | | + fee |
| Cash-out (customer sends e-money, gets cash) | − payout | + amount sent | | + fee |
| Bill, paid in cash | + total | | | + service and late charges |
| Bill paid to the biller in cash | − payout | | + bill amount | (the channel's charge is a cost) |
| Bill paid to the biller from a wallet or card | | − payout (or the card's balance) | + bill amount | (the channel's charge is a cost) |

Example with made-up numbers: a customer pays a ₱1,000 bill with a ₱15 service charge in cash, so the drawer gains ₱1,015 and the bill is Pending. The next day the owner pays it at the biller in cash. The drawer loses ₱1,000 plus that channel's charge, and the bill is Processed with that amount saved as its payout. If fees change later, past days don't change.

## Migrations

| Revision | What it did |
|---|---|
| 0001 | Baseline: the schema as it was when Alembic was adopted ([DEC-093](../DECISIONS.md#stock-and-costs)) |
| 0002 | Money from floating-point pesos to integer centavos, and the payout to the biller fixed when paid ([DEC-091](../DECISIONS.md#stock-and-costs), [DEC-092](../DECISIONS.md#stock-and-costs)) |
| 0003 | Encoders' register rights |
| 0004 | Dropped the old `amt2` copy of the late charge ([DEC-104](../DECISIONS.md#stock-and-costs)) |
| 0005 | A biller's own fee for an other channel |
| 0006 | Ran once what start-up used to do to the data (one customer account per account number, uppercase text), so start-up changes no data ([DEC-110](../DECISIONS.md#stock-and-costs)) |
| 0007 | Brought every old database in line with the models |
| 0008 | The bills side's UTC timestamps moved to shop time ([DEC-112](../DECISIONS.md#stock-and-costs)) |
| 0009 | Receipt copies |
| 0010 | The shop's logo and colour |
| 0011 | Service icons and what the register's buttons show |
| 0012 | Payment logos and service pictures in one table |
| 0013 | The owner's Taxes page: its switch on the business profile and three tables ([DEC-127](../DECISIONS.md#stock-and-costs)) |
| 0014 | An extra service charge on every bill from a set date, on the business profile ([DEC-128](../DECISIONS.md#stock-and-costs)) |

To add one, see the README's [Database changes](../../README.md#database-changes-alembic).
