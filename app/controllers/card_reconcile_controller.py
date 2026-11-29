"""
Checks the shop's card payments in BPS against the bank's card statements, read from a local BPI analytics database
(the separate statement reader, which turns the bank's PDF statements into SQLite).

Set up with a file in the data folder, bpi_link.json:
    {"bpi_db": "<path to bpi.db>", "cards": {"<customer number, or its last digits>": "<channel code>" or ["<code>", ...]}}
A card used through more than one channel (e.g. paid directly, or through an app that adds a fee) lists each; the first
names the card on the page.
The bank's data is only read when the page is opened; nothing from it is copied into BPS or the Google Sheet.

Each biller line on a statement (one that shows the biller's account number) is matched to a BPS payment through
that card with the same account and the amount BPS says left the card (bill + fee). Lines that don't match look for
a BPS bill with that account and amount, which covers bills paid by card before the channel was recorded.
"""
import json
import os
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app import database as app_database
from app.controllers.bill_controller import list_payment_channels
from app.money import to_cents
from app.models import BillPayment, BillRecord

LINK_FILE = "bpi_link.json"
PAID_EARLY_DAYS = 1  # the card's date may be a day before BPS's (paid near midnight, or entered late)
PAID_LATE_DAYS = 3  # ... or a few days after
BILL_LOOKBACK_DAYS = 45  # a bill found in BPS may have been taken this long before the card paid it

ACCOUNT_NO = re.compile(r"(\d{7,})")
PROBLEMS = ("fee differs", "amount differs", "no bill")


def link_path() -> str:
    return os.path.join(app_database.DATABASE_DIR, LINK_FILE)


def load_link(path: Optional[str] = None) -> Optional[dict]:
    """The link settings, or None when there is no file (e.g. on the online demo)."""
    path = path or link_path()
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    return {
        "bpi_db": os.path.expanduser(str(raw.get("bpi_db") or "")),
        "cards": {str(k).strip(): [str(c).strip().upper() for c in (v if isinstance(v, list) else [v]) if str(c).strip()]
                  for k, v in (raw.get("cards") or {}).items() if str(k).strip()},
    }


def _digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


def same_account(card_no: str, bps_no: str) -> bool:
    """The bank may add a leading zero or show more digits; compare the last digits both have (at least 7)."""
    a, b = _digits(card_no), _digits(bps_no)
    if len(a) < 7 or len(b) < 7:
        return False
    n = min(len(a), len(b), 10)
    return a[-n:] == b[-n:]


def _key(account: str) -> str:
    d = _digits(account)
    return d[-7:] if len(d) >= 7 else ""


def channel_for(customer_no: str, cards: dict) -> Optional[str]:
    """The card's main channel code (the first listed for that customer number)."""
    for suffix, codes in cards.items():
        if codes and str(customer_no or "").endswith(suffix):
            return codes[0]
    return None


# ---------- The bank's side ----------
@dataclass
class CardLine:
    txn_date: date
    description: str
    account: str  # the biller account number shown on the line
    cents: int  # what the card was charged (positive)
    status: str = ""
    match: Optional[dict] = None
    note: str = ""


@dataclass
class Statement:
    channel: str  # the card's main channel code
    customer_no: str
    period_start: Optional[date]  # the day after the previous statement (None for the first one)
    period_end: date
    closing_cents: Optional[int]
    checks: list = field(default_factory=list)
    lines: list = field(default_factory=list)  # biller lines (CardLine)
    other_count: int = 0  # purchases, payments to the card, fees and charges
    other_cents: int = 0  # signed: charges negative, payments to the card positive
    missing: list = field(default_factory=list)  # BPS payments in the period that aren't on the statement

    @property
    def checks_ok(self) -> bool:
        return all(str(c).startswith("ok") for c in self.checks)

    def count(self, status: str) -> int:
        return sum(1 for line in self.lines if line.status == status)

    def total(self, status: Optional[str] = None) -> int:
        return sum(line.cents for line in self.lines if status is None or line.status == status)

    @property
    def needs_a_look(self) -> int:
        """Lines BPS can't account for, plus BPS payments missing from the statement. Bills found in BPS without
        the card recorded don't count: before the channel was recorded, that was every bill paid by card."""
        return sum(1 for line in self.lines if line.status in PROBLEMS) + len(self.missing)


def read_statements(bpi_db: str, cards: dict) -> list[Statement]:
    """The linked cards' statements, oldest first, with their biller lines."""
    if not bpi_db or not os.path.exists(bpi_db):
        raise FileNotFoundError(bpi_db or "bpi_db is not set")
    con = sqlite3.connect(f"file:{bpi_db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        statements: list[Statement] = []
        last_end: dict[str, date] = {}
        rows = con.execute(
            "SELECT id, account_id, period_end, closing_balance, checks FROM statements "
            "WHERE account_type = 'card' ORDER BY account_id, period_end"
        ).fetchall()
        for row in rows:
            code = channel_for(row["account_id"], cards)
            if not code or not row["period_end"]:
                continue
            end = date.fromisoformat(row["period_end"][:10])
            before = last_end.get(row["account_id"])
            last_end[row["account_id"]] = end
            try:
                checks = json.loads(row["checks"] or "[]")
            except ValueError:
                checks = [str(row["checks"])]
            st = Statement(
                channel=code, customer_no=str(row["account_id"]),
                period_start=before + timedelta(days=1) if before else None, period_end=end,
                closing_cents=None if row["closing_balance"] is None else to_cents(row["closing_balance"]),
                checks=checks if isinstance(checks, list) else [str(checks)],
            )
            for t in con.execute(
                "SELECT txn_date, description, amount, kind FROM transactions WHERE statement_id = ? ORDER BY txn_date, id",
                (row["id"],),
            ):
                found = ACCOUNT_NO.search(t["description"] or "")
                if t["kind"] == "spend" and found and (t["amount"] or 0) < 0:
                    st.lines.append(CardLine(
                        txn_date=date.fromisoformat(t["txn_date"][:10]), description=" ".join((t["description"] or "").split()),
                        account=found.group(1), cents=-to_cents(t["amount"]),
                    ))
                else:
                    st.other_count += 1
                    st.other_cents += to_cents(t["amount"] or 0)
            statements.append(st)
        statements.sort(key=lambda s: (s.channel, s.period_end))
        return statements
    finally:
        con.close()


# ---------- BPS's side ----------
async def card_payments(db: AsyncSession, codes: set[str]) -> list[dict]:
    """Every payment to a biller through these channels: whole bills and parts, with what left the card."""
    fees = {c.code: to_cents(c.fee or 0) for c in await list_payment_channels(db, active_only=False)}
    in_parts = set((await db.execute(select(BillPayment.record_id).distinct())).scalars().all())
    out: list[dict] = []
    bills = (await db.execute(
        select(BillRecord).where(BillRecord.payment_channel.in_(codes), BillRecord.settled_at.is_not(None))
    )).scalars().all()
    for b in bills:
        if b.id in in_parts:
            continue
        amount = to_cents(b.bill_amt)
        out.append({"channel": b.payment_channel, "on": b.settled_at.date(), "account": b.account or "", "biller": b.biller,
                    "record_id": b.id, "reference": b.reference or "", "payment_reference": b.payment_reference or "",
                    "amount_cents": amount, "paid_cents": to_cents(b.biller_payout) if b.biller_payout is not None
                    else amount + fees.get(b.payment_channel, 0), "part": False})
    parts = (await db.execute(
        select(BillPayment, BillRecord).join(BillRecord, BillRecord.id == BillPayment.record_id)
        .where(BillPayment.channel.in_(codes))
    )).all()
    for p, b in parts:
        amount = to_cents(p.amount)
        out.append({"channel": p.channel, "on": p.paid_on or p.paid_at.date(),
                    "account": b.account or "", "biller": b.biller, "record_id": b.id, "reference": b.reference or "",
                    "payment_reference": p.reference or "", "amount_cents": amount,
                    "paid_cents": to_cents(p.payout) if p.payout is not None else amount + fees.get(p.channel, 0), "part": True})
    out.sort(key=lambda p: (p["on"], p["record_id"]))
    return out


async def all_bills(db: AsyncSession) -> list[dict]:
    rows = (await db.execute(
        select(BillRecord.id, BillRecord.account, BillRecord.biller, BillRecord.bill_amt, BillRecord.txn_date,
               BillRecord.reference, BillRecord.payment_channel)
    )).all()
    out = []
    for r in rows:
        try:
            on = date.fromisoformat(str(r.txn_date)[:10])
        except ValueError:
            continue
        out.append({"record_id": r.id, "account": r.account or "", "biller": r.biller, "amount_cents": to_cents(r.bill_amt),
                    "on": on, "reference": r.reference or "", "channel": r.payment_channel or ""})
    return out


# ---------- Matching ----------
def reconcile(statements: list[Statement], payments: list[dict], bills: list[dict], fees: dict[str, set]) -> dict:
    """Fills each statement's line statuses and missing payments. Returns BPS payments not on any statement yet.
    Each payment carries "card" (the main code of the card it went through); fees = card → its channels' fees."""
    pay_by_key: dict[tuple, list[dict]] = defaultdict(list)
    for p in payments:
        pay_by_key[(p.get("card", p["channel"]), _key(p["account"]))].append(p)
    bill_by_key: dict[str, list[dict]] = defaultdict(list)
    for b in bills:
        bill_by_key[_key(b["account"])].append(b)
    used_payments: set[int] = set()
    used_bills: set[int] = set()

    for st in statements:
        card_fees = fees.get(st.channel) or {0}
        for line in st.lines:
            key = _key(line.account)
            window = [p for p in pay_by_key.get((st.channel, key), []) if id(p) not in used_payments
                      and same_account(line.account, p["account"])
                      and -PAID_EARLY_DAYS <= (line.txn_date - p["on"]).days <= PAID_LATE_DAYS]
            exact = next((p for p in window if p["paid_cents"] == line.cents), None)
            if exact:
                used_payments.add(id(exact))
                used_bills.add(exact["record_id"])
                line.status, line.match = "matched", exact
                continue
            near = next((p for p in window if any(p["amount_cents"] + f == line.cents for f in card_fees | {0})), None)
            if near:
                used_payments.add(id(near))
                used_bills.add(near["record_id"])
                line.status, line.match = "fee differs", near
                line.note = f"BPS expected {near['paid_cents'] / 100:,.2f}"
                continue
            candidates = [b for b in bill_by_key.get(key, []) if same_account(line.account, b["account"])]
            recent = [b for b in candidates if b["record_id"] not in used_bills
                      and -PAID_EARLY_DAYS <= (line.txn_date - b["on"]).days <= BILL_LOOKBACK_DAYS]
            bill = next((b for b in sorted(recent, key=lambda b: abs((line.txn_date - b["on"]).days))
                         if any(b["amount_cents"] + f == line.cents for f in card_fees | {0})), None)
            if bill:
                used_bills.add(bill["record_id"])
                line.status, line.match = "bill not marked", bill
                line.note = "Bill found in BPS, but not recorded as paid with this card" + (
                    f" (recorded with {bill['channel']})" if bill["channel"] else "")
                continue
            if candidates:
                closest = min(candidates, key=lambda b: (abs(b["amount_cents"] - line.cents), abs((line.txn_date - b["on"]).days)))
                line.status, line.match = "amount differs", closest
                line.note = f"Nearest BPS bill for this account: {closest['amount_cents'] / 100:,.2f}"
                continue
            line.status = "no bill"
            line.note = "No BPS bill with this account"

    # BPS card payments that should be on a statement but aren't.
    last_end: dict[str, date] = {}
    for st in statements:
        start = st.period_start or date.min
        st.missing = [p for p in payments if p.get("card", p["channel"]) == st.channel and id(p) not in used_payments
                      and start <= p["on"] <= st.period_end - timedelta(days=PAID_LATE_DAYS)]
        last_end[st.channel] = max(last_end.get(st.channel, date.min), st.period_end)
    waiting = defaultdict(list)
    for p in payments:
        if id(p) in used_payments:
            continue
        card = p.get("card", p["channel"])
        end = last_end.get(card)
        if end is None or p["on"] > end - timedelta(days=PAID_LATE_DAYS):
            waiting[card].append(p)
    return dict(waiting)


async def build(db: AsyncSession, link: Optional[dict] = None) -> dict:
    """Everything the page shows. {"ready": False, "reason": ...} when it isn't set up."""
    link = link if link is not None else load_link()
    if not link or not link["cards"]:
        return {"ready": False, "reason": "not set up", "path": link_path()}
    try:
        statements = read_statements(link["bpi_db"], link["cards"])
    except (FileNotFoundError, sqlite3.Error) as exc:
        return {"ready": False, "reason": f"Can't read the BPI database: {exc}", "path": link_path()}
    card_of = {code: codes[0] for codes in link["cards"].values() for code in codes}  # channel → its card's main code
    channels = {c.code: c for c in await list_payment_channels(db, active_only=False)}
    fee_of = {code: to_cents(channels[code].fee or 0) if code in channels else 0 for code in card_of}
    fees: dict[str, set] = defaultdict(set)
    for code, card in card_of.items():
        fees[card].add(fee_of[code])
    payments = await card_payments(db, set(card_of))
    for p in payments:
        p["card"] = card_of[p["channel"]]
    bills = await all_bills(db)
    first = min((b["on"] for b in bills), default=None)
    if first:  # statements from before BPS had any bills can't be checked
        statements = [st for st in statements if st.period_end >= first]
    waiting = reconcile(statements, payments, bills, dict(fees))
    by_card: dict[str, list[Statement]] = defaultdict(list)
    for st in statements:
        by_card[st.channel].append(st)
    cards = []
    for codes in sorted(link["cards"].values(), key=lambda c: c[0]):
        main = codes[0]
        cards.append({"code": main, "codes": codes, "name": channels[main].name if main in channels else main,
                      "channel_fees": [(code, fee_of[code]) for code in codes],
                      "statements": list(reversed(by_card.get(main, []))), "waiting": waiting.get(main, []),
                      "waiting_cents": sum(p["paid_cents"] for p in waiting.get(main, []))})
    return {"ready": True, "cards": cards}
