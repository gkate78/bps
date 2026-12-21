# 00 · Project overview

## Problem and context

The shop is a small print shop (printing, photocopies, ID pictures, lamination, tarpaulins) that is also a neighbourhood payment counter. Customers come in to pay electricity, water, internet, government and credit card bills, to buy mobile load, and to cash in or cash out with GCash and Maya. All of it goes through one counter and one cash drawer, plus the shop's own GCash and Maya accounts and its cards.

Before BPS, bills were recorded in a spreadsheet and shop sales in a separate register app. Three problems kept coming back, and they set the priorities for the whole project ([WORKFLOW.md](../WORKFLOW.md#4-prioritization-rule-from-pdf)):

1. **Double entry.** Nothing stopped the same bill from being recorded, or paid to the biller, twice.
2. **Late or missed payments to billers.** The shop collects a customer's bill and pays the biller later. A bill that was collected but never paid out is a customer whose power or water gets cut.
3. **Reconciliation gaps.** At closing, the cash drawer, each e-wallet and the bills had to be added up from several places by hand. Money moves between them all day (a cash-out pays from the wallet into the drawer; a bill paid in cash leaves the drawer later), so the totals rarely agreed, and nobody could say why.

**Who it is for:**

| Person | What they need |
|---|---|
| The owner (admin) | To trust the day's numbers, see which bills are still to be paid out, know where the income comes from, and control what each cashier may do |
| Cashiers (encoders) | One fast screen for every kind of transaction, with the right charges worked out for them and a receipt at the end |
| The designer | Their own list of tarpaulin and ID picture jobs, with the customer's specs |
| Customers | Optionally, a view of their own bills (built, not yet in use) |

## Data and approach

BPS is a web app that runs on the shop computer and is opened in a browser on every computer at the counter. The flow, in one sentence:

> Staff enter each transaction once at the register, BPS saves it to the right tables with charges from the biller rules and fees from Settings, and every report (End of day, Reports, Insights, Card balances) is calculated from those same records.

The main records are:

- **Bills** (`bill_records`): each customer bill, with its charges, how the customer paid, and when and how it was paid to the biller.
- **Shop sales** (`pos_sales` and their lines and payments): services, loads and job orders.
- **GCash/Maya transactions** (`pos_wallet_txns`): cash-ins and cash-outs, with their fees.
- **End of day** (`pos_day_closes`, `pos_day_wallets`, `pos_drawer_handovers`): what was expected and what was counted.
- **Settings**: biller rules, fees, wallets, services and their pick lists, materials.

Older bills came in through CSV imports from the spreadsheet years, with every raw row kept for traceability. See [01 Data sources](01_DATA_SOURCES.md).

## What changed

- **One entry per transaction.** A customer's visit is one sale, even when it mixes a cash-in, two bills and a print job. Each part is still saved where it belongs ([DEC-052](../DECISIONS.md#shop-register-pos)), so the cashier types nothing twice.
- **Duplicates are refused, not found later.** A bill with the same account and amount as one already entered that month is refused ([DEC-053](../DECISIONS.md#bills-rules-entry-and-records)). A GCash/Maya reference number is accepted only once across every kind of transaction.
- **Every bill is tracked until it's paid out.** A bill is Pending until its payment reference is entered, then Processed ([DEC-046](../DECISIONS.md#bills-rules-entry-and-records)). Records lists pending bills by due date, and the Payment Sheet prints what to bring to the biller.
- **The day closes on one screen.** End of day works out the expected cash and the expected balance of each wallet from every transaction, and the cashier counts against it. Cashiers count blind: they don't see the expected cash.
- **The owner decides what each cashier may do** (loads, cash-ins, cash-outs, bills, End of day), and the server checks it on every save ([DEC-099](../DECISIONS.md#stock-and-costs)).
- **Data is safe by default.** Each start backs up the database and proves the backup can be restored. Schema changes are versioned migrations with a copy saved first. Every edit to a bill is in an audit log.

## Recommendations for the shop

1. **Keep a copy of the backups off the shop computer.** Today every `.db` backup is on the same disk as the live database (BPS-328 in the backlog).
2. **Press Back up now after End of day,** so a restore never loses a whole day ([recovery runbook](../recovery_runbook.md#what-exists-to-recover-from)).
3. **Enter payment references the same day a bill is paid out.** Pending counts, Card balances and End of day all depend on them.
4. **Use the Late charge field with the penalty printed on the bill** for overdue bills, so the charge matches what the biller asks.
5. **Review Amounts to review in Records** after any import. Those rows were kept as collected, not corrected.
