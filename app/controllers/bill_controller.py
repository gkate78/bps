import csv
import io
import json
import math
import os
import re
import secrets
from datetime import date, datetime, timedelta
from typing import Optional
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import and_, asc, desc, func, or_, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.models.biller_rule import BillerRule
from app.models.bill_record_import_raw import BillRecordImportRaw
from app.models.bill_record import BillRecord
from app.models.bill_payment import BillPayment
from app.models.customer import Customer

ROUTING_URGENT_WINDOW_DAYS = max(0, int(os.getenv("ROUTING_URGENT_WINDOW_DAYS", "3")))


def _parse_date(value: str | None) -> Optional[date]:
    if not value:
        return None

    cleaned = value.strip()
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%m/%d/%Y %H:%M:%S"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def _parse_datetime(value: str | None) -> Optional[datetime]:
    if not value:
        return None

    cleaned = value.strip()
    for fmt in (
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y %H:%M",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%f",
    ):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


# Spreadsheet error values and "not available" markers that mean "no value".
SPREADSHEET_PLACEHOLDERS = {
    "#N/A", "#NAME?", "#REF!", "#VALUE!", "#DIV/0!", "#NUM!", "#NULL!", "#SPILL!", "#CALC!", "NA", "N/A",
}


def _is_placeholder(value) -> bool:
    return str(value or "").strip().upper() in SPREADSHEET_PLACEHOLDERS


def normalize_cp_number(value) -> str:
    """Digits-only mobile number; restores a leading 0 dropped by spreadsheets and blanks placeholders like NA."""
    raw = str(value or "").strip()
    if _is_placeholder(raw) or re.fullmatch(r"\d{1,2}/\d{1,2}/\d{2,4}", raw):
        return ""
    # Spreadsheets sometimes format a phone as a number, e.g. "9,477,437,685.00".
    raw = re.sub(r"\.0+$", "", raw.replace(",", ""))
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10 and digits.startswith("9"):
        return "0" + digits
    if len(digits) == 12 and digits.startswith("639"):
        return "0" + digits[2:]
    return digits


def _header_key(name) -> str:
    return " ".join(str(name or "").split()).lower()


def _csv_cell(row: dict, *names: str) -> str:
    """First real value for any header alias (exact key, then case- and spacing-insensitive)."""
    for name in names:
        if not name:
            continue
        if name in row:
            v = row.get(name)
            if v is not None and str(v).strip() and not _is_placeholder(v):
                return str(v).strip()
    lowered = {_header_key(k): v for k, v in row.items()}
    for name in names:
        lk = _header_key(name)
        if lk in lowered:
            v = lowered[lk]
            if v is not None and str(v).strip() and not _is_placeholder(v):
                return str(v).strip()
    return ""


def _parse_float(value: str | None) -> float:
    if not value:
        return 0.0

    cleaned = str(value).replace(",", "").strip()
    if cleaned == "":
        return 0.0
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def _normalized_amount(payload: dict) -> float:
    bill_amt = float(payload.get("bill_amt", 0) or 0)
    total = float(payload.get("total", 0) or 0)
    # Duplicate detection for data entry should primarily use bill amount.
    # Computed totals can vary when charges/rules change over time.
    return round(bill_amt if bill_amt > 0 else total, 2)


def _normalize_text_fields(payload: dict) -> dict:
    for key in (
        "account",
        "biller",
        "customer_name",
        "cp_number",
        "reference",
        "confirmation_reference",
        "payment_method",
        "notes",
        "payment_channel",
    ):
        value = payload.get(key)
        if value is None:
            continue
        payload[key] = normalize_cp_number(value) if key == "cp_number" else str(value).strip().upper()
    return payload


def _has_text(value) -> bool:
    return value is not None and str(value).strip() != ""


def _stamp_settled(record: BillRecord, had_payment_reference: bool) -> None:
    """Record when a bill is first paid to the biller; clear it if the payment reference is removed."""
    has_reference = _has_text(record.payment_reference)
    if has_reference and not had_payment_reference:
        record.settled_at = datetime.now()
    elif not has_reference:
        record.settled_at = None


def _sanitize_payment_fields(payload: dict) -> dict:
    method = str(payload.get("payment_method") or "").strip().upper()
    if method == "CASH":
        payload["confirmation_reference"] = None
    return payload


def _normalized_biller_key(value: str) -> str:
    return str(value or "").strip().upper()


async def _get_biller_rule_maps(db: AsyncSession) -> tuple[dict[str, float], dict[str, tuple[float, float]]]:
    """Service charge, and late charge as (fixed pesos, percent of the bill), for each active biller."""
    result = await db.execute(select(BillerRule).where(BillerRule.is_active == True))  # noqa: E712
    rules = result.scalars().all()

    charge_map = {
        str(item.biller or "").strip().upper(): round(float(item.service_charge or 0), 2)
        for item in rules
        if str(item.biller or "").strip()
    }
    late_map = {
        str(item.biller or "").strip().upper(): (round(float(item.late_charge or 0), 2), float(item.late_charge_rate or 0))
        for item in rules
        if str(item.biller or "").strip()
    }
    return charge_map, late_map


def _normalized_payment_method(value: Optional[str]) -> str:
    key = str(value or "").strip().upper().replace("-", "_")
    aliases = {
        "BPI CREDIT CARD": "BPI_CC",
        "BPICC": "BPI_CC",
    }
    return aliases.get(key, key)


BUILT_IN_CHANNELS = ("CASH", "GCASH", "MAYA", "BAYAD", "BPI_CC", "BPI")
OTHER_CHANNELS_KEY = "*"  # in the system charge maps: the other channels' fees, for every biller


async def list_payment_channels(db: AsyncSession, active_only: bool = True) -> list:
    from app.models import PaymentChannel

    query = select(PaymentChannel).order_by(PaymentChannel.code)
    if active_only:
        query = query.where(PaymentChannel.is_active == True)  # noqa: E712
    return list((await db.execute(query)).scalars().all())


async def payment_channel_codes(db: AsyncSession) -> set[str]:
    """The channels a bill can be paid to the biller through: the built-in ones and the active ones from Settings."""
    return set(BUILT_IN_CHANNELS) | {c.code for c in await list_payment_channels(db)}


async def _get_biller_system_charge_maps(db: AsyncSession) -> dict[str, dict[str, float]]:
    result = await db.execute(select(BillerRule).where(BillerRule.is_active == True))  # noqa: E712
    return system_charge_maps(result.scalars().all(), await list_payment_channels(db, active_only=False))


def system_charge_maps(rules, channels) -> dict[str, dict[str, float]]:
    """Each active biller's charge per channel, plus the other channels' fees under OTHER_CHANNELS_KEY."""
    maps: dict[str, dict[str, float]] = {}
    for item in rules:
        key = _normalized_biller_key(item.biller)
        if not key:
            continue
        maps[key] = {
            "CASH": round(float(item.system_charge_cash or 0), 2),
            "GCASH": round(float(item.system_charge_gcash or 0), 2),
            "MAYA": round(float(item.system_charge_maya or 0), 2),
            "BAYAD": round(float(item.system_charge_bayad or 0), 2),  # the rebate
            "BAYAD_FEE": round(float(item.bayad_fee or 0), 2),
            "BPI_CC": round(float(item.system_charge_bpi_cc or 0), 2),
            "BPI": round(float(item.system_charge_bpi or 0), 2),
        }
    # Channels from Settings (e.g. a credit card) cost the same fixed fee per payment whatever the biller.
    maps[OTHER_CHANNELS_KEY] = {c.code: round(float(c.fee or 0), 2) for c in channels}
    return maps


def biller_payout(biller: Optional[str], channel: Optional[str], amount, system_maps: dict[str, dict[str, float]]) -> float:
    """What leaves the drawer or wallet when the shop pays the biller: the amount plus the channel's system charge.
    Bayad takes the amount plus its fee for the biller and gives a rebate back, so the rebate is taken off.
    Service and late charges stay with the shop."""
    rule = system_maps.get(_normalized_biller_key(biller), {})
    method = _normalized_payment_method(channel)
    if method == "BAYAD":
        extra = float(rule.get("BAYAD_FEE", 0)) - float(rule.get("BAYAD", 0))
    elif method in system_maps.get(OTHER_CHANNELS_KEY, {}):
        extra = float(system_maps[OTHER_CHANNELS_KEY][method])  # a fixed fee per payment (e.g. a credit card)
    else:
        extra = float(rule.get(method, 0))
    return round(float(amount or 0) + extra, 2)


def _record_total_charges(record: BillRecord, system_maps: dict[str, dict[str, float]]) -> float:
    base = round(float(record.charge or 0) + float(record.late_charge or 0), 2)
    biller_key = _normalized_biller_key(record.biller)
    method_key = _normalized_payment_method(record.payment_method)
    system_charge = round(float(system_maps.get(biller_key, {}).get(method_key, 0)), 2)
    if method_key == "BAYAD":  # the rebate comes back, the fee is paid
        adjusted = base + system_charge - float(system_maps.get(biller_key, {}).get("BAYAD_FEE", 0))
    else:
        adjusted = base - system_charge
    return round(adjusted, 2)


async def get_biller_charges(db: AsyncSession) -> dict[str, float]:
    charge_map, _ = await _get_biller_rule_maps(db)
    return charge_map


async def get_biller_late_charges(db: AsyncSession) -> dict[str, tuple[float, float]]:
    _, late_map = await _get_biller_rule_maps(db)
    return late_map


async def get_biller_account_digits(db: AsyncSession) -> dict[str, int]:
    result = await db.execute(select(BillerRule).where(BillerRule.is_active == True))  # noqa: E712
    rules = result.scalars().all()
    return {
        _normalized_biller_key(item.biller): int(item.account_digits)
        for item in rules
        if item.account_digits is not None and int(item.account_digits) > 0
    }


ACCOUNT_FORMATS = ("NUMERIC", "ALPHANUMERIC")


def normalize_account_format(value) -> str:
    """NUMERIC (default) or ALPHANUMERIC; accepts a few friendly spellings from forms and CSV files."""
    key = re.sub(r"[^A-Z]", "", str(value or "").upper())
    if key in {"ALPHANUMERIC", "LETTERSANDNUMBERS", "LETTERSNUMBERS", "MIXED", "TEXT"}:
        return "ALPHANUMERIC"
    return "NUMERIC"


def account_format_error(account: str, biller: str, length: Optional[int], account_format: str) -> Optional[str]:
    """Message explaining why the account doesn't fit the biller's rule, or None if it does."""
    value = str(account or "").strip().upper()
    if account_format == "ALPHANUMERIC":
        if not re.fullmatch(r"[A-Z0-9]+", value):
            return f"Account must contain only letters and numbers (no spaces or symbols) for {biller}"
        if length and len(value) != length:
            return f"Account must be exactly {length} letters/numbers for {biller}"
        return None
    if not value.isdigit():
        return f"Account must contain numbers only for {biller}"
    if length and len(value) != length:
        return f"Account must be exactly {length} digits (numbers only) for {biller}"
    return None


async def get_biller_account_formats(db: AsyncSession) -> dict[str, str]:
    result = await db.execute(select(BillerRule).where(BillerRule.is_active == True))  # noqa: E712
    return {_normalized_biller_key(item.biller): normalize_account_format(item.account_format) for item in result.scalars()}


async def check_account_for_biller(db: AsyncSession, account: str, biller: str) -> Optional[str]:
    """Validate an account against the biller's active rule; billers without a rule are checked elsewhere."""
    key = _normalized_biller_key(biller)
    rule = (
        await db.execute(select(BillerRule).where(BillerRule.biller == key, BillerRule.is_active == True))  # noqa: E712
    ).scalar_one_or_none()
    if rule is None:
        return None
    length = int(rule.account_digits) if rule.account_digits else None
    return account_format_error(account, key, length, normalize_account_format(rule.account_format))


async def has_active_biller_rule(db: AsyncSession, biller: str) -> bool:
    key = _normalized_biller_key(biller)
    if not key:
        return False
    result = await db.execute(
        select(BillerRule.id)
        .where(BillerRule.biller == key)
        .where(BillerRule.is_active == True)  # noqa: E712
        .limit(1)
    )
    return result.scalar_one_or_none() is not None


async def decide_payment_channel(
    db: AsyncSession,
    *,
    biller: str,
    total: float,
    due_date: Optional[date],
    online_available: bool = True,
) -> dict:
    """
    Decide suggested payment channel (ONLINE or BRANCH_MANUAL) using:
    - active biller rule as routing prerequisite
    - urgency window (due within N days, including overdue) with online priority
    - non-urgent default to branch/manual
    """
    key = _normalized_biller_key(biller)
    if not key or not await has_active_biller_rule(db, key):
        return {"channel": "BRANCH_MANUAL", "reason": "NO_ACTIVE_BILLER_RULE", "policy": None}
    if not online_available:
        return {"channel": "BRANCH_MANUAL", "reason": "ONLINE_UNAVAILABLE", "policy": None}

    today = date.today()
    if due_date is not None:
        urgent_until = today + timedelta(days=ROUTING_URGENT_WINDOW_DAYS)
        if due_date <= urgent_until:
            return {"channel": "ONLINE", "reason": "URGENT_DUE_DATE_ONLINE_PRIORITY", "policy": None}

    return {"channel": "BRANCH_MANUAL", "reason": "NON_URGENT_DEFAULT_BRANCH", "policy": None}


def _compute_charge(biller: str, bill_amount: float, charge_map: dict[str, float]) -> float:
    if not biller or bill_amount <= 0:
        return 0.0

    predefined_charge = charge_map.get(biller.strip().upper())
    if predefined_charge is None:
        return 0.0

    if bill_amount <= 3300:
        return round(max(predefined_charge, 15.0), 2)

    computed = math.ceil((bill_amount - 3300) / 1000) * 10 + 15
    return round(float(computed), 2)


def late_charge_for(rule: tuple[float, float], bill_amt: float) -> float:
    """The rule's late charge for an overdue bill: fixed pesos plus a percent of the bill (to the centavo)."""
    fixed, rate = rule
    return round(float(fixed or 0) + float(bill_amt or 0) * float(rate or 0) / 100 + 1e-9, 2)


def _compute_late_charge(
    biller: str,
    due_date: Optional[date],
    late_map: dict[str, tuple[float, float]],
    ref_date: Optional[date] = None,
    bill_amt: float = 0,
    typed: Optional[float] = None,
) -> float:
    """Zero unless overdue; then the amount the cashier typed from the bill, else the biller rule's."""
    if due_date is None:
        return 0.0
    basis_date = ref_date or date.today()
    if due_date >= basis_date:
        return 0.0
    if typed is not None:
        return round(max(float(typed), 0.0), 2)
    return late_charge_for(late_map.get(biller.strip().upper(), (0.0, 0.0)), bill_amt)


def cash_to_collect(total: float, payment_method: Optional[str] = None) -> float:
    """Cash is collected to the whole peso: under 50 centavos rounds down, 50 and up rounds up
    (₱1,025.45 → ₱1,025, ₱1,025.50 → ₱1,026). GCash, Maya and bank payments stay exact."""
    if str(payment_method or "").strip().upper() not in ("", "CASH"):
        return round(float(total or 0), 2)
    cents = int(round(float(total or 0) * 100))
    return float((cents + 50) // 100)


def _apply_computations(payload: dict, charge_map: dict[str, float], late_map: dict) -> dict:
    bill_amt = round(float(payload.get("bill_amt", 0) or 0), 2)
    due_date = payload.get("due_date")
    txn_date = payload.get("txn_date")
    # A late charge typed from the printed bill (e.g. a water district's penalty) replaces the rule's.
    typed = payload.pop("late_charge_typed", None)
    late_charge = _compute_late_charge(
        str(payload.get("biller", "") or ""), due_date, late_map, txn_date, bill_amt=bill_amt, typed=typed
    )
    cash = round(float(payload.get("cash", 0) or 0), 2)
    biller = str(payload.get("biller", "") or "").strip()

    # The owner's own bill (personal): no service charge and no late charge.
    if payload.get("personal"):
        late_charge = 0.0
    charge = 0.0 if payload.get("personal") else _compute_charge(biller, bill_amt, charge_map)
    total = round(bill_amt + late_charge + charge, 2)
    if payload.get("personal") == "shop":
        cash = 0.0  # paid from shop funds: nothing received
        change_amt = 0.0
    else:
        change_amt = round(cash - cash_to_collect(total, payload.get("payment_method")), 2)

    payload["bill_amt"] = bill_amt
    payload["amt2"] = late_charge
    payload["late_charge"] = late_charge
    payload["charge"] = charge
    payload["total"] = total
    payload["cash"] = cash
    payload["change_amt"] = change_amt
    return payload


AMOUNT_REVIEW_ISSUES = {
    "TOTAL_MISMATCH": "Total doesn't equal bill + late charge + charge",
    "CHARGE_DIFFERS_FROM_RULE": "Service charge differs from biller rule",
    "LATE_CHARGE_DIFFERS_FROM_RULE": "Late charge differs from biller rule",
}


def _apply_file_amounts(
    payload: dict,
    file_amounts: dict[str, Optional[float]],
    charge_map: dict[str, float],
    late_map: dict,
) -> tuple[dict, Optional[dict]]:
    """Keep the amounts recorded in an import file (what was actually collected), filling blanks from the
    biller rules. Returns the payload and an amount review note when the file disagrees with the rules
    or its amounts don't add up."""
    expected = _apply_computations(dict(payload), charge_map, late_map)
    bill_amt = expected["bill_amt"]
    late_charge = file_amounts["late_charge"] if file_amounts.get("late_charge") is not None else expected["late_charge"]
    charge = file_amounts["charge"] if file_amounts.get("charge") is not None else expected["charge"]
    parts_total = round(bill_amt + late_charge + charge, 2)
    total = file_amounts["total"] if file_amounts.get("total") is not None else parts_total
    cash = round(float(payload.get("cash", 0) or 0), 2)
    change_amt = file_amounts["change_amt"] if file_amounts.get("change_amt") is not None else round(cash - cash_to_collect(total, payload.get("payment_method")), 2)

    issues = []
    if abs(parts_total - total) >= 0.01:
        issues.append("TOTAL_MISMATCH")
    if file_amounts.get("charge") is not None and abs(charge - expected["charge"]) >= 0.01:
        issues.append("CHARGE_DIFFERS_FROM_RULE")
    if file_amounts.get("late_charge") is not None and abs(late_charge - expected["late_charge"]) >= 0.01:
        issues.append("LATE_CHARGE_DIFFERS_FROM_RULE")

    payload.update(
        {
            "bill_amt": bill_amt,
            "late_charge": round(late_charge, 2),
            "amt2": round(late_charge, 2),
            "charge": round(charge, 2),
            "total": round(total, 2),
            "cash": cash,
            "change_amt": round(change_amt, 2),
        }
    )
    review = None
    if issues:
        review = {
            "issues": issues,
            "expected": {
                "late_charge": expected["late_charge"],
                "charge": expected["charge"],
                "total_from_parts": parts_total,
            },
        }
    return payload, review


async def _is_duplicate_record(
    db: AsyncSession,
    *,
    txn_date: date,
    account: str,
    biller: str,
    amount: float,
    exclude_id: Optional[int] = None,
) -> bool:
    rounded_amount = round(amount, 2)
    amount_filter = or_(
        BillRecord.total == rounded_amount,
        BillRecord.bill_amt == rounded_amount,
    )
    stmt = select(BillRecord.id).where(
        and_(
            BillRecord.txn_date == txn_date,
            BillRecord.account == account,
            BillRecord.biller == biller,
            amount_filter,
        )
    )
    if exclude_id is not None:
        stmt = stmt.where(BillRecord.id != exclude_id)

    result = await db.execute(stmt.limit(1))
    return result.scalar_one_or_none() is not None


async def _generate_reference(db: AsyncSession, txn_date: date) -> str:
    date_part = txn_date.strftime("%Y%m%d")
    for _ in range(10):
        candidate = f"REF-{date_part}-{secrets.token_hex(3).upper()}"
        exists = await db.execute(select(BillRecord.id).where(BillRecord.reference == candidate).limit(1))
        if exists.scalar_one_or_none() is None:
            return candidate

    return f"REF-{date_part}-{secrets.token_hex(6).upper()}"


async def quote_bill(
    db: AsyncSession, *, biller: str, bill_amt: float, due_date: Optional[date], personal: Optional[str] = None,
    late_charge_typed: Optional[float] = None,
) -> dict:
    """Late charge, service charge and total for a new bill today, from the active biller rules
    (or the late charge typed from the bill)."""
    charge_map, late_map = await _get_biller_rule_maps(db)
    amounts = _apply_computations(
        {"biller": biller, "bill_amt": bill_amt, "due_date": due_date, "txn_date": date.today(), "personal": personal,
         "late_charge_typed": late_charge_typed},
        charge_map,
        late_map,
    )
    return {key: amounts[key] for key in ("bill_amt", "late_charge", "charge", "total")}


def _month_range(day: date) -> tuple[date, date]:
    start = day.replace(day=1)
    end = (start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1))
    return start, end


async def find_monthly_duplicate(
    db: AsyncSession, *, account: str, bill_amt: float, txn_date: Optional[date] = None
) -> Optional[BillRecord]:
    """
    A bill already entered in the same calendar month for the same account and amount (any biller):
    a new bill like that is a duplicate (DEC-053). Matches the earlier bill's amount or its total.
    """
    account_key = str(account or "").strip().upper()
    amount = round(float(bill_amt or 0), 2)
    if not account_key or amount <= 0:
        return None
    start, end = _month_range(txn_date or date.today())
    stmt = (
        select(BillRecord)
        .where(
            BillRecord.account == account_key,
            BillRecord.txn_date >= start,
            BillRecord.txn_date < end,
            or_(BillRecord.bill_amt == amount, BillRecord.total == amount),
        )
        .order_by(BillRecord.txn_datetime, BillRecord.id)
        .limit(1)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


def monthly_duplicate_message(account: str, bill_amt: float, existing: BillRecord) -> str:
    when = existing.txn_date.strftime("%m/%d/%Y") if existing.txn_date else "this month"
    return (
        f"Duplicate: account {str(account).strip().upper()} already has a bill of ₱{float(bill_amt):,.2f} this month "
        f"({existing.biller}, {when}, {existing.reference or 'no reference'})"
    )


async def create_record(db: AsyncSession, payload: dict) -> BillRecord:
    record = await build_record(db, payload)
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return record


async def build_record(db: AsyncSession, payload: dict) -> BillRecord:
    """The new bill with its charges and reference, not added to the session yet. Raises 409 for a duplicate."""
    txn_datetime = payload.get("txn_datetime") or datetime.now()
    txn_date = payload.get("txn_date") or txn_datetime.date()
    payload["txn_datetime"] = txn_datetime
    payload["txn_date"] = txn_date

    payload = _normalize_text_fields(payload)
    payload = _sanitize_payment_fields(payload)
    charge_map, late_map = await _get_biller_rule_maps(db)
    payload = _apply_computations(payload, charge_map, late_map)

    # New bills: the same account and amount only once a month (DEC-053). Edits and CSV imports
    # keep the same-day check. Part payments of one statement can repeat an amount (checked against
    # what's left on the statement instead).
    amount = _normalized_amount(payload)
    existing = None
    if not payload.get("statement_amt"):
        existing = await find_monthly_duplicate(db, account=payload["account"], bill_amt=amount, txn_date=txn_date)
    if existing is not None:
        raise HTTPException(status_code=409, detail=monthly_duplicate_message(payload["account"], amount, existing))

    reference = payload.get("reference")
    if not reference:
        reference = await _generate_reference(db, txn_date)

    record = BillRecord(
        txn_datetime=payload["txn_datetime"],
        txn_date=payload["txn_date"],
        account=payload["account"],
        biller=payload["biller"],
        customer_name=payload["customer_name"],
        cp_number=payload.get("cp_number", ""),
        bill_amt=payload.get("bill_amt", 0),
        amt2=payload.get("amt2", payload.get("late_charge", 0)),
        late_charge=payload.get("late_charge", payload.get("amt2", 0)),
        charge=payload.get("charge", 0),
        total=payload.get("total", 0),
        cash=payload.get("cash", 0),
        change_amt=payload.get("change_amt", 0),
        due_date=payload.get("due_date"),
        notes=payload.get("notes"),
        reference=reference,
        confirmation_reference=payload.get("confirmation_reference"),
        payment_reference=payload.get("payment_reference"),
        payment_method=payload.get("payment_method"),
        payment_channel=payload.get("payment_channel"),
        processed_by_user_id=payload.get("processed_by_user_id"),
        created_by_user_id=payload.get("created_by_user_id"),
        personal=payload.get("personal"),
        statement_amt=payload.get("statement_amt") or None,
    )
    _stamp_settled(record, had_payment_reference=False)
    return record


async def get_record(db: AsyncSession, record_id: int) -> BillRecord:
    result = await db.execute(select(BillRecord).where(BillRecord.id == record_id))
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="Record not found")
    return record


AMOUNT_INPUT_FIELDS = ("biller", "bill_amt", "late_charge", "charge", "total", "cash", "change_amt", "due_date", "txn_date")


def _amount_inputs_changed(record: BillRecord, updates: dict) -> bool:
    for key in AMOUNT_INPUT_FIELDS:
        new, old = updates.get(key), getattr(record, key)
        if isinstance(old, (int, float)) and not isinstance(old, bool):
            if abs(float(new or 0) - float(old or 0)) >= 0.005:
                return True
        elif str(new or "").strip().upper() != str(old or "").strip().upper():
            return True
    return False


_KEEP = object()


def _edited_amounts(updates: dict) -> dict:
    """An edited bill's amounts: bill + late charge + service charge as given (none for the owner's own bill)."""
    personal = updates.get("personal")
    bill_amt = round(float(updates.get("bill_amt") or 0), 2)
    late_charge = 0.0 if personal else round(float(updates.get("late_charge") or 0), 2)
    charge = 0.0 if personal else round(float(updates.get("charge") or 0), 2)
    total = round(bill_amt + late_charge + charge, 2)
    cash = round(float(updates.get("cash") or 0), 2)
    if personal == "shop":
        cash, change_amt = 0.0, 0.0  # paid from shop funds: nothing received
    else:
        change_amt = round(cash - cash_to_collect(total, updates.get("payment_method")), 2)
    updates.update(bill_amt=bill_amt, late_charge=late_charge, amt2=late_charge, charge=charge, total=total,
                   cash=cash, change_amt=change_amt)
    return updates


async def update_record(db: AsyncSession, record_id: int, updates: dict) -> BillRecord:
    record = await get_record(db, record_id)
    personal_update = updates.get("personal", _KEEP)

    merged = {
        "txn_date": updates.get("txn_date", record.txn_date),
        "account": updates.get("account", record.account),
        "biller": updates.get("biller", record.biller),
        "bill_amt": updates.get("bill_amt", record.bill_amt),
        "total": updates.get("total", record.total),
    }

    merged = _normalize_text_fields(merged)
    charge_map, late_map = await _get_biller_rule_maps(db)
    merged = _apply_computations(merged, charge_map, late_map)
    amount = _normalized_amount(merged)
    if float(merged.get("bill_amt", 0) or 0) <= 0:
        raise HTTPException(status_code=400, detail="Bill amount is required")

    due_date = updates.get("due_date", record.due_date)
    if due_date is None:
        raise HTTPException(status_code=400, detail="Due date is required")

    is_duplicate = await _is_duplicate_record(
        db,
        txn_date=merged["txn_date"],
        account=merged["account"],
        biller=merged["biller"],
        amount=amount,
        exclude_id=record_id,
    )
    if is_duplicate:
        raise HTTPException(
            status_code=409,
            detail="Duplicate detected: same date, account, biller, and amount already exists",
        )

    updates = _normalize_text_fields(
        {
            "txn_date": updates.get("txn_date", record.txn_date),
            "account": updates.get("account", record.account),
            "biller": updates.get("biller", record.biller),
            "customer_name": updates.get("customer_name", record.customer_name),
            "cp_number": updates.get("cp_number", record.cp_number),
            "bill_amt": updates.get("bill_amt", record.bill_amt),
            "late_charge": updates.get("late_charge", updates.get("amt2", record.late_charge)),
            "charge": updates.get("charge", record.charge),
            "total": updates.get("total", record.total),
            "cash": updates.get("cash", record.cash),
            "change_amt": updates.get("change_amt", record.change_amt),
            "due_date": updates.get("due_date", record.due_date),
            "notes": updates.get("notes", record.notes),
            "reference": updates.get("reference", record.reference),
            "confirmation_reference": updates.get("confirmation_reference", record.confirmation_reference),
            "payment_reference": updates.get("payment_reference", record.payment_reference),
            "payment_method": updates.get("payment_method", record.payment_method),
            "payment_channel": updates.get("payment_channel", record.payment_channel),
            "processed_by_user_id": updates.get("processed_by_user_id", record.processed_by_user_id),
            "statement_amt": updates.get("statement_amt", record.statement_amt) or None,
        }
    )
    # The owner's own bill can be marked (or unmarked) when editing; it has no charges.
    updates["personal"] = (personal_update if personal_update is not _KEEP else record.personal) or None
    personal_changed = (updates["personal"] or None) != (record.personal or None)
    if _amount_inputs_changed(record, updates) or personal_changed:
        # Edits don't recompute charges from the biller rules: the service and late charges were set when
        # the bill was entered (or are typed in the edit), and the total follows them.
        updates = _edited_amounts(updates)
        updates["amount_review"] = None
    else:
        # Keep stored amounts (e.g. amounts kept from an import file) when only other fields change.
        for key in ("late_charge", "charge", "total", "change_amt"):
            updates[key] = getattr(record, key)
        updates["amt2"] = record.late_charge
    updates = _sanitize_payment_fields(updates)

    had_payment_reference = _has_text(record.payment_reference)
    for key, value in updates.items():
        setattr(record, key, value)
    _stamp_settled(record, had_payment_reference)

    if not record.reference:
        record.reference = await _generate_reference(db, record.txn_date)

    record.updated_at = datetime.now()

    db.add(record)
    await db.commit()
    await db.refresh(record)
    return record


async def delete_record(db: AsyncSession, record_id: int) -> None:
    record = await get_record(db, record_id)
    # The register's link from a sale to this bill goes too. SQLite can give the next new bill the same id
    # (when the newest one is deleted), and a link left behind would then point the old sale at that bill.
    has_links = (
        await db.execute(text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'pos_sale_bills'"))
    ).first()
    if has_links:
        await db.execute(text("DELETE FROM pos_sale_bills WHERE bill_record_id = :id"), {"id": record_id})
    # Its payments to the biller (paid a part at a time) go with it.
    for payment in await bill_payments(db, record_id):
        await db.delete(payment)
    await db.delete(record)
    await db.commit()


# ---------- Part payments (a statement paid a part at a time, e.g. a credit card bill) ----------
PART_PAYMENT_DAYS = 120  # a statement's part payments are looked for this far back


def _statement_filter(biller: str, account: str, statement_amt: float):
    since = date.today() - timedelta(days=PART_PAYMENT_DAYS)
    return and_(
        BillRecord.biller == str(biller or "").strip().upper(),
        BillRecord.account == str(account or "").strip().upper(),
        BillRecord.statement_amt == round(float(statement_amt), 2),
        BillRecord.txn_date >= since,
    )


async def statement_paid(db: AsyncSession, biller: str, account: str, statement_amt: float, exclude_id: Optional[int] = None) -> float:
    """What's already been paid on this statement (same biller, account and statement amount)."""
    query = select(func.coalesce(func.sum(BillRecord.bill_amt), 0)).where(_statement_filter(biller, account, statement_amt))
    if exclude_id:
        query = query.where(BillRecord.id != exclude_id)
    return round(float((await db.execute(query)).scalar() or 0), 2)


async def check_part_payment(db: AsyncSession, biller: str, account: str, statement_amt: float, bill_amt: float,
                             already_in_list: float = 0, exclude_id: Optional[int] = None) -> Optional[str]:
    """An error when a part payment doesn't fit its statement: more than what's left on it."""
    statement = round(float(statement_amt or 0), 2)
    amount = round(float(bill_amt or 0), 2)
    if statement <= 0:
        return None
    paid = await statement_paid(db, biller, account, statement, exclude_id) + already_in_list
    left = round(statement - paid, 2)
    if left <= 0:
        return f"The statement of ₱{statement:,.2f} is already fully paid (₱{paid:,.2f})"
    if amount > left + 0.005:
        return (f"Only ₱{left:,.2f} is left on the statement of ₱{statement:,.2f} (₱{paid:,.2f} already paid); "
                f"pay at most that")
    return None


async def statement_left(db: AsyncSession, records: list) -> dict[int, float]:
    """For receipts: what's left on each part payment's statement right after that payment (by record id)."""
    left: dict[int, float] = {}
    for record in records:
        if not getattr(record, "statement_amt", None):
            continue
        paid = (
            await db.execute(
                select(func.coalesce(func.sum(BillRecord.bill_amt), 0)).where(
                    _statement_filter(record.biller, record.account, record.statement_amt),
                    or_(BillRecord.txn_datetime < record.txn_datetime,
                        and_(BillRecord.txn_datetime == record.txn_datetime, BillRecord.id <= record.id)),
                )
            )
        ).scalar() or 0
        left[record.id] = max(round(float(record.statement_amt) - float(paid), 2), 0)
    return left


async def open_statement(db: AsyncSession, biller: str, account: str) -> Optional[dict]:
    """The latest statement of this biller and account that still has something left to pay, with its payments."""
    biller_key, account_key = str(biller or "").strip().upper(), str(account or "").strip().upper()
    if not biller_key or not account_key:
        return None
    since = date.today() - timedelta(days=PART_PAYMENT_DAYS)
    rows = (
        await db.execute(
            select(BillRecord)
            .where(BillRecord.biller == biller_key, BillRecord.account == account_key,
                   BillRecord.statement_amt.is_not(None), BillRecord.txn_date >= since)
            .order_by(BillRecord.txn_datetime.desc(), BillRecord.id.desc())
        )
    ).scalars().all()
    seen: set[float] = set()
    for row in rows:
        statement = round(float(row.statement_amt), 2)
        if statement in seen:
            continue
        seen.add(statement)
        payments = [r for r in rows if round(float(r.statement_amt), 2) == statement]
        paid = round(sum(float(r.bill_amt or 0) for r in payments), 2)
        if statement - paid > 0.005:
            return {
                "statement_cents": int(round(statement * 100)),
                "paid_cents": int(round(paid * 100)),
                "left_cents": int(round((statement - paid) * 100)),
                "due_date": row.due_date.isoformat() if row.due_date else None,
                "payments": [{"date": r.txn_date.strftime("%m/%d/%Y"), "cents": int(round(float(r.bill_amt) * 100)),
                              "reference": r.reference} for r in reversed(payments)],
            }
    return None


# ---------- Payments to the biller a part at a time (the bill stays Pending until fully paid) ----------
def biller_due(record: BillRecord) -> float:
    """What the biller is paid for this bill: the bill amount only (the service and late charges are not part of it)."""
    return round(float(record.bill_amt or 0), 2)


async def bill_payments(db: AsyncSession, record_id: int) -> list[BillPayment]:
    rows = await db.execute(select(BillPayment).where(BillPayment.record_id == record_id).order_by(BillPayment.paid_at, BillPayment.id))
    return list(rows.scalars().all())


async def paid_to_biller(db: AsyncSession, record_ids: list[int]) -> dict[int, float]:
    """Sum of the payments to the biller per bill, for bills that have any."""
    if not record_ids:
        return {}
    rows = await db.execute(
        select(BillPayment.record_id, func.sum(BillPayment.amount)).where(BillPayment.record_id.in_(record_ids))
        .group_by(BillPayment.record_id)
    )
    return {rid: round(float(total or 0), 2) for rid, total in rows.all()}


def payments_summary(record: BillRecord, payments: list[BillPayment]) -> dict:
    due = biller_due(record)
    paid = round(sum(float(p.amount or 0) for p in payments), 2)
    return {
        "due": due,
        "paid": paid,
        "balance": round(max(due - paid, 0), 2),
        "items": [{"id": p.id, "paid_on": p.paid_on.isoformat(), "amount": p.amount, "reference": p.reference or "",
                   "channel": p.channel or ""} for p in payments],
    }


async def add_bill_payment(
    db: AsyncSession, record: BillRecord, *, amount: float, paid_on: Optional[date], reference: Optional[str],
    channel: Optional[str], user_id: Optional[int],
) -> dict:
    """A payment to the biller: lowers the balance; the bill is Pending until the balance is zero, then processed
    with this payment's reference and channel. Not committed here."""
    amount = round(float(amount or 0), 2)
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Enter the amount paid to the biller")
    payments = await bill_payments(db, record.id)
    summary = payments_summary(record, payments)
    if not payments and _has_text(record.payment_reference):
        # Paid a part at a time from now on: Pending until it's all paid. (The old reference is in the audit log.)
        summary["paid"] = 0.0
        record.payment_reference = None
        record.settled_at = None
    if summary["balance"] <= 0:
        raise HTTPException(status_code=400, detail="This bill is already fully paid to the biller")
    if amount > summary["balance"] + 0.005:
        raise HTTPException(status_code=400, detail=f"The balance is only ₱{summary['balance']:,.2f}")
    reference = str(reference or "").strip().upper()[:120] or None
    channel = str(channel or "").strip().upper()[:32] or None
    payment = BillPayment(record_id=record.id, paid_on=paid_on or date.today(), amount=amount, reference=reference,
                          channel=channel, created_by_user_id=user_id)
    db.add(payment)
    balance = round(summary["balance"] - amount, 2)
    if balance <= 0:
        # Fully paid: processed now. End of day counts the payments themselves, not this.
        record.payment_reference = reference or f"PAID IN {len(payments) + 1} PARTS"
        if channel:
            record.payment_channel = channel
        record.settled_at = datetime.now()
    record.updated_at = datetime.now()
    db.add(record)
    await db.flush()
    return payments_summary(record, [*payments, payment])


def _settle_if_paid(record: BillRecord, payments: list[BillPayment]) -> bool:
    """A bill whose payments cover what the biller is owed is Processed with the last payment's reference and channel,
    e.g. after the balance rule changed. True when it changed. Not committed here."""
    if not payments or _has_text(record.payment_reference) or payments_summary(record, payments)["balance"] > 0:
        return False
    last = payments[-1]
    record.payment_reference = last.reference or f"PAID IN {len(payments)} PARTS"
    if last.channel:
        record.payment_channel = last.channel
    record.settled_at = last.paid_at or datetime.now()
    record.updated_at = datetime.now()
    return True


async def settle_fully_paid(db: AsyncSession, record_ids: Optional[list[int]] = None) -> int:
    """Mark Processed the Pending bills that are already fully paid to the biller. Not committed here."""
    query = select(BillPayment).order_by(BillPayment.paid_at, BillPayment.id)
    if record_ids is not None:
        query = query.where(BillPayment.record_id.in_(record_ids))
    by_record: dict[int, list[BillPayment]] = {}
    for payment in (await db.execute(query)).scalars().all():
        by_record.setdefault(payment.record_id, []).append(payment)
    if not by_record:
        return 0
    records = (await db.execute(select(BillRecord).where(BillRecord.id.in_(list(by_record))))).scalars().all()
    changed = 0
    for record in records:
        if _settle_if_paid(record, by_record[record.id]):
            db.add(record)
            changed += 1
    if changed:
        await db.flush()
    return changed


async def delete_bill_payment(db: AsyncSession, record: BillRecord, payment_id: int) -> dict:
    """Remove a payment entered by mistake; a bill that was fully paid by it is Pending again. Not committed here."""
    payments = await bill_payments(db, record.id)
    payment = next((p for p in payments if p.id == payment_id), None)
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    await db.delete(payment)
    rest = [p for p in payments if p.id != payment_id]
    if payments_summary(record, rest)["balance"] > 0 and _has_text(record.payment_reference):
        record.payment_reference = None
        record.settled_at = None
        record.updated_at = datetime.now()
        db.add(record)
    await db.flush()
    return payments_summary(record, rest)


async def double_payment_reminders(db: AsyncSession, *, account: str = "", phone: str = "") -> list[dict]:
    """
    Bills noted as paid twice to the biller ("DOUBLE PAYMENT ..." in the notes) for this account or CP number,
    so the cashier collects it back from the customer. The register leaves out the ones already paid back.
    """
    account = str(account or "").strip().upper()
    phone = "".join(ch for ch in str(phone or "") if ch.isdigit())
    who = []
    if account:
        who.append(BillRecord.account == account)
    if len(phone) == 11:
        who.append(BillRecord.cp_number == phone)
    if not who:
        return []
    flagged = (
        await db.execute(
            select(BillRecord)
            .where(or_(*who), func.upper(BillRecord.notes).like("%DOUBLE%"))
            .order_by(BillRecord.txn_datetime.desc())
            .limit(10)
        )
    ).scalars().all()
    reminders = []
    for bill in flagged:
        reminders.append({
            "reference": bill.reference,
            "biller": bill.biller,
            "account": bill.account,
            "customer_name": bill.customer_name,
            "cp_number": bill.cp_number,
            "txn_date": bill.txn_date.isoformat() if bill.txn_date else None,
            "bill_amt": round(float(bill.bill_amt or 0), 2),
            "payment_reference": bill.payment_reference,
            "notes": bill.notes,
        })
    return reminders


async def get_distinct_billers(db: AsyncSession) -> list[str]:
    records_result = await db.execute(select(BillRecord.biller).distinct().order_by(BillRecord.biller.asc()))
    record_billers = {row[0] for row in records_result.all() if row[0]}

    rules_result = await db.execute(select(BillerRule.biller).where(BillerRule.is_active == True))  # noqa: E712
    rule_billers = {row[0] for row in rules_result.all() if row[0]}
    return sorted(record_billers | rule_billers)


async def find_latest_by_account(db: AsyncSession, account: str) -> Optional[BillRecord]:
    stmt = (
        select(BillRecord)
        .where(BillRecord.account == account)
        .order_by(BillRecord.txn_datetime.desc(), BillRecord.id.desc())
        .limit(1)
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def get_customer_by_account(db: AsyncSession, account: str) -> Optional[Customer]:
    """Return the customer for this account (account is unique). Used to prefill form when user enters account."""
    stmt = select(Customer).where(Customer.account == account.strip())
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def list_customers(
    db: AsyncSession,
    *,
    biller: Optional[str] = None,
    query: Optional[str] = None,
    limit: int = 50,
) -> list[Customer]:
    """List known customer accounts, optionally filtered by biller and search term."""
    safe_limit = max(1, min(int(limit or 50), 200))
    stmt = select(Customer)

    if biller and biller.strip():
        stmt = stmt.where(func.upper(Customer.biller) == biller.strip().upper())

    if query and query.strip():
        like = f"%{query.strip()}%"
        stmt = stmt.where(
            or_(
                Customer.account.ilike(like),
                Customer.customer_name.ilike(like),
                Customer.phone.ilike(like),
            )
        )

    stmt = stmt.order_by(asc(Customer.customer_name), asc(Customer.account)).limit(safe_limit)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def upsert_customer_from_record(
    db: AsyncSession,
    *,
    account: str,
    biller: str,
    customer_name: str,
    phone: str,
    txn_date: Optional[date] = None,
) -> Customer:
    """Insert or update customer_accounts by account (unique). New accounts saved so next entry can auto-fill.

    Blank or placeholder values never replace saved details, and a payment older than the account's latest
    record only fills in details that are missing (so importing old files can't revert newer details).
    """
    account = account.strip()
    biller = (biller or "").strip()
    customer_name = (customer_name or "").strip()
    if _is_placeholder(customer_name):
        customer_name = ""
    phone = normalize_cp_number(phone)[:11]
    existing = await get_customer_by_account(db, account)
    if existing:
        is_older = False
        if txn_date is not None:
            newer = await db.execute(
                select(BillRecord.id).where(BillRecord.account == account, BillRecord.txn_date > txn_date).limit(1)
            )
            is_older = newer.scalar_one_or_none() is not None
        # A saved number that isn't a full mobile number (09 + 9 digits) counts as missing, so a fixed one replaces it.
        existing_phone = existing.phone or ""
        if _is_placeholder(existing_phone) or not re.fullmatch(r"09\d{9}", existing_phone):
            existing_phone = ""
        if is_older:
            existing.biller = existing.biller or biller
            existing.customer_name = existing.customer_name or customer_name
            existing.phone = existing_phone or phone
        else:
            existing.biller = biller or existing.biller
            existing.customer_name = customer_name or existing.customer_name
            existing.phone = phone or existing_phone
        existing.updated_at = datetime.utcnow()
        db.add(existing)
        await db.commit()
        await db.refresh(existing)
        return existing
    customer = Customer(
        account=account,
        biller=biller,
        customer_name=customer_name,
        phone=phone,
    )
    db.add(customer)
    await db.commit()
    await db.refresh(customer)
    return customer


async def reconciliation_summary(
    db: AsyncSession,
    for_date: date,
    *,
    cash_on_hand: Optional[float] = None,
) -> dict:
    """EOD summary with optional cash-on-hand variance check."""
    rows = (
        await db.execute(
            select(BillRecord).where(BillRecord.txn_date == for_date).order_by(BillRecord.id.asc())
        )
    ).scalars().all()
    system_maps = await _get_biller_system_charge_maps(db)

    collected = 0.0
    processed = 0.0
    record_count = 0
    processed_count = 0
    total_charges = 0.0
    for row in rows:
        row_total = round(float(row.total or 0), 2)
        collected += row_total
        total_charges += _record_total_charges(row, system_maps)
        record_count += 1
        if row.payment_reference is not None and str(row.payment_reference).strip() != "":
            processed += row_total
            processed_count += 1
    collected = round(collected, 2)
    processed = round(processed, 2)
    total_charges = round(total_charges, 2)

    pending = round(collected - processed, 2)
    if abs(processed - collected) < 0.01:
        flag = "match"
    elif processed > collected:
        flag = "short"
    else:
        flag = "pending"
    result = {
        "date": for_date.isoformat(),
        "collected": collected,
        "processed": processed,
        "pending": pending,
        "total_charges": total_charges,
        "record_count": record_count,
        "processed_count": processed_count,
        "flag": flag,
    }

    if cash_on_hand is not None:
        cash_value = round(float(cash_on_hand), 2)
        cash_variance = round(cash_value - collected, 2)
        if abs(cash_variance) < 0.01:
            cash_flag = "match"
        elif cash_variance < 0:
            cash_flag = "short"
        else:
            cash_flag = "over"
        result.update(
            {
                "cash_on_hand": cash_value,
                "cash_variance": cash_variance,
                "cash_flag": cash_flag,
            }
        )

    return result


async def reconciliation_by_user_summary(
    db: AsyncSession,
    for_date: date,
) -> dict:
    """Daily reconciliation grouped by processed_by_user_id."""
    rows = (
        await db.execute(
            select(BillRecord).where(BillRecord.txn_date == for_date).order_by(BillRecord.id.asc())
        )
    ).scalars().all()

    groups: dict[Optional[int], dict] = {}
    for row in rows:
        key = row.processed_by_user_id
        current = groups.setdefault(
            key,
            {
                "processed_by_user_id": key,
                "collected": 0.0,
                "processed": 0.0,
                "pending": 0.0,
                "record_count": 0,
                "processed_count": 0,
                "flag": "pending",
            },
        )
        row_total = round(float(row.total or 0), 2)
        current["collected"] += row_total
        current["record_count"] += 1
        if row.payment_reference is not None and str(row.payment_reference).strip() != "":
            current["processed"] += row_total
            current["processed_count"] += 1

    items = []
    totals = {
        "collected": 0.0,
        "processed": 0.0,
        "pending": 0.0,
        "record_count": 0,
        "processed_count": 0,
    }
    for item in groups.values():
        item["collected"] = round(float(item["collected"]), 2)
        item["processed"] = round(float(item["processed"]), 2)
        item["pending"] = round(item["collected"] - item["processed"], 2)
        if abs(item["processed"] - item["collected"]) < 0.01:
            item["flag"] = "match"
        elif item["processed"] > item["collected"]:
            item["flag"] = "short"
        else:
            item["flag"] = "pending"

        items.append(item)
        totals["collected"] += float(item["collected"])
        totals["processed"] += float(item["processed"])
        totals["pending"] += float(item["pending"])
        totals["record_count"] += int(item["record_count"])
        totals["processed_count"] += int(item["processed_count"])

    totals["collected"] = round(float(totals["collected"]), 2)
    totals["processed"] = round(float(totals["processed"]), 2)
    totals["pending"] = round(float(totals["pending"]), 2)

    items.sort(key=lambda x: (x["processed_by_user_id"] is None, x["processed_by_user_id"] or 0))
    return {
        "date": for_date.isoformat(),
        "items": items,
        "totals": totals,
    }


async def reconciliation_report_summary(
    db: AsyncSession,
    *,
    period: str,
    reference_date: date,
) -> dict:
    """
    Aggregate reconciliation metrics by period bucket:
    - daily: each day in reference month
    - monthly: each month in reference year
    - yearly: each year across all data
    """
    normalized = (period or "daily").strip().lower()
    if normalized not in {"daily", "monthly", "yearly"}:
        normalized = "daily"

    filters = []
    if normalized == "daily":
        month_start = reference_date.replace(day=1)
        if month_start.month == 12:
            month_end = date(month_start.year + 1, 1, 1)
        else:
            month_end = date(month_start.year, month_start.month + 1, 1)
        filters.extend([BillRecord.txn_date >= month_start, BillRecord.txn_date < month_end])
    elif normalized == "monthly":
        year_start = date(reference_date.year, 1, 1)
        year_end = date(reference_date.year + 1, 1, 1)
        filters.extend([BillRecord.txn_date >= year_start, BillRecord.txn_date < year_end])

    stmt = select(BillRecord).order_by(BillRecord.txn_date.asc(), BillRecord.id.asc())
    if filters:
        stmt = stmt.where(*filters)
    rows = (await db.execute(stmt)).scalars().all()
    system_maps = await _get_biller_system_charge_maps(db)

    def bucket_label(txn_date: date) -> str:
        if normalized == "daily":
            return txn_date.isoformat()
        if normalized == "monthly":
            return txn_date.strftime("%Y-%m")
        return txn_date.strftime("%Y")

    bucket_map: dict[str, dict] = {}
    for row in rows:
        label = bucket_label(row.txn_date)
        current = bucket_map.setdefault(
            label,
            {
                "period_label": label,
                "collected": 0.0,
                "processed": 0.0,
                "pending": 0.0,
                "total_charges": 0.0,
                "record_count": 0,
                "processed_count": 0,
                "flag": "pending",
            },
        )
        row_total = round(float(row.total or 0), 2)
        current["collected"] += row_total
        current["record_count"] += 1
        current["total_charges"] += _record_total_charges(row, system_maps)
        if row.payment_reference is not None and str(row.payment_reference).strip() != "":
            current["processed"] += row_total
            current["processed_count"] += 1

    for item in bucket_map.values():
        item["collected"] = round(float(item["collected"]), 2)
        item["processed"] = round(float(item["processed"]), 2)
        item["total_charges"] = round(float(item["total_charges"]), 2)
        item["pending"] = round(item["collected"] - item["processed"], 2)
        if abs(item["processed"] - item["collected"]) < 0.01:
            item["flag"] = "match"
        elif item["processed"] > item["collected"]:
            item["flag"] = "short"
        else:
            item["flag"] = "pending"

    items = []
    totals = {
        "collected": 0.0,
        "processed": 0.0,
        "pending": 0.0,
        "total_charges": 0.0,
        "record_count": 0,
        "processed_count": 0,
    }
    for item in sorted(bucket_map.values(), key=lambda x: x["period_label"]):
        items.append(item)
        totals["collected"] += float(item["collected"])
        totals["processed"] += float(item["processed"])
        totals["pending"] += float(item["pending"])
        totals["total_charges"] += float(item["total_charges"])
        totals["record_count"] += int(item["record_count"])
        totals["processed_count"] += int(item["processed_count"])

    totals["collected"] = round(float(totals["collected"]), 2)
    totals["processed"] = round(float(totals["processed"]), 2)
    totals["pending"] = round(float(totals["pending"]), 2)
    totals["total_charges"] = round(float(totals["total_charges"]), 2)

    return {
        "period": normalized,
        "reference_date": reference_date.isoformat(),
        "items": items,
        "totals": totals,
    }


MY_TRANSACTIONS_LIMIT = 500


async def my_transactions(db: AsyncSession, *, user_id: int, from_date: date, to_date: date) -> dict:
    """Records the given user entered in [from_date, to_date], newest first, with totals."""
    stmt = (
        select(BillRecord)
        .where(
            BillRecord.created_by_user_id == user_id,
            BillRecord.txn_date >= from_date,
            BillRecord.txn_date <= to_date,
        )
        .order_by(BillRecord.txn_datetime.desc(), BillRecord.id.desc())
    )
    records = (await db.execute(stmt)).scalars().all()
    items = [
        {
            "id": r.id,
            "txn_datetime": r.txn_datetime.isoformat() if r.txn_datetime else None,
            "account": r.account,
            "customer_name": r.customer_name,
            "biller": r.biller,
            "bill_amt": r.bill_amt,
            "total": r.total,
            "cash": r.cash,
            "change_amt": r.change_amt,
            "payment_method": "SHOP FUNDS" if r.personal == "shop" else r.payment_method,
            "reference": r.reference,
        }
        for r in records[:MY_TRANSACTIONS_LIMIT]
    ]
    return {
        "range": {"from": from_date.isoformat(), "to": to_date.isoformat()},
        "count": len(records),
        # Personal bills paid from shop funds weren't collected from anyone.
        "total": round(sum(float(r.total or 0) for r in records if r.personal != "shop"), 2),
        "cash": round(sum(float(r.cash or 0) for r in records), 2),
        "service_charges": round(sum(float(r.charge or 0) for r in records), 2),
        "items": items,
        "truncated": len(records) > MY_TRANSACTIONS_LIMIT,
    }


async def amount_review_report(
    db: AsyncSession,
    *,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    issue: Optional[str] = None,
) -> dict:
    """Imported records whose file amounts differ from the biller rules or don't add up."""
    stmt = select(BillRecord).where(BillRecord.amount_review.is_not(None))
    if from_date:
        stmt = stmt.where(BillRecord.txn_date >= from_date)
    if to_date:
        stmt = stmt.where(BillRecord.txn_date <= to_date)
    records = (await db.execute(stmt.order_by(BillRecord.txn_date.desc(), BillRecord.id.desc()))).scalars().all()

    counts = {key: 0 for key in AMOUNT_REVIEW_ISSUES}
    items = []
    charge_diff_total = 0.0
    late_diff_total = 0.0
    for record in records:
        try:
            review = json.loads(record.amount_review or "{}")
        except ValueError:
            continue
        issues = [i for i in review.get("issues", []) if i in AMOUNT_REVIEW_ISSUES]
        if not issues:
            continue
        for i in issues:
            counts[i] += 1
        if issue and issue not in issues:
            continue
        expected = review.get("expected", {})
        charge_diff = round(float(record.charge or 0) - float(expected.get("charge", record.charge) or 0), 2)
        late_diff = round(float(record.late_charge or 0) - float(expected.get("late_charge", record.late_charge) or 0), 2)
        total_diff = round(float(record.total or 0) - float(expected.get("total_from_parts", record.total) or 0), 2)
        if "CHARGE_DIFFERS_FROM_RULE" in issues:
            charge_diff_total += charge_diff
        if "LATE_CHARGE_DIFFERS_FROM_RULE" in issues:
            late_diff_total += late_diff
        items.append(
            {
                "id": record.id,
                "txn_date": record.txn_date.isoformat(),
                "account": record.account,
                "customer_name": record.customer_name,
                "biller": record.biller,
                "bill_amt": record.bill_amt,
                "late_charge": record.late_charge,
                "charge": record.charge,
                "total": record.total,
                "expected_late_charge": expected.get("late_charge"),
                "expected_charge": expected.get("charge"),
                "total_from_parts": expected.get("total_from_parts"),
                "charge_diff": charge_diff,
                "late_diff": late_diff,
                "total_diff": total_diff,
                "issues": issues,
            }
        )

    return {
        "issue_labels": AMOUNT_REVIEW_ISSUES,
        "counts": counts,
        "flagged_records": len(records),
        "items": items,
        "charge_diff_total": round(charge_diff_total, 2),
        "late_diff_total": round(late_diff_total, 2),
    }


INSIGHTS_TOP_BILLERS = 8
INSIGHTS_TOP_CUSTOMERS = 10
LAPSED_MIN_VISITS = 3
LAPSED_AFTER_DAYS = 45


def _insights_totals(rows: list) -> dict:
    count = len(rows)
    bill_total = round(sum(float(r.bill_amt or 0) for r in rows), 2)
    late_rows = [r for r in rows if r.due_date is not None and r.txn_date > r.due_date]
    with_due = sum(1 for r in rows if r.due_date is not None)
    return {
        "transactions": count,
        "bill_total": bill_total,
        "service_income": round(sum(float(r.charge or 0) for r in rows), 2),
        "late_charges": round(sum(float(r.late_charge or 0) for r in rows), 2),
        "customers": len({r.account for r in rows}),
        "avg_bill": round(bill_total / count, 2) if count else 0.0,
        "late_rate": round(len(late_rows) / with_due, 4) if with_due else 0.0,
    }


async def insights_summary(
    db: AsyncSession,
    *,
    from_date: date,
    to_date: date,
    biller: Optional[str] = None,
) -> dict:
    """Business insights for [from_date, to_date], compared with the equal-length period before it."""
    span_days = (to_date - from_date).days + 1
    prev_to = from_date - timedelta(days=1)
    prev_from = prev_to - timedelta(days=span_days - 1)

    columns = (
        BillRecord.txn_date,
        BillRecord.txn_datetime,
        BillRecord.biller,
        BillRecord.account,
        BillRecord.customer_name,
        BillRecord.bill_amt,
        BillRecord.charge,
        BillRecord.late_charge,
        BillRecord.due_date,
    )
    stmt = select(*columns).where(BillRecord.txn_date >= prev_from, BillRecord.txn_date <= to_date)
    if biller:
        stmt = stmt.where(func.upper(BillRecord.biller) == biller.strip().upper())
    all_rows = (await db.execute(stmt)).all()
    rows = [r for r in all_rows if r.txn_date >= from_date]
    prev_rows = [r for r in all_rows if r.txn_date < from_date]

    # Trend: by day for short ranges, by month otherwise.
    granularity = "day" if span_days <= 62 else "month"
    trend: dict[str, dict] = {}
    cursor = from_date
    while cursor <= to_date:
        key = cursor.isoformat() if granularity == "day" else cursor.strftime("%Y-%m")
        trend.setdefault(key, {"period": key, "transactions": 0, "bill_total": 0.0, "service_income": 0.0})
        cursor += timedelta(days=1)
    for r in rows:
        key = r.txn_date.isoformat() if granularity == "day" else r.txn_date.strftime("%Y-%m")
        bucket = trend[key]
        bucket["transactions"] += 1
        bucket["bill_total"] += float(r.bill_amt or 0)
        bucket["service_income"] += float(r.charge or 0)

    by_biller: dict[str, dict] = {}
    for r in rows:
        name = str(r.biller or "").strip().upper() or "(NONE)"
        item = by_biller.setdefault(
            name, {"biller": name, "transactions": 0, "bill_total": 0.0, "service_income": 0.0, "late": 0, "with_due": 0}
        )
        item["transactions"] += 1
        item["bill_total"] += float(r.bill_amt or 0)
        item["service_income"] += float(r.charge or 0)
        if r.due_date is not None:
            item["with_due"] += 1
            if r.txn_date > r.due_date:
                item["late"] += 1
    # By category (Electricity, Water, ...), from each biller's rule; billers without a rule count as OTHER.
    from app.biller_categories import guess_category

    rule_categories = {
        str(name or "").strip().upper(): category
        for name, category in (await db.execute(select(BillerRule.biller, BillerRule.category))).all()
    }
    by_category: dict[str, dict] = {}
    for item in by_biller.values():
        category = rule_categories.get(item["biller"]) or guess_category(item["biller"])
        bucket = by_category.setdefault(
            category, {"category": category, "transactions": 0, "bill_total": 0.0, "service_income": 0.0, "billers": []}
        )
        for key in ("transactions", "bill_total", "service_income"):
            bucket[key] += item[key]
        bucket["billers"].append(item["biller"])
    categories = sorted(by_category.values(), key=lambda x: x["transactions"], reverse=True)
    for item in categories:
        item["bill_total"] = round(item["bill_total"], 2)
        item["service_income"] = round(item["service_income"], 2)
        item["billers"].sort()

    billers = sorted(by_biller.values(), key=lambda x: x["transactions"], reverse=True)
    if len(billers) > INSIGHTS_TOP_BILLERS:
        rest = billers[INSIGHTS_TOP_BILLERS - 1 :]
        other = {"biller": "OTHER", "transactions": 0, "bill_total": 0.0, "service_income": 0.0, "late": 0, "with_due": 0}
        for item in rest:
            for key in ("transactions", "bill_total", "service_income", "late", "with_due"):
                other[key] += item[key]
        billers = billers[: INSIGHTS_TOP_BILLERS - 1] + [other]
    for item in billers:
        item["late_rate"] = round(item["late"] / item["with_due"], 4) if item["with_due"] else 0.0

    # Busy times: weekday (Mon=0) x hour; rows imported without a time sit at hour 0.
    heatmap = [[0] * 24 for _ in range(7)]
    timed = 0
    for r in rows:
        when = r.txn_datetime
        if when is None:
            continue
        if when.hour or when.minute or when.second:
            timed += 1
        heatmap[when.weekday()][when.hour] += 1

    # Day of month: averaged over how often each day occurs in the range (29th-31st are rarer).
    dom_counts = [0] * 32
    dom_billers: list[dict[str, int]] = [{} for _ in range(32)]
    for r in rows:
        day = r.txn_date.day
        dom_counts[day] += 1
        name = str(r.biller or "").strip().upper() or "(NONE)"
        dom_billers[day][name] = dom_billers[day].get(name, 0) + 1
    dom_occurrences = [0] * 32
    cursor = from_date
    while cursor <= to_date:
        dom_occurrences[cursor.day] += 1
        cursor += timedelta(days=1)
    day_of_month = []
    for day in range(1, 32):
        top_biller = max(dom_billers[day].items(), key=lambda kv: kv[1]) if dom_billers[day] else (None, 0)
        day_of_month.append(
            {
                "day": day,
                "transactions": dom_counts[day],
                "occurrences": dom_occurrences[day],
                "avg": round(dom_counts[day] / dom_occurrences[day], 2) if dom_occurrences[day] else 0.0,
                "top_biller": top_biller[0],
                "top_biller_transactions": top_biller[1],
            }
        )

    by_customer: dict[str, dict] = {}
    for r in rows:
        item = by_customer.setdefault(
            r.account,
            {"account": r.account, "name": r.customer_name, "billers": set(), "visits": 0, "bill_total": 0.0, "last_visit": r.txn_date},
        )
        item["visits"] += 1
        item["bill_total"] += float(r.bill_amt or 0)
        item["billers"].add(str(r.biller or "").strip().upper())
        if r.txn_date >= item["last_visit"]:
            item["last_visit"] = r.txn_date
            item["name"] = r.customer_name

    def _customer_out(item: dict) -> dict:
        return {
            "account": item["account"],
            "name": item["name"],
            "billers": sorted(item["billers"]),
            "visits": item["visits"],
            "bill_total": round(item["bill_total"], 2),
            "last_visit": item["last_visit"].isoformat(),
            "days_since": (to_date - item["last_visit"]).days,
        }

    customers = list(by_customer.values())
    top_customers = sorted(customers, key=lambda x: (x["visits"], x["bill_total"]), reverse=True)[:INSIGHTS_TOP_CUSTOMERS]
    lapsed = sorted(
        (c for c in customers if c["visits"] >= LAPSED_MIN_VISITS and (to_date - c["last_visit"]).days > LAPSED_AFTER_DAYS),
        key=lambda x: x["visits"],
        reverse=True,
    )
    repeat = sum(1 for c in customers if c["visits"] > 1)

    for bucket in trend.values():
        bucket["bill_total"] = round(bucket["bill_total"], 2)
        bucket["service_income"] = round(bucket["service_income"], 2)
    for item in billers:
        item["bill_total"] = round(item["bill_total"], 2)
        item["service_income"] = round(item["service_income"], 2)

    # Register sales (services, loads, GCash/Maya fees) when the register is on; not for a single biller.
    register = None
    from pos import pos_enabled

    if pos_enabled() and not biller:
        from pos.controllers.insights_controller import register_insights

        register = await register_insights(db, from_date, to_date, prev_from, prev_to, granularity)

    return {
        "register": register,
        "range": {"from": from_date.isoformat(), "to": to_date.isoformat(), "biller": biller or None},
        "previous_range": {"from": prev_from.isoformat(), "to": prev_to.isoformat()},
        "totals": _insights_totals(rows),
        "previous_totals": _insights_totals(prev_rows),
        "granularity": granularity,
        "trend": list(trend.values()),
        "billers": billers,
        "categories": categories,
        "heatmap": heatmap,
        "has_times": timed > 0,
        "day_of_month": day_of_month,
        "customers": {
            "total": len(customers),
            "repeat": repeat,
            "repeat_rate": round(repeat / len(customers), 4) if customers else 0.0,
            "top": [_customer_out(c) for c in top_customers],
            "lapsed": [_customer_out(c) for c in lapsed[:INSIGHTS_TOP_CUSTOMERS]],
            "lapsed_total": len(lapsed),
            "lapsed_rule": {"min_visits": LAPSED_MIN_VISITS, "after_days": LAPSED_AFTER_DAYS},
        },
    }


def _build_record_filters(
    *,
    biller: Optional[str],
    from_date: Optional[date],
    to_date: Optional[date],
    due_status: Optional[str],
    due_from: Optional[date] = None,
    due_to: Optional[date] = None,
    status: Optional[str] = None,
    apply_default_month_when_empty: bool = False,
) -> list:
    filters = []
    today = date.today()

    if apply_default_month_when_empty and not any([biller, from_date, to_date, due_status, due_from, due_to, status]):
        month_start = today.replace(day=1)
        filters.append(func.date(BillRecord.txn_datetime) >= month_start)
        filters.append(func.date(BillRecord.txn_datetime) <= today)

    if biller:
        filters.append(BillRecord.biller == biller)
    if from_date:
        filters.append(func.date(BillRecord.txn_datetime) >= from_date)
    if to_date:
        filters.append(func.date(BillRecord.txn_datetime) <= to_date)

    if due_status == "overdue":
        filters.append(BillRecord.due_date.is_not(None))
        filters.append(BillRecord.due_date < today)
    elif due_status == "due_today":
        filters.append(BillRecord.due_date == today)
    elif due_status == "upcoming":
        filters.append(BillRecord.due_date.is_not(None))
        filters.append(BillRecord.due_date > today)
    elif due_status == "urgent":
        window_end = today + timedelta(days=3)
        filters.append(BillRecord.due_date.is_not(None))
        filters.append(BillRecord.due_date <= window_end)
    elif due_status == "no_due_date":
        filters.append(BillRecord.due_date.is_(None))

    if due_from:
        filters.append(BillRecord.due_date >= due_from)
    if due_to:
        filters.append(BillRecord.due_date <= due_to)

    # Pending: not paid to the biller yet (no payment reference); processed: it has one.
    has_reference = and_(BillRecord.payment_reference.is_not(None), func.trim(BillRecord.payment_reference) != "")
    if status == "pending":
        filters.append(~has_reference)
    elif status == "processed":
        filters.append(has_reference)

    return filters


async def records_kpi_summary(
    db: AsyncSession,
    *,
    biller: Optional[str],
    from_date: Optional[date],
    to_date: Optional[date],
    due_status: Optional[str],
    due_from: Optional[date] = None,
    due_to: Optional[date] = None,
    status: Optional[str] = None,
) -> dict:
    filters = _build_record_filters(
        biller=biller,
        from_date=from_date,
        to_date=to_date,
        due_status=due_status,
        due_from=due_from,
        due_to=due_to,
        status=status,
        apply_default_month_when_empty=True,
    )
    stmt = select(BillRecord.id, BillRecord.payment_reference, BillRecord.due_date)
    if filters:
        stmt = stmt.where(*filters)
    rows = (await db.execute(stmt)).all()

    visible = len(rows)
    processed = 0
    pending = 0
    urgent = 0
    urgent_until = date.today() + timedelta(days=3)
    for _, payment_reference, due_date in rows:
        is_processed = payment_reference is not None and str(payment_reference).strip() != ""
        if is_processed:
            processed += 1
        else:
            pending += 1
            if due_date is not None and due_date <= urgent_until:
                urgent += 1

    return {
        "visible_records": visible,
        "processed_records": processed,
        "pending_records": pending,
        "urgent_records": urgent,
        "default_scope": not any([biller, from_date, to_date, due_status, due_from, due_to, status]),
    }


# Columns the Bills records table (and its Print and Payment Sheet) can be sorted by.
RECORD_SORT_COLUMNS = {
    "txn_datetime": BillRecord.txn_datetime,
    "txn_date": BillRecord.txn_date,
    "account": BillRecord.account,
    "biller": BillRecord.biller,
    "customer_name": BillRecord.customer_name,
    "cp_number": BillRecord.cp_number,
    "bill_amt": BillRecord.bill_amt,
    "charge": BillRecord.charge,
    "total": BillRecord.total,
    "cash": BillRecord.cash,
    "change_amt": BillRecord.change_amt,
    "due_date": BillRecord.due_date,
    "reference": BillRecord.reference,
    "confirmation_reference": BillRecord.confirmation_reference,
    "payment_reference": BillRecord.payment_reference,
    "payment_method": BillRecord.payment_method,
    "payment_channel": BillRecord.payment_channel,
    "processed_by_user_id": BillRecord.processed_by_user_id,
    "id": BillRecord.id,
}


def _record_order(order_column: Optional[str], order_dir: Optional[str]) -> list:
    """ORDER BY for a table column; bills without a due date go last when sorting by due date."""
    column = RECORD_SORT_COLUMNS.get(order_column or "", BillRecord.txn_datetime)
    direction = desc if order_dir == "desc" else asc
    if column is BillRecord.due_date:
        return [BillRecord.due_date.is_(None), direction(column)]
    return [direction(column)]


async def datatable_query(
    db: AsyncSession,
    *,
    draw: int,
    start: int,
    length: int,
    search: str,
    order_column: str,
    order_dir: str,
    biller: Optional[str],
    from_date: Optional[date],
    to_date: Optional[date],
    due_status: Optional[str],
    due_from: Optional[date] = None,
    due_to: Optional[date] = None,
    status: Optional[str] = None,
) -> dict:
    base_filters = _build_record_filters(
        biller=biller,
        from_date=from_date,
        to_date=to_date,
        due_status=due_status,
        due_from=due_from,
        due_to=due_to,
        status=status,
        apply_default_month_when_empty=False,
    )

    total_stmt = select(func.count()).select_from(BillRecord)
    total_count = (await db.execute(total_stmt)).scalar_one()

    filtered_filters = list(base_filters)
    if search:
        filtered_filters.append(_records_search(search))

    totals = await _records_totals(db, filtered_filters)
    filtered_count = totals["count"]

    sort = _record_order(order_column, order_dir)

    data_stmt = select(BillRecord)
    if filtered_filters:
        data_stmt = data_stmt.where(*filtered_filters)

    data_stmt = data_stmt.order_by(*sort, BillRecord.id.desc()).offset(start).limit(length)
    rows = (await db.execute(data_stmt)).scalars().all()
    paid_parts = await paid_to_biller(db, [r.id for r in rows])

    data = [
        {
            "id": r.id,
            "txn_datetime": r.txn_datetime.isoformat(timespec="seconds") if r.txn_datetime else "",
            "txn_date": r.txn_date.isoformat(),
            "account": r.account,
            "biller": r.biller,
            "customer_name": r.customer_name,
            "cp_number": r.cp_number,
            "bill_amt": r.bill_amt,
            "late_charge": r.late_charge,
            # Backward-compat payload for older clients expecting amt2.
            "amt2": r.late_charge,
            "charge": r.charge,
            "total": r.total,
            "cash": r.cash,
            "change_amt": r.change_amt,
            "due_date": r.due_date.isoformat() if r.due_date else "",
            "notes": r.notes or "",
            "reference": r.reference or "",
            "confirmation_reference": r.confirmation_reference or "",
            "payment_reference": r.payment_reference or "",
            "payment_method": r.payment_method or "",
            "payment_channel": r.payment_channel or "",
            "processed_by_user_id": r.processed_by_user_id,
            # Paid to the biller a part at a time: how much so far (None when not paid in parts).
            "paid_to_biller": paid_parts.get(r.id),
            "biller_due": biller_due(r),
            "processed_at": (
                r.updated_at.isoformat(timespec="seconds")
                if (r.payment_reference is not None and str(r.payment_reference).strip() != "" and r.updated_at)
                else ""
            ),
        }
        for r in rows
    ]

    return {
        "draw": draw,
        "recordsTotal": total_count,
        "recordsFiltered": filtered_count,
        "data": data,
        "totals": totals,
    }


def _records_search(search: str):
    like = f"%{search}%"
    return or_(
        BillRecord.account.ilike(like),
        BillRecord.biller.ilike(like),
        BillRecord.customer_name.ilike(like),
        BillRecord.cp_number.ilike(like),
        BillRecord.reference.ilike(like),
    )


async def _records_totals(db: AsyncSession, filters: list) -> dict:
    """Count and amounts of all the records matching the filters (every page, not just the one shown)."""
    stmt = select(
        func.count(),
        func.coalesce(func.sum(BillRecord.bill_amt), 0),
        func.coalesce(func.sum(BillRecord.late_charge), 0),
        func.coalesce(func.sum(BillRecord.charge), 0),
        func.coalesce(func.sum(BillRecord.total), 0),
    ).select_from(BillRecord)
    if filters:
        stmt = stmt.where(*filters)
    count, bill_amt, late, charge, total = (await db.execute(stmt)).one()
    return {
        "count": int(count or 0),
        "bill_amt": round(float(bill_amt), 2),
        "late_charge": round(float(late), 2),
        "charge": round(float(charge), 2),
        "total": round(float(total), 2),
    }


PRINT_LIMIT = 3000


async def records_for_print(
    db: AsyncSession,
    *,
    search: str = "",
    biller: Optional[str] = None,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    due_status: Optional[str] = None,
    due_from: Optional[date] = None,
    due_to: Optional[date] = None,
    status: Optional[str] = None,
    sort: Optional[str] = None,
    sort_dir: Optional[str] = None,
) -> tuple[list[BillRecord], dict]:
    """
    The records the Bills records table shows with these filters and search, with totals: in the table's sort
    when given (`sort` is a column name, `sort_dir` asc or desc), otherwise oldest first.
    """
    filters = _build_record_filters(
        biller=biller, from_date=from_date, to_date=to_date, due_status=due_status,
        due_from=due_from, due_to=due_to, status=status,
    )
    if search:
        filters.append(_records_search(search))
    totals = await _records_totals(db, filters)
    stmt = select(BillRecord)
    if filters:
        stmt = stmt.where(*filters)
    order = _record_order(sort, sort_dir) if sort in RECORD_SORT_COLUMNS else [BillRecord.txn_datetime.asc()]
    stmt = stmt.order_by(*order, BillRecord.id.asc()).limit(PRINT_LIMIT)
    rows = list((await db.execute(stmt)).scalars().all())
    return rows, totals


IMPORT_SKIP_DETAIL_LIMIT = 50


class NoActiveBillerRulesError(Exception):
    """Raised when a CSV import is attempted before any active biller rules exist."""


class ImportFormatError(Exception):
    """Raised when an import file's header row is missing required columns."""


IMPORT_REQUIRED_COLUMNS = {
    "DATE (or DATE/TIME)": ("DATE", "DATE/TIME", "txn_date", "txn_datetime"),
    "ACCOUNT": ("ACCOUNT",),
    "BILLER": ("BILLER",),
    "NAME": ("NAME", "customer_name"),
}


def _check_import_headers(fieldnames) -> list[str]:
    """Raise ImportFormatError when required columns are missing; return warnings about unusable headers."""
    headers = list(fieldnames or [])
    keys = {_header_key(h) for h in headers}
    unnamed = [str(i) for i, h in enumerate(headers, start=1) if not _header_key(h) or _is_placeholder(h)]
    missing = [
        label for label, aliases in IMPORT_REQUIRED_COLUMNS.items() if not any(_header_key(a) in keys for a in aliases)
    ]
    if missing:
        message = f"Missing columns: {', '.join(missing)}."
        if unnamed:
            message += f" Column(s) {', '.join(unnamed)} have no proper header name."
        raise ImportFormatError(message)
    if unnamed:
        return [f"Column(s) {', '.join(unnamed)} have no proper header name and were ignored."]
    return []


async def import_csv_records(
    db: AsyncSession,
    file_bytes: bytes,
    *,
    processed_by_user_id: Optional[int] = None,
    source_filename: Optional[str] = None,
) -> dict:
    text = file_bytes.decode("utf-8-sig", errors="ignore")
    reader = csv.DictReader(io.StringIO(text))
    warnings = _check_import_headers(reader.fieldnames)
    charge_map, late_map = await _get_biller_rule_maps(db)
    if not charge_map:
        raise NoActiveBillerRulesError()
    import_batch_id = f"IMP-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:8].upper()}"
    raw_logged = 0

    created = 0
    skipped = 0
    duplicates = 0
    flagged = 0
    skipped_rows: list[dict] = []
    flagged_rows: list[dict] = []

    for row_number, row in enumerate(reader, start=2):
        raw_row = {str(k or ""): str(v or "") for k, v in row.items()}

        def _log_raw(status: str, note: Optional[str] = None) -> None:
            nonlocal raw_logged
            db.add(
                BillRecordImportRaw(
                    import_batch_id=import_batch_id,
                    row_number=row_number,
                    source_filename=(source_filename or "").strip() or None,
                    imported_by_user_id=processed_by_user_id,
                    ingest_status=status,
                    ingest_note=(note or "").strip() or None,
                    raw_row_json=json.dumps(raw_row, ensure_ascii=True, sort_keys=True),
                )
            )
            raw_logged += 1
            if status != "CREATED" and len(skipped_rows) < IMPORT_SKIP_DETAIL_LIMIT:
                skipped_rows.append(
                    {
                        "row": row_number,
                        "status": status,
                        "reason": note or "",
                        "biller": str(row.get("BILLER") or row.get("biller") or "").strip(),
                        "account": str(row.get("ACCOUNT") or row.get("account") or "").strip(),
                    }
                )

        date_raw = _csv_cell(row, "DATE", "txn_date", "TXN_DATE")
        txn_date = _parse_date(date_raw)
        if txn_date is None:
            dt_probe = _parse_datetime(_csv_cell(row, "DATE/TIME", "txn_datetime", "TXN_DATETIME"))
            if dt_probe is not None:
                txn_date = dt_probe.date()
        if txn_date is None:
            _log_raw("SKIPPED", "INVALID_OR_MISSING_DATE")
            skipped += 1
            continue

        dt_raw = _csv_cell(row, "DATE/TIME", "txn_datetime", "TXN_DATETIME")
        # DATE may itself carry a time (e.g. "1/2/2026 9:14:12") when there is no DATE/TIME column.
        txn_datetime = (
            _parse_datetime(dt_raw)
            or _parse_datetime(date_raw)
            or datetime.combine(txn_date, datetime.min.time())
        )

        notes_raw = _csv_cell(row, "NOTES", "notes")
        ref_raw = _csv_cell(row, "REFERENCE", "reference")
        pay_ref = _csv_cell(row, "payment_reference", "PAYMENT_REFERENCE", "PAYMENT REFERENCE")
        conf_ref = _csv_cell(row, "confirmation_reference", "CONFIRMATION_REFERENCE", "CONFIRMATION REFERENCE")
        pay_method = _csv_cell(row, "payment_method", "PAYMENT_METHOD", "PAYMENT METHOD")
        # Import compatibility: if processed biller ref is not explicitly provided,
        # fall back to REFERENCE from source CSV.
        resolved_payment_reference = pay_ref or ref_raw

        payload = {
            "txn_datetime": txn_datetime,
            "txn_date": txn_date,
            "account": _csv_cell(row, "ACCOUNT", "account"),
            "biller": _csv_cell(row, "BILLER", "biller"),
            "customer_name": _csv_cell(row, "NAME", "customer_name", "CUSTOMER_NAME"),
            "cp_number": _csv_cell(row, "NUMBER", "CP NUM", "cp_number", "CP_NUMBER"),
            "bill_amt": _parse_float(_csv_cell(row, "AMT", "BILL AMT", "bill_amt", "BILL_AMT")),
            "cash": _parse_float(_csv_cell(row, "CASH", "cash")),
            "due_date": _parse_date(_csv_cell(row, "DUE DATE", "due_date", "DUE_DATE")),
            "notes": notes_raw or None,
            "reference": ref_raw or None,
            "confirmation_reference": conf_ref or None,
            "payment_reference": resolved_payment_reference or None,
            "payment_method": pay_method or None,
            "payment_channel": _csv_cell(row, "payment_channel", "PAYMENT_CHANNEL", "PAYMENT CHANNEL") or None,
        }
        payload = _normalize_text_fields(payload)

        if not payload["account"] or not payload["customer_name"]:
            _log_raw("SKIPPED", "MISSING_ACCOUNT_OR_CUSTOMER_NAME")
            skipped += 1
            continue

        if _normalized_biller_key(payload.get("biller", "")) not in charge_map:
            _log_raw("SKIPPED", "BILLER_NOT_IN_ACTIVE_RULES")
            skipped += 1
            continue

        # Keep the file's own amounts (what was actually collected); blanks fall back to the biller rules.
        file_amounts = {}
        for key, aliases in (
            ("late_charge", ("LATE_CHARGE", "LATE CHARGE", "AMT2")),
            ("charge", ("CHARGE", "SERVICE CHARGE")),
            ("total", ("TOTAL",)),
            ("change_amt", ("CHANGE", "CHANGE_AMT")),
        ):
            cell = _csv_cell(row, *aliases)
            file_amounts[key] = _parse_float(cell) if cell else None
        payload, amount_review = _apply_file_amounts(payload, file_amounts, charge_map, late_map)

        amount = _normalized_amount(payload)
        is_duplicate = await _is_duplicate_record(
            db,
            txn_date=payload["txn_date"],
            account=payload["account"],
            biller=payload["biller"],
            amount=amount,
        )
        if is_duplicate:
            _log_raw("DUPLICATE", "MATCHING_DATE_ACCOUNT_BILLER_AMOUNT")
            duplicates += 1
            continue

        if not payload.get("reference"):
            payload["reference"] = await _generate_reference(db, payload["txn_date"])

        # Import defaults for initial processing state.
        payload["payment_method"] = "CASH"
        payload["payment_channel"] = "CASH"
        if not payload.get("payment_reference"):
            payload["payment_reference"] = payload["reference"]
        if not payload.get("confirmation_reference"):
            payload["confirmation_reference"] = payload["reference"]
        payload["processed_by_user_id"] = processed_by_user_id
        payload["created_by_user_id"] = processed_by_user_id
        payload["amount_review"] = json.dumps(amount_review) if amount_review else None
        payload = _normalize_text_fields(payload)

        db.add(BillRecord(**payload))
        _log_raw("CREATED", payload.get("reference"))
        created += 1
        if amount_review:
            flagged += 1
            if len(flagged_rows) < IMPORT_SKIP_DETAIL_LIMIT:
                flagged_rows.append(
                    {
                        "row": row_number,
                        "biller": payload["biller"],
                        "account": payload["account"],
                        "issues": amount_review["issues"],
                    }
                )
        # Keep customer_accounts in sync so lookup can prefill for this account
        await upsert_customer_from_record(
            db,
            account=payload["account"],
            biller=payload["biller"],
            customer_name=payload["customer_name"],
            phone=payload.get("cp_number", ""),
            txn_date=payload["txn_date"],
        )

    await db.commit()
    return {
        "created": created,
        "skipped": skipped,
        "duplicates": duplicates,
        "import_batch_id": import_batch_id,
        "raw_logged": raw_logged,
        "skipped_rows": skipped_rows,
        "flagged": flagged,
        "flagged_rows": flagged_rows,
        "warnings": warnings,
    }
