"""
Bills at the register: several bills (any billers and accounts) paid together in one payment.

Each bill is saved to `bill_records` exactly like one from the BPS entry form (same charges, checks,
reference, customer list, audit log and SMS); the register keeps no copy of it. End of day already
counts bills from `bill_records`, so nothing else changes there.
"""
import re
from collections.abc import Iterable
from datetime import date, datetime
from app import clock
from typing import Optional

from fastapi import HTTPException
from pydantic import ValidationError
from sqlmodel import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.bill_controller import (
    build_record,
    check_account_for_biller,
    check_part_payment,
    has_active_biller_rule,
    find_monthly_duplicate,
    monthly_duplicate_message,
    quote_bill,
    statement_paid,
)
from pos.auth_adapter import User
from pos.controllers.sale_controller import PosError, _check_reference, _money, clean_text, split_payment
from pos.controllers.settings_controller import add_audit
from pos.models import PosSale, PosSaleBill, PosWallet
from pos.money import cash_due_cents
from pos.schemas import BillIn, BillsCheckoutIn

MAX_BILLS = 20
WALLET_METHODS = ("GCASH", "MAYA")
METHOD_NAMES = {"CASH": "cash", "GCASH": "GCash", "MAYA": "Maya", "BDO": "BDO", "BPI": "BPI"}


def peso_cents(value) -> int:
    return int(round(float(value or 0) * 100))


def _typed_cents(value: Optional[str]) -> int:
    """A typed amount (e.g. the cash received) in cents, or 0 when it's empty or not an amount."""
    return amount_cents(value or "") or 0


def _label(index: int, bill: BillIn) -> str:
    biller = clean_text(bill.biller, 120) or "?"
    account = clean_text(bill.account, 64) or "?"
    return f"Bill {index} ({biller} {account})"


def _detail(exc: HTTPException) -> str:
    return exc.detail if isinstance(exc.detail, str) else "please check the details"


def _statement(value: Optional[str], amount_cents: int, label: str = "Statement amount") -> Optional[int]:
    """The whole statement amount in cents for a part payment; None when it isn't one."""
    if value is None or not str(value).strip():
        return None
    cents = _money(value, label)
    if cents <= amount_cents:
        raise PosError(f"{label} must be more than the amount paid now (or untick part payment)")
    return cents


def _typed_late(value: Optional[str], label: str = "Late charge") -> Optional[float]:
    """The late charge typed from the bill, in pesos; None when left empty (the biller rule's applies)."""
    if value is None or not str(value).strip():
        return None
    return _money(value, label) / 100


async def quote(
    db: AsyncSession, *, biller: str, account: str, amount: str, due_date: Optional[date], personal: bool,
    late_charge: Optional[str] = None, statement_amt: Optional[str] = None,
) -> dict:
    """Charges for one bill before it's added to the list, with the checks the save makes."""
    key = clean_text(biller, 120)
    if not key:
        raise PosError("Enter the biller")
    if not await has_active_biller_rule(db, key):
        return {"needs_rule": True, "biller": key}
    account_key = clean_text(account, 64)
    if account_key:
        error = await check_account_for_biller(db, account_key, key)
        if error:
            raise PosError(error)
    cents = _money(amount, "Bill amount")
    if cents <= 0:
        raise PosError("Bill amount must be more than zero")
    statement = _statement(statement_amt, cents)
    part = None
    if statement:
        error = account_key and await check_part_payment(db, key, account_key, statement / 100, cents / 100)
        if error:
            raise PosError(error)
        paid = await statement_paid(db, key, account_key, statement / 100) if account_key else 0
        paid_cents = peso_cents(paid)
        part = {"statement_cents": statement, "paid_before_cents": paid_cents, "left_after_cents": statement - paid_cents - cents}
    else:
        existing = account_key and await find_monthly_duplicate(db, account=account_key, bill_amt=cents / 100)
        if existing:
            raise PosError(monthly_duplicate_message(account_key, cents / 100, existing))
    amounts = await quote_bill(
        db, biller=key, bill_amt=cents / 100, due_date=due_date, personal="paid" if personal else None,
        late_charge_typed=_typed_late(late_charge),
    )
    rule = await quote_bill(db, biller=key, bill_amt=cents / 100, due_date=due_date)
    return {
        "needs_rule": False,
        "biller": key,
        "bill_cents": peso_cents(amounts["bill_amt"]),
        "late_charge_cents": peso_cents(amounts["late_charge"]),
        "rule_late_charge_cents": peso_cents(rule["late_charge"]),  # before any typed amount
        "charge_cents": peso_cents(amounts["charge"]),
        "total_cents": peso_cents(amounts["total"]),
        "part": part,
    }


# A payment reference typed with a bill means it's already paid to the biller, so the bill is saved as processed.
# Guard against an amount typed there by mistake (BPS-334: the cash received, 1000, saved an SMWD bill as processed).
SHORT_REFERENCE = 5
_AMOUNT = re.compile(r"^(?:₱|P|PHP)?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?$", re.IGNORECASE)


def amount_cents(text: str) -> Optional[int]:
    """The amount a reference reads as (1000, 1,000.00, ₱965.05), in cents, or None when it doesn't look like one."""
    match = _AMOUNT.match((text or "").strip())
    if not match:
        return None
    whole, cents = match.group(1).replace(",", ""), (match.group(2) or "0").ljust(2, "0")
    return int(whole) * 100 + int(cents)


def paid_reference_problem(reference: str, confirmed: bool, amounts: Iterable[int]) -> Optional[str]:
    """Why this payment reference can't be saved, or None. amounts: the bill's and the sale's amounts, in cents."""
    if not reference:
        return None
    cents = amount_cents(reference)
    if cents is not None and cents in {a for a in amounts if a}:
        return (f"payment reference {reference} is the same as an amount on this sale ({cents / 100:,.2f}). "
                "Type the biller's reference there only if it's already paid to the biller; the cash goes in Cash received")
    if len(reference) <= SHORT_REFERENCE and not confirmed:
        return (f"payment reference {reference} is very short. Check it's the biller's reference for a bill already "
                "paid to the biller, not an amount")
    return None


async def prepare_bills(
    db: AsyncSession, bills: list[BillIn], *, method: Optional[str], reference: Optional[str], personal: Optional[str],
    user: User, now: datetime, first_index: int = 1, sale_amounts: Iterable[int] = (),
) -> list[tuple[str, dict, int]]:
    """Check every bill (nothing is saved): (label, payload for build_record, total cents) for each.
    method is the bill_records payment method (None for bills paid from shop funds). sale_amounts: the sale's total
    and cash received in cents, which a bill's payment reference mustn't be (BPS-334)."""
    sale_amounts = list(sale_amounts)
    # Imported here: bill_routes is BPS's web layer, loaded once the app is set up.
    from app.routes.bill_routes import RecordCreate, prepare_new_record

    prepared: list[tuple[str, dict, int]] = []
    seen: set[tuple[str, int]] = set()  # same account and amount: a duplicate
    in_list: dict[tuple[str, str, int], int] = {}  # part payments per statement in this list, in cents
    for index, bill in enumerate(bills, start=first_index):
        label = _label(index, bill)
        biller = clean_text(bill.biller, 120)
        account = clean_text(bill.account, 64)
        if not account or not biller or not clean_text(bill.customer_name, 160):
            raise PosError(f"{label}: enter the account, biller and customer name")
        amount = _money(bill.bill_amt, f"{label} amount")
        late_typed = _typed_late(bill.late_charge, f"{label} late charge")
        if not await has_active_biller_rule(db, biller):
            raise PosError(f"{label}: {biller} has no biller rule yet. Add it first.")
        statement = _statement(bill.statement_amt, amount, f"{label} statement amount")
        if statement:
            # Part payments of one statement in the same list add up against what's left on it.
            key = (biller, account, statement)
            error = await check_part_payment(db, biller, account, statement / 100, amount / 100, in_list.get(key, 0) / 100)
            if error:
                raise PosError(f"{label}: {error}")
            in_list[key] = in_list.get(key, 0) + amount
        else:
            if (account, amount) in seen:
                raise PosError(f"{label}: duplicate, the same account and amount is already in the list")
            seen.add((account, amount))
        try:
            record_in = RecordCreate(
                txn_datetime=now,
                account=account,
                biller=biller,
                customer_name=clean_text(bill.customer_name, 160),
                cp_number=bill.cp_number or "",
                bill_amt=amount / 100,
                due_date=bill.due_date,
                payment_method=method,
                confirmation_reference=reference,
                payment_reference=clean_text(bill.payment_reference, 120),
                personal=personal,
                late_charge_typed=late_typed,
                statement_amt=statement / 100 if statement else None,
            )
            payload = await prepare_new_record(db, record_in, user)
        except ValidationError as exc:
            raise PosError(f"{label}: please check the details") from exc
        except HTTPException as exc:
            raise PosError(f"{label}: {_detail(exc)}") from exc
        existing = not statement and await find_monthly_duplicate(db, account=account, bill_amt=amount / 100, txn_date=now.date())
        if existing:
            raise PosError(f"{label}: {monthly_duplicate_message(account, amount / 100, existing)}")
        amounts = await quote_bill(
            db, biller=biller, bill_amt=amount / 100, due_date=bill.due_date, personal=personal, late_charge_typed=late_typed
        )
        total_cents = peso_cents(amounts["total"])
        problem = paid_reference_problem(
            clean_text(bill.payment_reference, 120) or "", bill.payment_reference_confirmed,
            [amount, statement or 0, total_cents, cash_due_cents(total_cents), *sale_amounts],
        )
        if problem:
            raise PosError(f"{label}: {problem}")
        prepared.append((label, payload, total_cents))
    return prepared


async def add_bills(db: AsyncSession, prepared: list[tuple[str, dict, int]], cash_each: list[int]) -> list:
    """Add the checked bills to the session (flushed, not committed); cash_each is each bill's cash in cents."""
    records = []
    for (label, payload, _), cents in zip(prepared, cash_each):
        payload["cash"] = cents / 100
        try:
            record = await build_record(db, payload)
        except HTTPException as exc:
            raise PosError(f"{label}: {_detail(exc)}") from exc
        db.add(record)
        await db.flush()
        records.append(record)
    return records


async def finish_bills(db: AsyncSession, records: list, user: User) -> None:
    """After the commit: customer list, audit log and SMS for each bill, as from the entry form."""
    from app.routes.bill_routes import finish_new_record

    for record in records:
        await db.refresh(record)
        await finish_new_record(db, record, user, channel="register")


async def _bills_sale(db: AsyncSession, records: list, *, method: Optional[str], reference: Optional[str],
                     cash: int, change: int, personal: Optional[str], user: User, split: Optional[dict] = None,
                     rounding: int = 0) -> PosSale:
    """
    A sale of only these bills, as when they're rung up in the shop sale: it holds the one payment
    (cash and change, or the GCash/Maya/bank transfer) for the receipt and the History list. Its own
    total is zero, so Summary and End of day still count the bills from their own records only.
    """
    if method is None:
        payment = {"payment_method": "shop"}
    elif method == "CASH":
        payment = {"payment_method": "cash", "cash_cents": cash, "change_cents": change, "rounding_cents": rounding,
                   **(split or {})}
    elif method in WALLET_METHODS:
        wallet = (
            await db.execute(
                select(PosWallet).where(PosWallet.provider == method, PosWallet.is_active).order_by(PosWallet.id).limit(1)
            )
        ).scalar_one_or_none()
        payment = {"payment_method": "wallet", "pay_wallet_id": wallet.id if wallet else None,
                   "pay_wallet_name": wallet.name if wallet else method, "payment_reference": reference}
    else:
        payment = {"payment_method": "bank", "pay_wallet_name": method, "payment_reference": reference}
    first = records[0]
    sale = PosSale(
        cashier_user_id=user.id, customer_name=first.customer_name, total_cents=0, checkout_paid_cents=0,
        amount_paid_cents=0, personal=personal, **payment,
    )
    db.add(sale)
    await db.flush()
    sale.sale_no = f"S-{sale.id:06d}"
    for record in records:
        db.add(PosSaleBill(sale_id=sale.id, bill_record_id=record.id))
    add_audit(db, "sale", sale.id, "create", user.id, {"sale_no": sale.sale_no, "bills": len(records), "from": "bills tab"})
    return sale


async def checkout(db: AsyncSession, data: BillsCheckoutIn, user: User) -> dict:
    if not data.bills:
        raise PosError("Add at least one bill")
    if len(data.bills) > MAX_BILLS:
        raise PosError(f"At most {MAX_BILLS} bills at a time")

    method = None if data.personal == "shop" else data.payment_method  # from shop funds: nothing received
    reference = clean_text(data.reference, 120) if method and method != "CASH" else None
    if method in WALLET_METHODS:
        if not reference:
            raise PosError(f"Enter the {METHOD_NAMES[method]} reference no.")
        await _check_reference(db, reference)  # one transfer, used once: not again for a cash-in or sale
    split = None
    if (data.split_amount or "").strip():
        if method != "CASH":
            raise PosError("Only a cash payment can have part paid by GCash/Maya")
        split = await split_payment(db, data.split_wallet_id, data.split_amount, data.split_reference)

    prepared = await prepare_bills(
        db, data.bills, method=method, reference=reference, personal=data.personal, user=user, now=clock.now(),
        sale_amounts=[_typed_cents(data.cash)],
    )
    totals = [total for _, _, total in prepared]
    rounding = 0
    if method is None:
        due, cash, cash_each = 0, 0, [0] * len(prepared)
    elif method == "CASH":
        cash_each = [cash_due_cents(total) for total in totals]
        # The whole total is rounded to the peso once, not each bill; the difference is kept on the sale.
        due = cash_due_cents(sum(totals))
        rounding = due - sum(cash_each)
        if split:
            if split["split_cents"] > due:
                raise PosError(f"Amount sent by {split['split_wallet_name']} is more than the total (₱{due / 100:,.2f})")
            due -= split["split_cents"]  # the rest is in cash
        if (data.cash or "").strip():
            cash = _money(data.cash, "Cash received")
        elif due <= 0:
            cash = 0  # all of it was sent by GCash/Maya
        else:
            raise PosError("Enter the cash received")
        if cash < due:
            raise PosError(f"Cash received is less than the {'rest' if split else 'total'} (₱{due / 100:,.2f})")
        cash_each[-1] += cash - due + rounding  # the change is on the last bill, so the bills add up to what was handed over
    else:
        cash_each = list(totals)  # GCash, Maya and bank: exact, no change
        due = cash = sum(totals)

    try:
        records = await add_bills(db, prepared, cash_each)
        sale = await _bills_sale(db, records, method=method, reference=reference, cash=cash, change=cash - due,
                                 personal=data.personal, user=user, split=split, rounding=rounding)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    await finish_bills(db, records, user)

    first = records[0]
    return {
        "sale_id": sale.id,
        "sale_no": sale.sale_no,
        "ids": [r.id for r in records],
        "references": [r.reference for r in records],
        "count": len(records),
        "total_cents": sum(totals),
        "due_cents": due,
        "cash_cents": cash,
        "change_cents": cash - due,
        "payment_method": method,
        "split_cents": split["split_cents"] if split else 0,
        "split_wallet_name": split["split_wallet_name"] if split else None,
        "customer_name": first.customer_name,
        "cp_number": first.cp_number,
    }
