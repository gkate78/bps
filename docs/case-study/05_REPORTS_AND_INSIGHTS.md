# 05 · Reports and insights

Every report is calculated from the records when the page opens, so all of them agree with each other and with the data. This chapter lists each one with the question it answers, how to read it, and its caveats. Pages and buttons are described in full in [FEATURES.md](../FEATURES.md).

| Page | Who | Answers |
|---|---|---|
| [End of day](#end-of-day) (`/pos/eod`) | The cashier with the drawer; owner | Is the money all here? |
| [Records](#records) (`/admin/records`) | Owner | Which bills still have to be paid to the biller? |
| [Reports](#reports) (`/pos/summary`) | Owner | What came in and went out, over any dates? |
| [Insights](#insights) (`/admin/insights`) | Owner | Is the business growing, and where does the income come from? |
| [Card balances and Card reconciliation](#card-balances-and-card-reconciliation) | Owner | What's left on each card, and does the bank agree? |
| [Stock: cost and profit](#stock-cost-and-profit) | Owner | What does each service really earn? |
| My Transactions | Each cashier | What did I enter today, and what did I collect? |

## End of day

**Question:** does the drawer, and each GCash/Maya account, hold what the day's transactions say it should?

**How it works** (`pos/controllers/eod_controller.py`):

```text
Expected cash = starting cash
              + bills paid in cash
              + shop cash (sales, down payments, job order balances)
              + cash-ins collected − cash-out payouts
              − bills paid to billers in cash that day
              − cash taken out + cash added, ± moves to and from a wallet
Each wallet   = opening balance + customers' payments into it + cash-outs received
              − cash-ins sent − loads sent − bills paid to billers from it ± moves
```

**How to read it:** over/short is counted minus expected. Each shift has its own over/short when the drawer was handed over mid-day, and the shifts add up to the day's. Bills paid to billers through Bayad, banks or cards don't touch the drawer or wallets, so they're listed for reference only.

**Caveats:**

- A bill counts as paid out on the day its payment reference was first entered. A bill paid at the biller but entered the next day moves cash between the two days' counts. A wrong day is corrected with a reason ([DEC-124](../DECISIONS.md#stock-and-costs)).
- Cash rounding is its own line, because cash is rounded once per sale ([DEC-090](../DECISIONS.md#stock-and-costs)).
- A cashier counts blind and sees only the expected wallet balances. Starting cash, opening balances and the over/short are the owner's.

## Records

**Question:** which bills still have to be paid to the biller, and by when?

**How to read it:** the Status filter shows Pending (no payment reference yet) or Processed. The due-date filters and the Sort show the urgent ones first. The totals under the table are for the filtered bills. **Payment Sheet** prints one biller's pending bills to pay in cash at the biller. **Get Sheet References** and **Get SMWD References** fill in references in bulk, with a preview. **Amounts to review** lists imported rows whose amounts don't match the rules or don't add up.

**Caveats:** a bill paid in parts stays Pending until the parts add up to the bill amount ([DEC-085](../DECISIONS.md#stock-and-costs)), and shows what's left.

## Reports

**Question:** for any dates, what did the shop take in and pay out?

**What's on it:** income (bills' service charges plus shop sales, loads and GCash/Maya fees); bills collected, by mode of payment and by biller; bills paid to billers; services; loads by network, with load income (fees, promo rounding and the wallet discount); GCash/Maya counts, amounts and fees; each wallet's balance change; each cashier's transactions and drawer change; job orders and what's still unpaid; voids. Quick ranges cover today, this week, this month, last month and this year, broken down by day, month or year.

**Caveats:**

- Income is what the shop earns, not what passes through it. Bill amounts belong to the billers, cash-ins and cash-outs are the customer's money, and double payments paid back are not income.
- Voided sales earn nothing. The owner's personal sales from shop funds earn nothing either, but their loads still lower the wallet.
- Payments to billers use the payout saved when each was paid ([DEC-092](../DECISIONS.md#stock-and-costs)), so changing a fee doesn't change past reports.

## Insights

**Question:** how is the business doing compared with before, and what drives it? (`insights_summary` in `app/controllers/bill_controller.py`; register income in `pos/controllers/insights_controller.py`)

| Section | Shows | How to read it | Caveats |
|---|---|---|---|
| KPI tiles | Transactions, bill total, service income, late charges, customers, average bill, late-payment rate | Each compared with the previous period of the same length, right before the chosen dates | A short period is noisy; compare like with like (a month with a month) |
| Trend | Transactions, bill total and service income over time | By day for ranges up to 62 days, by month for longer ones | A partly finished month looks low |
| Shop register | Income from service sales, loads and GCash/Maya fees; total income with bills' service charges; income by source and by day or month; top services; loads by network; cash-ins and cash-outs | Counted with the same rules as Reports, by reusing its totals, so the two always agree ([DEC-095](../DECISIONS.md#stock-and-costs)) | Only when the register is on, and not when one biller is picked |
| Billers, by category | Each biller's (and category's) transactions, bill total and service income | The top billers by name; the rest grouped as OTHER | A biller with no rule counts as category OTHER |
| Paid after due date | The share of bills paid after their due date, per biller | A bill is late when its transaction date is after its due date | Counts only bills that have a due date. It measures customers paying late, not the shop paying billers late |
| Busiest times | Transactions by weekday and hour, as a heatmap | Plan staffing around the dark cells | Rows imported without a time sit at midnight |
| Busiest days of the month | Average transactions on each day of the month, with its top biller | Shows bill-payment peaks around due dates | Averaged over how often each day occurs, because the 29th to 31st are rarer |
| Top customers | The customers with the most visits (then the highest bill total) | A customer is one account number | One person with several accounts counts as several customers |
| Regulars who haven't come back | Customers with 3 or more visits whose last visit was over 45 days before the end of the range | People to follow up with | Fixed thresholds; a customer who moved their bill to another account looks lapsed |

The charts keep fixed colours, whatever the shop's brand colour, so the series stay easy to tell apart ([DEC-116](../DECISIONS.md#stock-and-costs)).

## Card balances and Card reconciliation

**Card balances** (`/admin/channel-balances`) answers: what's left in each other payment channel (for example a credit card) to pay bills with? It starts from a balance as of a day, subtracts each bill paid through the channel (amount plus fee) and adds replenishments and corrections, with a running balance ([DEC-089](../DECISIONS.md#stock-and-costs)). Payments before the starting day don't count.

**Card reconciliation** (`/admin/card-reconciliation`) answers: does the bank's statement show every card payment BPS recorded, for the same amount? Each biller line on the statement is matched to a BPS payment through that card with the same account and the amount BPS says left the card. Lines without a match look for a BPS bill with that account and amount, which catches bills paid by card before the channel was recorded ([DEC-094](../DECISIONS.md#stock-and-costs)). It needs the local statement database named in `bpi_link.json`, so it works only on the shop computer.

## Stock: cost and profit

**Question:** what does each service cost in materials, and what does it earn? Sales take materials off stock by each pick list item's materials. Restocks average the cost, and rejects are reported at cost by reason ([DEC-077–078](../DECISIONS.md#stock-and-costs)). Tarpaulins printed by another shop use the printing cost per square foot set in Settings ([DEC-079](../DECISIONS.md#stock-and-costs)).

**Caveat:** profit is only as good as the pick list. A service typed with a free-text description uses no materials.
