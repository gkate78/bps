import csv
import io
import re
from datetime import date, datetime
from app import clock
from typing import Literal, Optional
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app import branding
from app.branding import set_owner, set_shop_name
from app.static_version import add_version_filter
from app.auth import (
    get_current_user_optional,
    hash_pin,
    is_business_owner,
    normalize_phone,
    require_data_entry_access,
    require_owner_or_admin,
    validate_business_email,
    validate_phone,
    validate_pin_policy,
)
from app.controllers.bill_controller import BUILT_IN_CHANNELS, list_payment_channels, payment_channel_codes
from app.controllers.bill_controller import (
    check_part_payment,
    statement_left,
    add_bill_payment,
    settle_fully_paid,
    bill_payments,
    delete_bill_payment,
    payments_summary,
    get_biller_account_digits,
    create_record,
    datatable_query,
    records_for_print,
    delete_record,
    find_latest_by_account,
    get_biller_charges,
    get_biller_late_charges,
    get_customer_by_account,
    list_customers,
    get_distinct_billers,
    get_record,
    import_csv_records,
    insights_summary,
    amount_review_report,
    check_account_for_biller,
    get_biller_account_formats,
    normalize_account_format,
    my_transactions,
    normalize_cp_number,
    ImportFormatError,
    NoActiveBillerRulesError,
    reconciliation_report_summary,
    records_kpi_summary,
    update_record,
    upsert_customer_from_record,
)
from app.database import get_db
from app.models import BillerRule, BillRecord, BusinessProfile, RecordAuditLog, UserAccount
from app.biller_categories import CATEGORIES as BILLER_CATEGORIES, guess_category, normalize_category
from app.controllers import smwd_controller as smwd
from app.controllers.bill_controller import _stamp_settled as stamp_settled
from app.rights import RIGHTS as REGISTER_RIGHTS
from app.rights import parse as parse_rights
from app.services import get_confirmation_service
from app.services.confirmation_service import comms_enabled

router = APIRouter(tags=["bills"])
templates = Jinja2Templates(directory="app/templates")
add_version_filter(templates)
branding.install(templates)
CUSTOMER_PAYMENT_METHODS = {"CASH", "GCASH", "MAYA", "BDO", "BPI"}
PROCESSING_PAYMENT_METHODS = {"CASH", "GCASH", "MAYA", "BAYAD", "BPI_CC", "BPI"}

DATABASE_VIEW_TABLES: dict[str, str] = {
    "bill_records": "Bill Records",
    "bill_record_import_raw": "Bill Record Import Raw",
    "customer_accounts": "Customer Accounts",
    "biller_rules": "Biller Rules",
    "record_audit_logs": "Record Audit Logs",
    "user_accounts": "User Accounts",
    "business_profiles": "Business Profiles",
    "auth_event_logs": "Auth Event Logs",
}

DATABASE_BILL_RECORDS_PRIORITY_COLUMNS = [
    "id",
    "txn_datetime",
    "updated_at",
    "payment_method",
    "confirmation_reference",
    "payment_channel",
    "payment_reference",
    "processed_by_user_id",
]

RECEIPT_FIELD_KEYS = (
    "reference",
    "txn_datetime",
    "account",
    "biller",
    "customer_name",
    "bill_amt",
    "late_charge",
    "charge",
    "total",
    "cash",
    "change_amt",
)


def _normalize_text(value: str) -> str:
    return value.strip().upper()


def _normalize_business_email(value: str) -> Optional[str]:
    s = (value or "").strip()
    return s or None


def _is_valid_cp_number(value: Optional[str]) -> bool:
    if value is None:
        return True
    cleaned = str(value).strip()
    if cleaned == "":
        return True
    return cleaned.isdigit() and len(cleaned) == 11


def _posting_eta_for_channel(payment_channel: Optional[str]) -> str:
    channel = str(payment_channel or "").strip().upper()
    if channel == "ONLINE":
        return "WITHIN 24 HOURS"
    return "WITHIN 1-2 BUSINESS DAYS"


def _normalize_payment_method_input(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    normalized = str(value).strip().upper().replace("-", "_")
    if normalized == "":
        return None
    if normalized in {"BPICC", "BPI CREDIT CARD"}:
        return "BPI_CC"
    return normalized


def _validate_payment_method(value: Optional[str], allowed: set[str]) -> Optional[str]:
    normalized = _normalize_payment_method_input(value)
    if normalized is None:
        return None
    if normalized not in allowed:
        raise HTTPException(status_code=400, detail="Unsupported payment method.")
    return normalized


def _build_confirmation_message(
    *,
    customer_name: str,
    biller: str,
    total: float,
    reference: str,
    payment_channel: Optional[str],
    posting_eta: str,
) -> str:
    return (
        f"BPAY CONFIRMATION: HI {customer_name}, YOUR PAYMENT FOR {biller} "
        f"AMOUNTING TO PHP {total:,.2f} WAS RECEIVED. REF: {reference}. "
        f"ROUTE: {payment_channel or 'BRANCH_MANUAL'}. POSTING ETA: {posting_eta}."
    )


class RecordCreate(BaseModel):
    txn_datetime: Optional[datetime] = None
    txn_date: Optional[date] = None
    account: str = Field(min_length=1, max_length=64)
    biller: str = Field(min_length=1, max_length=120)
    customer_name: str = Field(min_length=1, max_length=160)
    cp_number: str = Field(default="", max_length=11)
    bill_amt: float = 0
    late_charge: float = 0
    charge: float = 0
    total: float = 0
    cash: float = 0
    change_amt: float = 0
    due_date: Optional[date] = None
    notes: Optional[str] = None
    reference: Optional[str] = None
    confirmation_reference: Optional[str] = None
    payment_reference: Optional[str] = None
    payment_method: Optional[str] = None
    payment_channel: Optional[str] = None
    # Admin only: own bill without a service charge; "shop" = paid from shop funds.
    personal: Optional[Literal["paid", "shop"]] = None
    # The late charge printed on an overdue bill, typed by the cashier; replaces the biller rule's.
    late_charge_typed: Optional[float] = Field(default=None, ge=0)
    # Part payment: the whole statement amount when only bill_amt of it is paid now.
    statement_amt: Optional[float] = Field(default=None, ge=0)


class RecordUpdate(BaseModel):
    txn_datetime: Optional[datetime] = None
    txn_date: Optional[date] = None
    account: Optional[str] = Field(default=None, min_length=1, max_length=64)
    biller: Optional[str] = Field(default=None, min_length=1, max_length=120)
    customer_name: Optional[str] = Field(default=None, min_length=1, max_length=160)
    cp_number: Optional[str] = Field(default=None, max_length=11)
    bill_amt: Optional[float] = None
    late_charge: Optional[float] = None
    charge: Optional[float] = None
    total: Optional[float] = None
    cash: Optional[float] = None
    change_amt: Optional[float] = None
    due_date: Optional[date] = None
    notes: Optional[str] = None
    reference: Optional[str] = None
    confirmation_reference: Optional[str] = None
    payment_reference: Optional[str] = None
    payment_method: Optional[str] = None
    payment_channel: Optional[str] = None
    # Part payment: the whole statement amount (bill_amt is the part paid); 0 or null = not a part payment.
    statement_amt: Optional[float] = Field(default=None, ge=0)
    # The owner's own bill (no service or late charge): "paid", "shop" (from shop funds) or "" (a customer's).
    personal: Optional[Literal["paid", "shop", ""]] = None


class RecordResponse(RecordCreate):
    id: int
    # When it was paid to the biller and what left the shop for it (for Correct payment to biller, BPS-335).
    settled_at: Optional[datetime] = None
    biller_payout: Optional[float] = None

    model_config = {"from_attributes": True}


class QuickBillerRuleCreate(BaseModel):
    biller: str = Field(min_length=1, max_length=120)
    service_charge: float = Field(default=0, ge=0)
    late_charge: float = Field(default=0, ge=0)
    account_digits: Optional[int] = Field(default=None, gt=0)
    account_format: str = Field(default="NUMERIC", max_length=32)


class AdminUserCreate(BaseModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    phone: str = Field(min_length=11, max_length=11)
    pin: str = Field(min_length=4, max_length=4)
    role: str = Field(min_length=1, max_length=20)


async def _get_profile_for_admin(db: AsyncSession, admin_user_id: int) -> Optional[BusinessProfile]:
    result = await db.execute(select(BusinessProfile).where(BusinessProfile.admin_user_id == admin_user_id))
    return result.scalar_one_or_none()


async def _list_biller_rules(db: AsyncSession) -> list[BillerRule]:
    result = await db.execute(select(BillerRule).order_by(BillerRule.biller.asc(), BillerRule.id.asc()))
    return result.scalars().all()


async def _required_account_digits_for_biller(db: AsyncSession, biller: str) -> Optional[int]:
    cleaned_biller = str(biller or "").strip().upper()
    if not cleaned_biller:
        return None
    result = await db.execute(
        select(BillerRule.account_digits)
        .where(BillerRule.biller == cleaned_biller)
        .where(BillerRule.is_active == True)  # noqa: E712
        .limit(1)
    )
    value = result.scalar_one_or_none()
    if value is None:
        return None
    digits = int(value)
    return digits if digits > 0 else None


async def _get_receipt_business_profile(
    db: AsyncSession, current_user: Optional[UserAccount]
) -> Optional[BusinessProfile]:
    if current_user and (
        current_user.role == "admin" or await is_business_owner(db, current_user.id)
    ):
        profile = await _get_profile_for_admin(db, current_user.id)
        if profile:
            return profile

    result = await db.execute(select(BusinessProfile).order_by(BusinessProfile.id.asc()).limit(1))
    return result.scalar_one_or_none()


def _visible_receipt_fields(raw: Optional[str]) -> set[str]:
    if not raw:
        return set(RECEIPT_FIELD_KEYS)
    selected = {part.strip() for part in raw.split(",") if part.strip()}
    if "amt2" in selected:
        selected.remove("amt2")
        selected.add("late_charge")
    return {key for key in RECEIPT_FIELD_KEYS if key in selected}


def _serialize_visible_fields(selected: list[str]) -> str:
    selected_set = set(selected or [])
    ordered = [key for key in RECEIPT_FIELD_KEYS if key in selected_set]
    if not ordered:
        ordered = list(RECEIPT_FIELD_KEYS)
    return ",".join(ordered)


MAX_RECEIPT_COPIES = 3
MAX_BILL_CHARGE_EXTRA = 100  # pesos; more is surely a typo (BPS-343)


def receipt_copies(profile: Optional[BusinessProfile]) -> int:
    """Copies of each bill's receipt to print, as set in Admin Settings (2 until set)."""
    value = profile.receipt_copies if profile and profile.receipt_copies else 2
    return min(max(int(value), 1), MAX_RECEIPT_COPIES)


def _build_receipt_settings(profile: Optional[BusinessProfile]) -> dict:
    visible = set(RECEIPT_FIELD_KEYS)
    show_headings = bool(profile.receipt_show_headings) if profile else True
    return {
        "show_headings": show_headings,
        "show_business_name": bool(profile.receipt_show_business_name) if profile else True,
        "show_business_address": bool(profile.receipt_show_business_address) if profile else True,
        "show_business_phone": bool(profile.receipt_show_business_phone) if profile else True,
        "show_business_email": bool(profile.receipt_show_business_email) if profile else False,
        "show_business_tin": bool(profile.receipt_show_business_tin) if profile else False,
        "show_footer": bool(profile.receipt_show_footer) if profile else True,
        "show_reference": "reference" in visible,
        "show_txn_datetime": "txn_datetime" in visible,
        "show_account": "account" in visible,
        "show_biller": "biller" in visible,
        "show_customer_name": "customer_name" in visible,
        "show_bill_amt": "bill_amt" in visible,
        "show_late_charge": "late_charge" in visible or "amt2" in visible,
        "show_charge": "charge" in visible,
        "show_total": "total" in visible,
        "show_cash": "cash" in visible,
        "show_change_amt": "change_amt" in visible,
    }


def _actor_name(user: Optional[UserAccount]) -> str:
    if not user:
        return "SYSTEM"
    return f"{user.first_name} {user.last_name}".strip() or user.phone


async def _log_record_audit(
    db: AsyncSession,
    *,
    action: str,
    status: str,
    current_user: Optional[UserAccount],
    channel: str = "web",
    record_id: Optional[int] = None,
    detail: Optional[str] = None,
) -> None:
    db.add(
        RecordAuditLog(
            record_id=record_id,
            user_id=current_user.id if current_user else None,
            actor_name=_actor_name(current_user),
            actor_role=current_user.role if current_user else "system",
            action=action,
            channel=channel,
            status=status,
            detail=detail,
        )
    )
    await db.commit()


@router.get("/admin/records", response_class=HTMLResponse, include_in_schema=False)
async def admin_records_page(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[UserAccount] = Depends(get_current_user_optional),
    ):
    if not current_user:
        return RedirectResponse(url="/auth/signin", status_code=303)
    if current_user.role != "admin" and not await is_business_owner(db, current_user.id):
        return RedirectResponse(url="/customer/dashboard", status_code=303)

    billers = await get_distinct_billers(db)
    return templates.TemplateResponse(
        request,
        "records.html",
        {
            "billers": billers,
            "biller_charges": (charges := await get_biller_charges(db)),
            "bill_charge_extra": charges.extra_rule(),
            "biller_late_charges": await get_biller_late_charges(db),
            "biller_account_digits": await get_biller_account_digits(db),
            "payment_channels": await list_payment_channels(db),
            "current_user": current_user,
        },
    )


SORT_LABELS = {
    "txn_datetime": "txn date/time", "txn_date": "txn date", "account": "account", "biller": "biller",
    "customer_name": "name", "bill_amt": "bill amount", "due_date": "due date", "reference": "BPS reference",
    "payment_reference": "payment reference", "id": "ID",
}


def _sort_label(sort: Optional[str], sort_dir: Optional[str]) -> str:
    if sort not in SORT_LABELS:
        return ""
    if sort == "due_date":
        return "Sorted by due date, " + ("latest first" if sort_dir == "desc" else "soonest first")
    if sort in ("txn_datetime", "txn_date", "id"):
        return f"Sorted by {SORT_LABELS[sort]}, " + ("newest first" if sort_dir == "desc" else "oldest first")
    return f"Sorted by {SORT_LABELS[sort]}" + (" (Z–A / high to low)" if sort_dir == "desc" else "")


@router.get("/admin/records/print", response_class=HTMLResponse, include_in_schema=False)
async def admin_records_print(
    request: Request,
    search: str = Query(default=""),
    biller: Optional[str] = Query(default=None),
    from_date: Optional[date] = Query(default=None),
    to_date: Optional[date] = Query(default=None),
    due_status: Optional[str] = Query(default=None),
    due_from: Optional[date] = Query(default=None),
    due_to: Optional[date] = Query(default=None),
    status: Optional[Literal["pending", "processed"]] = Query(default=None),
    sort: Optional[str] = Query(default=None),
    sort_dir: Optional[Literal["asc", "desc"]] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[UserAccount] = Depends(get_current_user_optional),
):
    """A printable list of the bills the Bills records table shows with these filters, with the totals."""
    if not current_user:
        return RedirectResponse(url="/auth/signin", status_code=303)
    if current_user.role != "admin" and not await is_business_owner(db, current_user.id):
        return RedirectResponse(url="/customer/dashboard", status_code=303)
    rows, totals = await records_for_print(
        db, search=search.strip(), biller=biller or None, from_date=from_date, to_date=to_date,
        due_status=due_status or None, due_from=due_from, due_to=due_to, status=status, sort=sort, sort_dir=sort_dir,
    )
    due_labels = {"overdue": "Overdue", "due_today": "Due today", "upcoming": "Upcoming",
                  "urgent": "Urgent (overdue + 3 days)", "no_due_date": "No due date"}
    scope = [
        f"Biller {biller}" if biller else "",
        f"Txn date {from_date or '…'} to {to_date or '…'}" if from_date or to_date else "",
        f"Due status: {due_labels.get(due_status, due_status)}" if due_status else "",
        f"Due date {due_from or '…'} to {due_to or '…'}" if due_from or due_to else "",
        f"Status: {status.capitalize()}" if status else "",
        f'Search "{search.strip()}"' if search.strip() else "",
        _sort_label(sort, sort_dir),
    ]
    return templates.TemplateResponse(
        request,
        "records_print.html",
        {
            "rows": rows,
            "totals": totals,
            "scope": [part for part in scope if part] or ["All records"],
            "truncated": totals["count"] > len(rows),
            "printed_at": clock.now(),
            "printed_by": " ".join(filter(None, [current_user.first_name, current_user.last_name])),
        },
    )


def _sheet_account(account: str) -> str:
    """Water district account numbers as printed on their bills: 20190593594 → 201905-93594."""
    value = str(account or "").strip()
    return f"{value[:6]}-{value[6:]}" if len(value) == 11 and value.isdigit() else value


def _sheet_phone(phone: str) -> str:
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    return f"{digits[:4]}-{digits[4:7]}-{digits[7:]}" if len(digits) == 11 else str(phone or "")


@router.get("/admin/records/payment-sheet", response_class=HTMLResponse, include_in_schema=False)
async def admin_records_payment_sheet(
    request: Request,
    search: str = Query(default=""),
    biller: Optional[str] = Query(default=None),
    from_date: Optional[date] = Query(default=None),
    to_date: Optional[date] = Query(default=None),
    due_status: Optional[str] = Query(default=None),
    due_from: Optional[date] = Query(default=None),
    due_to: Optional[date] = Query(default=None),
    status: Optional[Literal["pending", "processed"]] = Query(default=None),
    sort: Optional[str] = Query(default=None),
    sort_dir: Optional[Literal["asc", "desc"]] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[UserAccount] = Depends(get_current_user_optional),
):
    """
    The sheet taken to the biller to pay bills there in cash: one biller, each bill's original amount
    (no late charge or service charge), a blank O.R. no. to write in, and the balance left from the cash
    brought (the total rounded up to the next peso).
    """
    if not current_user:
        return RedirectResponse(url="/auth/signin", status_code=303)
    if current_user.role != "admin" and not await is_business_owner(db, current_user.id):
        return RedirectResponse(url="/customer/dashboard", status_code=303)
    if not biller:
        return HTMLResponse("<p>Choose a biller in the filters first: a payment sheet is for one biller.</p>", status_code=400)
    rows, _ = await records_for_print(
        db, search=search.strip(), biller=biller, from_date=from_date, to_date=to_date,
        due_status=due_status or None, due_from=due_from, due_to=due_to, status=status, sort=sort, sort_dir=sort_dir,
    )
    amounts = [round(float(r.bill_amt or 0), 2) for r in rows]  # the bill's own amount, as the owner's sheet
    total_cents = sum(int(round(a * 100)) for a in amounts)
    cash_cents = -(-total_cents // 100) * 100  # rounded up to the next peso
    balance = cash_cents
    lines = []
    for record, amount in zip(rows, amounts):
        balance -= int(round(amount * 100))
        lines.append({"account": _sheet_account(record.account), "name": record.customer_name, "amount": amount,
                      "balance": balance / 100})
    profile = (await db.execute(select(BusinessProfile).order_by(BusinessProfile.id).limit(1))).scalar_one_or_none()
    return templates.TemplateResponse(
        request,
        "records_payment_sheet.html",
        {
            "business": (profile.business_name if profile else "") or "",
            "phone": _sheet_phone(profile.business_phone if profile else ""),
            "biller": biller,
            "day": clock.today(),
            "lines": lines,
            "total": total_cents / 100,
            "cash": cash_cents / 100,
            "change": (cash_cents - total_cents) / 100,
        },
    )


class SmwdApplyItem(BaseModel):
    id: int
    reference: str


class SmwdApplyIn(BaseModel):
    items: list[SmwdApplyItem] = Field(default_factory=list)
    channel: Optional[str] = Field(default="CASH", max_length=32)  # a built-in channel or one from Settings


@router.post("/api/records/smwd/preview")
async def smwd_preview(
    search: str = Query(default=""),
    biller: Optional[str] = Query(default=None),
    from_date: Optional[date] = Query(default=None),
    to_date: Optional[date] = Query(default=None),
    due_status: Optional[str] = Query(default=None),
    due_from: Optional[date] = Query(default=None),
    due_to: Optional[date] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    """The pending water bills matching the filters, each with SMWD's latest payment. Nothing is saved."""
    if not smwd.is_smwd_biller(biller):
        raise HTTPException(status_code=400, detail=f"Choose the biller {smwd.BILLERS[0]} in the filters first.")
    bills, totals = await records_for_print(
        db, search=search.strip(), biller=biller, from_date=from_date, to_date=to_date,
        due_status=due_status or None, due_from=due_from, due_to=due_to, status="pending",
    )
    items = await smwd.preview(db, bills)
    return {"items": items, "pending": totals["count"], "checked": len(items), "limit": smwd.MAX_BILLS}


@router.post("/api/records/smwd/apply")
async def smwd_apply(
    payload: SmwdApplyIn,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    """Put SMWD's references on the chosen bills that are still pending (others are left as they are)."""
    payload.channel = await _checked_channel(db, payload.channel)
    applied, skipped = [], []
    for item in payload.items:
        record = (await db.execute(select(BillRecord).where(BillRecord.id == item.id))).scalar_one_or_none()
        try:
            reference = smwd.checked_reference(item.reference)
        except smwd.SmwdError:
            skipped.append(item.id)
            continue
        if not record or not smwd.is_smwd_biller(record.biller) or str(record.payment_reference or "").strip():
            skipped.append(item.id)  # gone, not a water bill, or already has a reference
            continue
        record.payment_reference = reference
        record.payment_channel = payload.channel
        stamp_settled(record, had_payment_reference=False)
        record.updated_at = clock.now()
        db.add(record)
        applied.append(record.reference)
        await _log_record_audit(
            db, action="smwd_reference", status="success", current_user=current_user, channel="web",
            record_id=record.id, detail=f"reference={record.reference}, payment_reference={reference}, channel={payload.channel or '-'}",
        )
    await db.commit()
    return {"applied": len(applied), "skipped": len(skipped)}


class SheetRefItem(BaseModel):
    row: int
    bps_reference: str
    payment_reference: str = ""
    channel: str = ""


class SheetRefRow(BaseModel):
    row: int
    bps_reference: str


class SheetRefApplyIn(BaseModel):
    items: list[SheetRefItem] = Field(default_factory=list)
    done_rows: list[SheetRefRow] = Field(default_factory=list)
    channel: str = Field(default="CASH", max_length=32)  # a built-in channel or one from Settings


def _sheet_refs():
    """The Google Sheet link lives in the shop register's settings, so this needs the register on."""
    if not templates.env.globals.get("pos_enabled"):
        raise HTTPException(status_code=404, detail="The Google Sheet backup is part of the shop register.")
    from pos.controllers import gsheets_controller as gsheets
    from pos.controllers import sheet_refs_controller as sheet_refs
    return gsheets, sheet_refs


@router.post("/api/records/sheet-references/preview")
async def sheet_references_preview(
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    """The rows typed in the Google Sheet's PAYMENT REFERENCES tab, each checked against its bill. Nothing is saved."""
    gsheets, sheet_refs = _sheet_refs()
    try:
        rows, skipped = await sheet_refs.read_rows(db)
    except gsheets.BackupError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"items": await sheet_refs.preview(db, rows), "skipped": skipped, "limit": sheet_refs.MAX_ROWS}


@router.post("/api/records/sheet-references/apply")
async def sheet_references_apply(
    payload: SheetRefApplyIn,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    """Put the chosen rows' references on their bills that are still pending, then mark the rows in the sheet."""
    _, sheet_refs = _sheet_refs()
    payload.channel = await _checked_channel(db, payload.channel) or "CASH"

    async def log(record, reference, channel):
        await _log_record_audit(
            db, action="sheet_reference", status="success", current_user=current_user, channel="web",
            record_id=record.id, detail=f"reference={record.reference}, payment_reference={reference}, channel={channel or '-'}",
        )

    return await sheet_refs.apply(
        db, [i.model_dump() for i in payload.items], payload.channel, [d.model_dump() for d in payload.done_rows], log,
    )


@router.get("/admin/processing", include_in_schema=False)
async def admin_processing_redirect(
    db: AsyncSession = Depends(get_db),
    current_user: Optional[UserAccount] = Depends(get_current_user_optional),
):
    if not current_user:
        return RedirectResponse(url="/auth/signin", status_code=303)
    if current_user.role != "admin" and not await is_business_owner(db, current_user.id):
        return RedirectResponse(url="/customer/dashboard", status_code=303)
    return RedirectResponse(url="/admin/records", status_code=303)


@router.get("/admin/reconciliation", include_in_schema=False)
async def admin_reconciliation_redirect():
    """The old Reconciliation page was removed (End of day and Records cover it); old links open Records."""
    return RedirectResponse(url="/admin/records", status_code=303)


@router.get("/admin/reports", response_class=HTMLResponse, include_in_schema=False)
async def admin_reports_page(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[UserAccount] = Depends(get_current_user_optional),
):
    if not current_user:
        return RedirectResponse(url="/auth/signin", status_code=303)
    if current_user.role != "admin" and not await is_business_owner(db, current_user.id):
        return RedirectResponse(url="/customer/dashboard", status_code=303)
    if templates.env.globals.get("pos_enabled"):
        # With the register on, Reports is one page for bills and shop sales (the register's).
        return RedirectResponse(url="/pos/summary", status_code=303)
    return templates.TemplateResponse(
        request,
        "reports.html",
        {"current_user": current_user},
    )


@router.get("/admin/database", response_class=HTMLResponse, include_in_schema=False)
async def admin_database_page(
    request: Request,
    table: Optional[str] = Query(default="bill_records"),
    limit: int = Query(default=100, ge=10, le=1000),
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    selected_table = table if table in DATABASE_VIEW_TABLES else "bill_records"
    column_rows = (await db.execute(text(f"PRAGMA table_info({selected_table})"))).fetchall()
    columns = [row[1] for row in column_rows]
    display_columns = list(columns)
    amount_columns: list[str] = []
    if selected_table == "bill_records":
        priority = [name for name in DATABASE_BILL_RECORDS_PRIORITY_COLUMNS if name in columns]
        remaining = [name for name in columns if name not in set(priority)]
        columns = priority + remaining
        if "updated_at" in columns and "txn_date" in columns:
            start_idx = columns.index("updated_at")
            end_idx = columns.index("txn_date")
            if start_idx <= end_idx:
                moved_block = columns[start_idx : end_idx + 1]
                columns = columns[:start_idx] + columns[end_idx + 1 :] + moved_block
        display_columns = list(columns)
        if "charge" in display_columns and "late_charge" in display_columns:
            charge_idx = display_columns.index("charge")
            late_idx = display_columns.index("late_charge")
            if charge_idx > late_idx:
                display_columns[charge_idx], display_columns[late_idx] = (
                    display_columns[late_idx],
                    display_columns[charge_idx],
                )
        amount_columns = ["bill_amt", "late_charge", "charge", "total", "cash", "change_amt"]
    elif selected_table == "biller_rules":
        # Hide deprecated legacy routing field from database view to avoid confusion.
        display_columns = [name for name in columns if name != "route_online_max_amount"]
    else:
        display_columns = list(columns)

    order_sql = " ORDER BY id DESC" if "id" in columns else ""
    query_sql = text(f"SELECT * FROM {selected_table}{order_sql} LIMIT :limit")
    data_rows = (await db.execute(query_sql, {"limit": limit})).fetchall()
    rows = [dict(row._mapping) for row in data_rows]
    # Images (the shop's logo) are shown by their size, not dumped into the page.
    for row in rows:
        for name, value in row.items():
            if isinstance(value, (bytes, bytearray, memoryview)):
                row[name] = f"(image, {len(value):,} bytes)"
    # Shop register amounts are whole centavos (`total_cents`); show them in pesos (`total`).
    cents_columns = [name for name in display_columns if name.endswith("_cents")]
    if cents_columns:
        for row in rows:
            for name in cents_columns:
                value = row.get(name)
                row[name[: -len("_cents")]] = value / 100 if value is not None else None
        display_columns = [name[: -len("_cents")] if name in cents_columns else name for name in display_columns]
        amount_columns = amount_columns + [name[: -len("_cents")] for name in cents_columns]

    return templates.TemplateResponse(
        request,
        "admin_database.html",
        {
            "current_user": current_user,
            "table_options": DATABASE_VIEW_TABLES,
            "selected_table": selected_table,
            "limit": limit,
            "columns": display_columns,
            "amount_columns": amount_columns,
            "rows": rows,
            "row_count": len(rows),
        },
    )


@router.get("/api/admin/reports/summary")
async def get_reports_summary(
    period: str = Query(default="daily"),
    reference_date: Optional[date] = Query(default=None),
    date_alias: Optional[date] = Query(default=None, alias="date"),
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    ref_date = reference_date or date_alias or clock.today()
    return await reconciliation_report_summary(db, period=period, reference_date=ref_date)


@router.get("/admin/insights", response_class=HTMLResponse, include_in_schema=False)
async def admin_insights_page(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[UserAccount] = Depends(get_current_user_optional),
):
    if not current_user:
        return RedirectResponse(url="/auth/signin", status_code=303)
    if current_user.role != "admin" and not await is_business_owner(db, current_user.id):
        return RedirectResponse(url="/customer/dashboard", status_code=303)
    return templates.TemplateResponse(
        request,
        "insights.html",
        {"current_user": current_user, "billers": await get_distinct_billers(db)},
    )


@router.get("/api/admin/insights")
async def get_insights(
    from_date: Optional[date] = Query(default=None),
    to_date: Optional[date] = Query(default=None),
    biller: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    end = to_date or clock.today()
    start = from_date or date(end.year, 1, 1)
    if start > end:
        raise HTTPException(status_code=400, detail="From date must be on or before To date")
    return await insights_summary(db, from_date=start, to_date=end, biller=biller or None)


@router.get("/api/admin/records/amount-review")
async def get_amount_review(
    from_date: Optional[date] = Query(default=None),
    to_date: Optional[date] = Query(default=None),
    issue: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    return await amount_review_report(db, from_date=from_date, to_date=to_date, issue=issue or None)


@router.get("/api/admin/records/kpis")
async def get_records_kpis(
    biller: Optional[str] = Query(default=None),
    from_date: Optional[date] = Query(default=None),
    to_date: Optional[date] = Query(default=None),
    due_status: Optional[str] = Query(default=None),
    due_from: Optional[date] = Query(default=None),
    due_to: Optional[date] = Query(default=None),
    status: Optional[Literal["pending", "processed"]] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    return await records_kpi_summary(
        db,
        biller=biller,
        from_date=from_date,
        to_date=to_date,
        due_status=due_status,
        due_from=due_from,
        due_to=due_to,
        status=status,
    )


def _usual_bayad_charge(rules) -> float:
    """The Bayad system charge most active rules use: the default for a new rule (0 when there are none)."""
    from collections import Counter

    counts = Counter(round(float(r.system_charge_bayad or 0), 2) for r in rules if getattr(r, "is_active", False))
    return counts.most_common(1)[0][0] if counts else 0.0


@router.get("/admin/settings", response_class=HTMLResponse, include_in_schema=False)
async def admin_settings_page(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    profile = await _get_profile_for_admin(db, current_user.id)
    biller_rules = await _list_biller_rules(db)
    show_welcome_guide = request.query_params.get("welcome", "").strip() == "1"
    needs_biller_setup = not any(getattr(r, "is_active", False) for r in biller_rules)
    return templates.TemplateResponse(
        request,
        "admin_settings.html",
        {
            "current_user": current_user,
            "business_profile": profile,
            "default_bayad_charge": _usual_bayad_charge(biller_rules),
            "receipt_show_headings": bool(profile.receipt_show_headings) if profile else True,
            "receipt_show_business_name": bool(profile.receipt_show_business_name) if profile else True,
            "receipt_show_business_address": bool(profile.receipt_show_business_address) if profile else True,
            "receipt_show_business_phone": bool(profile.receipt_show_business_phone) if profile else True,
            "receipt_show_business_email": bool(profile.receipt_show_business_email) if profile else False,
            "receipt_show_business_tin": bool(profile.receipt_show_business_tin) if profile else False,
            "receipt_show_footer": bool(profile.receipt_show_footer) if profile else True,
            "receipt_copies": receipt_copies(profile),
            "biller_rules": biller_rules,
            "payment_channels": await list_payment_channels(db, active_only=False),
            "encoders": await _encoders_with_rights(db),
            "register_rights": REGISTER_RIGHTS,
            "biller_categories": BILLER_CATEGORIES,
            "error": request.query_params.get("error", "").strip(),
            "success": request.query_params.get("success", "").strip(),
            "show_welcome_guide": show_welcome_guide,
            "needs_biller_setup": needs_biller_setup,
            # The Taxes page switch is shown to the owner only (BPS-342).
            "is_owner": await is_business_owner(db, current_user.id),
            # Bill charge increase (BPS-343): {"amount", "from"} or None, from the shop's profile.
            "bill_charge_extra": (await get_biller_charges(db)).extra_rule(),
        },
    )


@router.post("/admin/settings/business", include_in_schema=False)
async def update_business_settings(
    request: Request,
    business_name: str = Form(...),
    business_address: str = Form(...),
    business_phone: str = Form(""),
    business_email: str = Form(""),
    tin_number: str = Form(""),
    receipt_footer: str = Form(""),
    receipt_show_headings: Optional[str] = Form(None),
    receipt_show_business_name: Optional[str] = Form(None),
    receipt_show_business_address: Optional[str] = Form(None),
    receipt_show_business_phone: Optional[str] = Form(None),
    receipt_show_business_email: Optional[str] = Form(None),
    receipt_show_business_tin: Optional[str] = Form(None),
    receipt_show_footer: Optional[str] = Form(None),
    receipt_copies_count: str = Form("", alias="receipt_copies"),
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    cleaned_name = _normalize_text(business_name)
    cleaned_address = _normalize_text(business_address)
    if not cleaned_name:
        return RedirectResponse(url="/admin/settings?error=Business+name+is+required", status_code=303)
    if not cleaned_address:
        return RedirectResponse(url="/admin/settings?error=Business+address+is+required", status_code=303)
    if not validate_business_email(business_email):
        return RedirectResponse(url="/admin/settings?error=Invalid+business+email+address", status_code=303)

    try:
        copies = int(receipt_copies_count or 2)
    except ValueError:
        copies = 0
    if not 1 <= copies <= MAX_RECEIPT_COPIES:
        return RedirectResponse(url="/admin/settings?error=Receipt+copies+must+be+1+to+3", status_code=303)

    profile = await _get_profile_for_admin(db, current_user.id)
    if profile is None:
        profile = BusinessProfile(
            admin_user_id=current_user.id,
            business_name=cleaned_name,
            business_address=cleaned_address,
            business_phone=_normalize_text(business_phone) or None,
            business_email=_normalize_business_email(business_email),
            tin_number=_normalize_text(tin_number) or None,
            receipt_footer=_normalize_text(receipt_footer) or None,
            receipt_show_headings=True,
            receipt_visible_fields=_serialize_visible_fields(list(RECEIPT_FIELD_KEYS)),
            receipt_show_business_name=receipt_show_business_name is not None,
            receipt_show_business_address=receipt_show_business_address is not None,
            receipt_show_business_phone=receipt_show_business_phone is not None,
            receipt_show_business_email=receipt_show_business_email is not None,
            receipt_show_business_tin=receipt_show_business_tin is not None,
            receipt_show_footer=receipt_show_footer is not None,
            receipt_copies=copies,
        )
    else:
        profile.business_name = cleaned_name
        profile.business_address = cleaned_address
        profile.business_phone = _normalize_text(business_phone) or None
        profile.business_email = _normalize_business_email(business_email)
        profile.tin_number = _normalize_text(tin_number) or None
        profile.receipt_footer = _normalize_text(receipt_footer) or None
        if receipt_show_headings is not None:
            profile.receipt_show_headings = True
        profile.receipt_visible_fields = _serialize_visible_fields(list(RECEIPT_FIELD_KEYS))
        profile.receipt_show_business_name = receipt_show_business_name is not None
        profile.receipt_show_business_address = receipt_show_business_address is not None
        profile.receipt_show_business_phone = receipt_show_business_phone is not None
        profile.receipt_show_business_email = receipt_show_business_email is not None
        profile.receipt_show_business_tin = receipt_show_business_tin is not None
        profile.receipt_show_footer = receipt_show_footer is not None
        profile.receipt_copies = copies
        profile.updated_at = clock.now()

    db.add(profile)
    await db.commit()
    set_shop_name(profile.business_name)  # the header shows it on every page
    set_owner(profile.admin_user_id, profile.tax_page)  # a new profile makes this admin the owner (BPS-342)
    return RedirectResponse(url="/admin/settings?success=Business+details+saved", status_code=303)


@router.post("/admin/settings/bill-charge-extra", include_in_schema=False)
async def update_bill_charge_extra(
    amount: str = Form(""),
    starts_on: str = Form(""),
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    """The extra service charge on every bill from a date (BPS-343). 0 turns it off; bills already saved keep theirs."""
    back = "/admin/settings"
    try:
        extra = round(float(amount or 0), 2)
    except ValueError:
        extra = -1
    if not 0 <= extra <= MAX_BILL_CHARGE_EXTRA:
        return RedirectResponse(url=f"{back}?error=Extra+charge+must+be+0+to+{MAX_BILL_CHARGE_EXTRA:g}+pesos#bill-charge", status_code=303)
    start = None
    if extra > 0:
        try:
            start = date.fromisoformat((starts_on or "").strip())
        except ValueError:
            return RedirectResponse(url=f"{back}?error=Pick+the+day+the+extra+charge+starts#bill-charge", status_code=303)
    # The shop's one profile (the same one the charge is read from), whichever admin saves it.
    profile = (await db.execute(select(BusinessProfile).order_by(BusinessProfile.id).limit(1))).scalar_one_or_none()
    if profile is None:
        return RedirectResponse(url=f"{back}?error=Save+the+Business+Profile+first#bill-charge", status_code=303)
    before = (profile.bill_charge_extra, profile.bill_charge_extra_from)
    profile.bill_charge_extra = extra
    profile.bill_charge_extra_from = start
    profile.updated_at = clock.now()
    db.add(profile)
    await db.commit()
    await _log_record_audit(
        db,
        action="bill_charge_extra",
        status="success",
        current_user=current_user,
        channel="settings",
        detail=f"extra={before[0]} from {before[1]} -> extra={extra} from {start}",
    )
    if extra > 0:
        msg = f"Every bill dated {start:%b %d, %Y} or later gets {extra:,.2f} pesos more service charge"
    else:
        msg = "No extra charge on bills"
    return RedirectResponse(url=f"{back}?success={quote_plus(msg)}#bill-charge", status_code=303)


@router.post("/admin/settings/encoders", include_in_schema=False)
async def create_encoder_user(
    first_name: str = Form(...),
    last_name: str = Form(...),
    phone: str = Form(...),
    pin: str = Form(...),
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    cleaned_first = _normalize_text(first_name)
    cleaned_last = _normalize_text(last_name)
    normalized_phone = normalize_phone(phone)

    if not cleaned_first or not cleaned_last:
        return RedirectResponse(url="/admin/settings?error=Encoder+name+is+required", status_code=303)
    if not validate_phone(normalized_phone):
        return RedirectResponse(url="/admin/settings?error=Invalid+encoder+phone+number", status_code=303)
    pin_ok, pin_error = validate_pin_policy(pin)
    if not pin_ok:
        msg = (pin_error or "Invalid encoder PIN").replace(" ", "+")
        return RedirectResponse(url=f"/admin/settings?error={msg}", status_code=303)

    existing = await db.execute(select(UserAccount).where(UserAccount.phone == normalized_phone))
    user = existing.scalar_one_or_none()
    if user is not None:
        if user.role == "admin":
            return RedirectResponse(url="/admin/settings?error=Phone+already+belongs+to+an+admin", status_code=303)
        user.first_name = cleaned_first
        user.last_name = cleaned_last
        user.role = "encoder"
        pin_hash, pin_salt = hash_pin(pin)
        user.pin_hash = pin_hash
        user.pin_salt = pin_salt
        user.updated_at = clock.now()
    else:
        pin_hash, pin_salt = hash_pin(pin)
        user = UserAccount(
            first_name=cleaned_first,
            last_name=cleaned_last,
            phone=normalized_phone,
            pin_hash=pin_hash,
            pin_salt=pin_salt,
            role="encoder",
        )

    db.add(user)
    await db.commit()
    return RedirectResponse(url="/admin/settings?success=Encoder+saved", status_code=303)


@router.post("/admin/settings/biller-rules", include_in_schema=False)
async def upsert_biller_rule(
    request: Request,
    biller: str = Form(...),
    service_charge: float = Form(0),
    system_charge_cash: float = Form(0),
    system_charge_gcash: float = Form(0),
    system_charge_maya: float = Form(0),
    system_charge_bayad: float = Form(0),
    bayad_fee: float = Form(0),
    system_charge_bpi_cc: float = Form(0),
    system_charge_bpi: float = Form(0),
    late_charge: float = Form(0),
    late_charge_rate: float = Form(0),
    account_digits: Optional[int] = Form(None),
    account_format: str = Form("NUMERIC"),
    category: str = Form(""),
    is_active: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    cleaned_biller = biller.strip().upper()
    category = normalize_category(category) or guess_category(cleaned_biller)
    account_format = normalize_account_format(account_format)
    if not cleaned_biller:
        return RedirectResponse(url="/admin/settings?error=Biller+name+is+required", status_code=303)
    if (
        service_charge < 0
        or system_charge_cash < 0
        or system_charge_gcash < 0
        or system_charge_maya < 0
        or system_charge_bayad < 0
        or bayad_fee < 0
        or system_charge_bpi_cc < 0
        or system_charge_bpi < 0
        or late_charge < 0
        or not 0 <= late_charge_rate <= 100
    ):
        return RedirectResponse(url="/admin/settings?error=Charges+must+not+be+negative+(late+charge+%+up+to+100)", status_code=303)
    if account_digits is not None and account_digits <= 0:
        return RedirectResponse(url="/admin/settings?error=Account+digits+must+be+greater+than+zero", status_code=303)
    # The biller's own fee through each other payment channel; an empty box keeps the channel's fee.
    form = await request.form()
    channel_fees: dict[str, float] = {}
    for channel in await list_payment_channels(db, active_only=False):
        raw = str(form.get(f"channel_fee_{channel.code}") or "").strip()
        if not raw:
            continue
        try:
            fee = float(raw)
        except ValueError:
            fee = -1
        if not 0 <= fee < 1_000_000:
            return RedirectResponse(url=f"/admin/settings?error={channel.code}+fee+must+be+a+number,+not+negative", status_code=303)
        channel_fees[channel.code] = round(fee, 2)
    existing = await db.execute(select(BillerRule).where(BillerRule.biller == cleaned_biller))
    rule = existing.scalar_one_or_none()
    if rule is None:
        rule = BillerRule(
            biller=cleaned_biller,
            service_charge=round(float(service_charge), 2),
            system_charge_cash=round(float(system_charge_cash), 2),
            system_charge_gcash=round(float(system_charge_gcash), 2),
            system_charge_maya=round(float(system_charge_maya), 2),
            system_charge_bayad=round(float(system_charge_bayad), 2),
            bayad_fee=round(float(bayad_fee), 2),
            system_charge_bpi_cc=round(float(system_charge_bpi_cc), 2),
            system_charge_bpi=round(float(system_charge_bpi), 2),
            late_charge=round(float(late_charge), 2),
            late_charge_rate=round(float(late_charge_rate), 4),
            account_digits=int(account_digits) if account_digits else None,
            account_format=account_format,
            category=category,
            is_active=is_active is not None,
        )
    else:
        rule.service_charge = round(float(service_charge), 2)
        rule.system_charge_cash = round(float(system_charge_cash), 2)
        rule.system_charge_gcash = round(float(system_charge_gcash), 2)
        rule.system_charge_maya = round(float(system_charge_maya), 2)
        rule.system_charge_bayad = round(float(system_charge_bayad), 2)
        rule.bayad_fee = round(float(bayad_fee), 2)
        rule.system_charge_bpi_cc = round(float(system_charge_bpi_cc), 2)
        rule.system_charge_bpi = round(float(system_charge_bpi), 2)
        rule.late_charge = round(float(late_charge), 2)
        rule.late_charge_rate = round(float(late_charge_rate), 4)
        rule.account_digits = int(account_digits) if account_digits else None
        rule.account_format = account_format
        rule.category = category
        rule.is_active = is_active is not None
        rule.updated_at = clock.now()
    # Fees for inactive channels (no box on the form) are kept.
    inactive = {c.code for c in await list_payment_channels(db, active_only=False) if not c.is_active}
    rule.set_channel_fees({**{k: v for k, v in rule.channel_fees.items() if k in inactive}, **channel_fees})

    db.add(rule)
    await db.commit()
    return RedirectResponse(url="/admin/settings?success=Biller+rule+saved", status_code=303)


async def _checked_channel(db: AsyncSession, value: Optional[str]) -> Optional[str]:
    """A channel to pay the biller through: built in or active in Settings (None when blank); 400 otherwise."""
    channel = _normalize_payment_method_input(value)
    if channel is None:
        return None
    if channel not in await payment_channel_codes(db):
        raise HTTPException(status_code=400, detail=f"{channel} isn't a payment channel (add it in Settings)")
    return channel


CHANNEL_CODE = re.compile(r"^[A-Z][A-Z0-9_]{1,31}$")


@router.post("/admin/settings/payment-channels", include_in_schema=False)
async def save_payment_channel(
    code: str = Form(...),
    name: str = Form(""),
    fee: float = Form(0),
    is_active: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    """Add or update a channel the shop pays billers through (e.g. a credit card), with its fee per payment."""
    from app.models import PaymentChannel

    code = "_".join(str(code or "").strip().upper().replace("-", " ").split())
    back = "/admin/settings"
    if not CHANNEL_CODE.match(code):
        return RedirectResponse(url=f"{back}?error=Channel+code:+letters,+numbers+and+_+(2+to+32),+starting+with+a+letter#payment-channels", status_code=303)
    if code in BUILT_IN_CHANNELS or _normalize_payment_method_input(code) in BUILT_IN_CHANNELS:
        return RedirectResponse(url=f"{back}?error={code}+is+already+a+channel#payment-channels", status_code=303)
    if fee < 0:
        return RedirectResponse(url=f"{back}?error=The+fee+must+not+be+negative#payment-channels", status_code=303)
    channel = (await db.execute(select(PaymentChannel).where(PaymentChannel.code == code))).scalar_one_or_none()
    before = None
    if channel is None:
        channel = PaymentChannel(code=code)
    else:
        before = {"name": channel.name, "fee": channel.fee, "is_active": channel.is_active}
    channel.name = " ".join(str(name or "").split())[:60]
    channel.fee = round(float(fee), 2)
    channel.is_active = is_active is not None
    channel.updated_at = clock.now()
    db.add(channel)
    await _log_record_audit(
        db, action="payment_channel", status="success", current_user=current_user,
        detail=f"code={code}, before={before}, name={channel.name}, fee={channel.fee:,.2f}, active={channel.is_active}"[:255],
    )
    return RedirectResponse(url=f"{back}?success={code}+saved#payment-channels", status_code=303)


# ---------- Balances of the other payment channels (e.g. credit cards) ----------
def _balances_back(code: str, *, error: str = "", success: str = "") -> RedirectResponse:
    query = f"error={quote_plus(error)}" if error else f"success={quote_plus(success)}"
    return RedirectResponse(url=f"/admin/channel-balances?{query}#{quote_plus(code)}", status_code=303)


@router.get("/admin/channel-balances", response_class=HTMLResponse, include_in_schema=False)
async def channel_balances_page(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    from app.controllers import channel_balance_controller as cb

    return templates.TemplateResponse(
        request,
        "channel_balances.html",
        {
            "current_user": current_user,
            "balances": await cb.balances(db),
            "today": clock.today().isoformat(),
            "error": request.query_params.get("error", "").strip(),
            "success": request.query_params.get("success", "").strip(),
        },
    )


@router.get("/admin/card-reconciliation", response_class=HTMLResponse, include_in_schema=False)
async def card_reconciliation_page(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    """Card payments in BPS checked against the bank's statements (from the local BPI analytics database)."""
    from app.controllers import card_reconcile_controller as cr

    data = await cr.build(db)
    selected = request.query_params.get("statement", "").strip()  # "<channel>:<period end>"
    return templates.TemplateResponse(
        request,
        "card_reconciliation.html",
        {"current_user": current_user, "data": data, "selected": selected},
    )


@router.post("/admin/channel-balances/{code}/starting", include_in_schema=False)
async def set_channel_starting_balance(
    code: str,
    amount: float = Form(...),
    as_of: Optional[date] = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    from app.controllers import channel_balance_controller as cb

    channel = await cb.get_channel(db, code)
    before = (channel.starting_balance, channel.balance_since)
    try:
        cb.set_starting(channel, amount, as_of)
    except HTTPException as exc:
        return _balances_back(channel.code, error=str(exc.detail))
    db.add(channel)
    await _log_record_audit(db, action="channel_starting", status="success", current_user=current_user,
                            detail=f"code={channel.code}, before={before}, starting={channel.starting_balance:,.2f}, "
                                   f"since={channel.balance_since:%Y-%m-%d}"[:255])
    return _balances_back(channel.code, success=f"{channel.code} starting balance saved")


@router.post("/admin/channel-balances/{code}/entries", include_in_schema=False)
async def add_channel_entry(
    code: str,
    kind: str = Form("replenish"),
    amount: float = Form(...),
    on: Optional[date] = Form(None),
    note: str = Form(""),
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    from app.controllers import channel_balance_controller as cb

    channel = await cb.get_channel(db, code)
    try:
        entry = cb.add_entry(db, channel, kind, amount, on, note, current_user.id)
    except HTTPException as exc:
        return _balances_back(channel.code, error=str(exc.detail))
    await db.flush()
    await _log_record_audit(db, action="channel_" + entry.kind, status="success", current_user=current_user,
                            detail=f"code={channel.code}, amount={entry.amount:,.2f}, at={entry.entry_at:%Y-%m-%d}, note={entry.note or '-'}"[:255])
    return _balances_back(channel.code, success=f"{channel.code}: ₱{entry.amount:,.2f} saved")


@router.post("/admin/channel-balances/{code}/entries/{entry_id}/delete", include_in_schema=False)
async def delete_channel_entry(
    code: str,
    entry_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    from app.controllers import channel_balance_controller as cb
    from app.models import PaymentChannelEntry

    channel = await cb.get_channel(db, code)
    entry = await db.get(PaymentChannelEntry, entry_id)
    if not entry or entry.channel_id != channel.id:
        return _balances_back(channel.code, error="Entry not found")
    detail = f"code={channel.code}, kind={entry.kind}, amount={entry.amount:,.2f}, at={entry.entry_at:%Y-%m-%d}"
    await db.delete(entry)
    await _log_record_audit(db, action="channel_entry_delete", status="success", current_user=current_user, detail=detail[:255])
    return _balances_back(channel.code, success="Entry removed")


@router.post("/api/biller-rules", status_code=201)
async def quick_add_biller_rule(
    payload: QuickBillerRuleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_data_entry_access),
):
    """Add a rule for a biller that has none, from the entry form. Existing rules are only edited in Settings."""
    cleaned_biller = payload.biller.strip().upper()
    if not cleaned_biller:
        raise HTTPException(status_code=400, detail="Biller name is required")
    existing = (await db.execute(select(BillerRule).where(BillerRule.biller == cleaned_biller))).scalar_one_or_none()
    if existing is not None:
        detail = (
            f"{cleaned_biller} already has a rule"
            if existing.is_active
            else f"{cleaned_biller} has an inactive rule; an admin can reactivate it in Settings"
        )
        raise HTTPException(status_code=409, detail=detail)

    rule = BillerRule(
        biller=cleaned_biller,
        service_charge=round(float(payload.service_charge), 2),
        late_charge=round(float(payload.late_charge), 2),
        # Same default as the Settings form (what most rules use); other system charges can be set later in Settings.
        system_charge_bayad=_usual_bayad_charge(await _list_biller_rules(db)),
        account_digits=payload.account_digits,
        account_format=normalize_account_format(payload.account_format),
        category=guess_category(cleaned_biller),
        is_active=True,
    )
    db.add(rule)
    await db.commit()
    await _log_record_audit(
        db,
        action="add_biller_rule",
        status="success",
        current_user=current_user,
        channel="entry_form",
        detail=(
            f"biller={cleaned_biller}, service_charge={rule.service_charge}, "
            f"late_charge={rule.late_charge}, account_digits={rule.account_digits}, "
            f"account_format={rule.account_format}"
        ),
    )
    return {
        "biller": rule.biller,
        "service_charge": rule.service_charge,
        "late_charge": rule.late_charge,
        "late_charge_rate": rule.late_charge_rate or 0,
        "account_digits": rule.account_digits,
        "account_format": rule.account_format,
    }


@router.post("/admin/settings/biller-rules/import-csv", include_in_schema=False)
async def import_biller_rules_csv(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        return RedirectResponse(url="/admin/settings?error=Please+upload+a+CSV+file", status_code=303)

    content = (await file.read()).decode("utf-8-sig", errors="ignore")
    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames:
        return RedirectResponse(url="/admin/settings?error=CSV+is+empty+or+invalid", status_code=303)

    created = 0
    updated = 0
    skipped = 0

    def _parse_float(value: Optional[str]) -> Optional[float]:
        raw = str(value or "").strip()
        if raw == "":
            return 0.0
        try:
            return round(float(raw), 2)
        except ValueError:
            return None

    def _parse_active(value: Optional[str]) -> bool:
        raw = str(value or "").strip().lower()
        if raw == "":
            return True
        return raw in {"1", "true", "yes", "y", "active"}

    for row in reader:
        biller = str(row.get("BILLER") or "").strip().upper()
        if not biller:
            skipped += 1
            continue

        service_charge = _parse_float(row.get("SERVICE_CHARGE"))
        system_charge_cash = _parse_float(row.get("CASH"))
        system_charge_gcash = _parse_float(row.get("GCASH"))
        system_charge_maya = _parse_float(row.get("MAYA"))
        system_charge_bayad = _parse_float(row.get("BAYAD"))
        # Optional column; when absent, existing rules keep their Bayad fee.
        raw_fee = str(row.get("BAYAD_FEE") or "").strip()
        bayad_fee = _parse_float(raw_fee) if raw_fee else None
        if raw_fee and (bayad_fee is None or bayad_fee < 0):
            skipped += 1
            continue
        system_charge_bpi_cc = _parse_float(row.get("BPI CREDIT CARD") or row.get("BPI_CC"))
        system_charge_bpi = _parse_float(row.get("BPI"))
        late_charge = _parse_float(row.get("LATE_CHARGE"))
        # Optional column; when absent, existing rules keep their percent.
        raw_rate = str(row.get("LATE_CHARGE_RATE") or "").strip()
        late_charge_rate = _parse_float(raw_rate) if raw_rate else None
        if raw_rate and (late_charge_rate is None or not 0 <= late_charge_rate <= 100):
            skipped += 1
            continue
        if (
            service_charge is None
            or system_charge_cash is None
            or system_charge_gcash is None
            or system_charge_maya is None
            or system_charge_bayad is None
            or system_charge_bpi_cc is None
            or system_charge_bpi is None
            or late_charge is None
            or service_charge < 0
            or system_charge_cash < 0
            or system_charge_gcash < 0
            or system_charge_maya < 0
            or system_charge_bayad < 0
            or system_charge_bpi_cc < 0
            or system_charge_bpi < 0
            or late_charge < 0
        ):
            skipped += 1
            continue

        raw_digits = str(row.get("ACCOUNT_DIGITS") or "").strip()
        account_digits: Optional[int] = None
        if raw_digits:
            if not raw_digits.isdigit() or int(raw_digits) <= 0:
                skipped += 1
                continue
            account_digits = int(raw_digits)

        is_active = _parse_active(row.get("IS_ACTIVE"))
        # Optional column; when absent, existing rules keep their account format.
        raw_format = str(row.get("ACCOUNT_FORMAT") or "").strip()
        # Optional column; when absent or not a known category, new rules get a guess and existing ones keep theirs.
        csv_category = normalize_category(row.get("CATEGORY"))

        existing = await db.execute(select(BillerRule).where(BillerRule.biller == biller))
        rule = existing.scalar_one_or_none()
        if rule is None:
            rule = BillerRule(
                biller=biller,
                service_charge=service_charge,
                system_charge_cash=system_charge_cash,
                system_charge_gcash=system_charge_gcash,
                system_charge_maya=system_charge_maya,
                system_charge_bayad=system_charge_bayad,
                bayad_fee=bayad_fee or 0,
                system_charge_bpi_cc=system_charge_bpi_cc,
                system_charge_bpi=system_charge_bpi,
                late_charge=late_charge,
                late_charge_rate=late_charge_rate or 0,
                account_digits=account_digits,
                account_format=normalize_account_format(raw_format),
                category=csv_category or guess_category(biller),
                is_active=is_active,
            )
            created += 1
        else:
            rule.service_charge = service_charge
            rule.system_charge_cash = system_charge_cash
            rule.system_charge_gcash = system_charge_gcash
            rule.system_charge_maya = system_charge_maya
            rule.system_charge_bayad = system_charge_bayad
            if bayad_fee is not None:
                rule.bayad_fee = bayad_fee
            rule.system_charge_bpi_cc = system_charge_bpi_cc
            rule.system_charge_bpi = system_charge_bpi
            rule.late_charge = late_charge
            if late_charge_rate is not None:
                rule.late_charge_rate = late_charge_rate
            rule.account_digits = account_digits
            if raw_format:
                rule.account_format = normalize_account_format(raw_format)
            if csv_category:
                rule.category = csv_category
            rule.is_active = is_active
            rule.updated_at = clock.now()
            updated += 1
        db.add(rule)

    await db.commit()
    message = quote_plus(f"Biller rules import done: created={created}, updated={updated}, skipped={skipped}")
    return RedirectResponse(url=f"/admin/settings?success={message}", status_code=303)


@router.post("/admin/settings/biller-rules/{rule_id}/delete", include_in_schema=False)
async def delete_biller_rule(
    rule_id: int,
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    result = await db.execute(select(BillerRule).where(BillerRule.id == rule_id))
    rule = result.scalar_one_or_none()
    if rule is None:
        return RedirectResponse(url="/admin/settings?error=Biller+rule+not+found", status_code=303)

    await db.delete(rule)
    await db.commit()
    return RedirectResponse(url="/admin/settings?success=Biller+rule+deleted", status_code=303)


async def _encoders_with_rights(db: AsyncSession) -> list[dict]:
    from app import rights

    users = (await db.execute(
        select(UserAccount).where(UserAccount.role == "encoder").order_by(UserAccount.first_name, UserAccount.last_name)
    )).scalars().all()
    return [{"user": u, "rights": rights.parse(u.register_rights)} for u in users]


@router.post("/admin/settings/encoders/{encoder_id}/rights", include_in_schema=False)
async def save_encoder_rights(
    encoder_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    """Which of load, cash-in, cash-out and bills this encoder may do at the register (ticked = allowed)."""
    from app import rights

    user = await db.get(UserAccount, encoder_id)
    if user is None or user.role != "encoder":
        return RedirectResponse(url="/admin/settings?error=Encoder+not+found#encoder-access", status_code=303)
    form = await request.form()
    before = user.register_rights or "-"
    given = {r for r in rights.RIGHTS if form.get(r)}
    user.register_rights = rights.to_text(given)
    user.updated_at = clock.now()
    db.add(user)
    await _log_record_audit(db, action="encoder_rights", status="success", current_user=current_user,
                            detail=f"user_id={user.id}, before={before}, after={user.register_rights or '-'}"[:255])
    # End of day goes to one encoder at a time: whoever had it before loses it.
    moved_from = []
    for right in rights.ONE_AT_A_TIME & given:
        others = (await db.execute(
            select(UserAccount).where(UserAccount.role == "encoder", UserAccount.id != user.id)
        )).scalars().all()
        for other in others:
            theirs = rights.parse(other.register_rights)
            if right in theirs:
                other.register_rights = rights.to_text(theirs - {right})
                other.updated_at = clock.now()
                db.add(other)
                moved_from.append(f"{other.first_name} {other.last_name}".strip())
                await _log_record_audit(db, action="encoder_rights", status="success", current_user=current_user,
                                        detail=f"user_id={other.id}, removed={right} (given to user_id={user.id})"[:255])
    await db.commit()
    message = f"{user.first_name} {user.last_name}".strip() + " saved"
    if moved_from:
        message += f". End of day moved from {', '.join(moved_from)}"
    return RedirectResponse(url=f"/admin/settings?success={quote_plus(message)}#encoder-access", status_code=303)


@router.post("/admin/settings/encoders/{encoder_id}/remove", include_in_schema=False)
async def remove_encoder_role(
    encoder_id: int,
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    result = await db.execute(select(UserAccount).where(UserAccount.id == encoder_id))
    user = result.scalar_one_or_none()
    if user is None:
        return RedirectResponse(url="/admin/settings?error=Encoder+not+found", status_code=303)
    if user.role == "admin":
        return RedirectResponse(url="/admin/settings?error=Cannot+remove+an+admin+role", status_code=303)

    user.role = "customer"
    user.updated_at = clock.now()
    db.add(user)
    await db.commit()
    return RedirectResponse(url="/admin/settings?success=Encoder+removed", status_code=303)


@router.get("/entry/form", response_class=HTMLResponse, include_in_schema=False)
async def entry_form_page(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[UserAccount] = Depends(get_current_user_optional),
):
    if not current_user:
        return RedirectResponse(url="/auth/signin", status_code=303)
    if current_user.role not in {"admin", "encoder"}:
        return RedirectResponse(url="/customer/dashboard", status_code=303)
    if templates.env.globals.get("pos_enabled"):
        # In the shop, bills are entered in the register (BILL in the shop sale).
        return RedirectResponse(url="/pos", status_code=303)

    billers = await get_distinct_billers(db)
    show_admin_records_link = current_user.role == "admin" or await is_business_owner(
        db, current_user.id
    )
    return templates.TemplateResponse(
        request,
        "entry_form.html",
        {
            "billers": billers,
            "biller_charges": (charges := await get_biller_charges(db)),
            "bill_charge_extra": charges.extra_rule(),
            "biller_late_charges": await get_biller_late_charges(db),
            "biller_account_digits": await get_biller_account_digits(db),
            "biller_account_formats": await get_biller_account_formats(db),
            "current_user": current_user,
            "show_admin_records_link": show_admin_records_link,
        },
    )


@router.get("/api/records/datatable")
async def records_datatable(
    request: Request,
    biller: Optional[str] = Query(default=None),
    from_date: Optional[date] = Query(default=None),
    to_date: Optional[date] = Query(default=None),
    due_status: Optional[str] = Query(default=None),
    due_from: Optional[date] = Query(default=None),
    due_to: Optional[date] = Query(default=None),
    status: Optional[Literal["pending", "processed"]] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    params = request.query_params

    draw = int(params.get("draw", 1))
    start = int(params.get("start", 0))
    length = int(params.get("length", 10))

    search = params.get("search[value]", "").strip()
    order_col_index = params.get("order[0][column]", "0")
    order_dir = params.get("order[0][dir]", "asc")

    col_data_key = params.get(f"columns[{order_col_index}][data]", "txn_date")

    if length > 200:
        length = 200

    return await datatable_query(
        db,
        draw=draw,
        start=start,
        length=length,
        search=search,
        order_column=col_data_key,
        order_dir=order_dir,
        biller=biller,
        from_date=from_date,
        to_date=to_date,
        due_status=due_status,
        due_from=due_from,
        due_to=due_to,
        status=status,
    )


@router.get("/api/records/billers")
async def list_billers(db: AsyncSession = Depends(get_db), _: UserAccount = Depends(require_owner_or_admin)):
    return {"billers": await get_distinct_billers(db)}


@router.get("/api/admin/users")
async def list_users(db: AsyncSession = Depends(get_db), _: UserAccount = Depends(require_owner_or_admin)):
    result = await db.execute(
        select(UserAccount)
        .where(UserAccount.role.in_(["encoder", "customer"]))
        .order_by(UserAccount.created_at.desc(), UserAccount.id.desc())
    )
    users = result.scalars().all()
    return {
        "users": [
            {
                "id": u.id,
                "first_name": u.first_name,
                "last_name": u.last_name,
                "phone": u.phone,
                "role": u.role,
                "created_at": u.created_at.isoformat() if u.created_at else "",
                # What an encoder may do at the register besides shop sales (Settings → Encoder Access).
                "access": [label for key, label in REGISTER_RIGHTS.items() if key in parse_rights(u.register_rights)]
                if u.role == "encoder" else [],
            }
            for u in users
        ]
    }


@router.get("/api/admin/record-audit")
async def list_record_audit_logs(
    limit: int = Query(default=200, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    result = await db.execute(
        select(RecordAuditLog)
        .order_by(RecordAuditLog.created_at.desc(), RecordAuditLog.id.desc())
        .limit(limit)
    )
    logs = result.scalars().all()
    return {
        "logs": [
            {
                "id": item.id,
                "record_id": item.record_id,
                "actor_name": item.actor_name or "",
                "actor_role": item.actor_role or "",
                "action": item.action,
                "channel": item.channel,
                "status": item.status,
                "detail": item.detail or "",
                "created_at": item.created_at.isoformat() if item.created_at else "",
            }
            for item in logs
        ]
    }


@router.post("/api/admin/users")
async def upsert_user(
    payload: AdminUserCreate,
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    role = payload.role.strip().lower()
    if role not in {"encoder", "customer"}:
        raise HTTPException(status_code=400, detail="Role must be encoder or customer")

    phone = normalize_phone(payload.phone)
    if not validate_phone(phone):
        raise HTTPException(status_code=400, detail="Please enter a valid phone number")
    pin_ok, pin_error = validate_pin_policy(payload.pin)
    if not pin_ok:
        raise HTTPException(status_code=400, detail=pin_error or "Invalid PIN")

    first_name = _normalize_text(payload.first_name)
    last_name = _normalize_text(payload.last_name)
    if not first_name or not last_name:
        raise HTTPException(status_code=400, detail="First name and last name are required")

    existing = await db.execute(select(UserAccount).where(UserAccount.phone == phone))
    user = existing.scalar_one_or_none()
    pin_hash, pin_salt = hash_pin(payload.pin)
    if user is not None:
        if user.role == "admin":
            raise HTTPException(status_code=400, detail="Phone already belongs to an admin")
        user.first_name = first_name
        user.last_name = last_name
        user.role = role
        user.pin_hash = pin_hash
        user.pin_salt = pin_salt
        user.updated_at = clock.now()
    else:
        user = UserAccount(
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            pin_hash=pin_hash,
            pin_salt=pin_salt,
            role=role,
        )

    db.add(user)
    await db.commit()
    await db.refresh(user)
    return {
        "id": user.id,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "phone": user.phone,
        "role": user.role,
    }


@router.get("/api/records/biller-charges")
async def list_biller_charges(
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_data_entry_access),
):
    charges = await get_biller_charges(db)
    return {"biller_charges": charges, "bill_charge_extra": charges.extra_rule()}


@router.get("/api/customers/lookup")
async def lookup_customer(
    account: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_data_entry_access),
):
    """Lookup by account only (unique). Returns biller, name, phone to prefill. 404 if account does not exist."""
    customer = await get_customer_by_account(db, account)
    if not customer:
        raise HTTPException(status_code=404, detail="Account does not exist")
    return {
        "account": customer.account,
        "biller": customer.biller or "",
        "customer_name": customer.customer_name or "",
        "phone": customer.phone or "",
    }


@router.get("/api/customers")
async def list_customer_accounts(
    biller: Optional[str] = Query(default=None),
    query: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_data_entry_access),
):
    customers = await list_customers(
        db,
        biller=biller,
        query=query,
        limit=limit,
    )
    return {
        "items": [
            {
                "account": item.account,
                "biller": item.biller or "",
                "customer_name": item.customer_name or "",
                "phone": item.phone or "",
            }
            for item in customers
        ]
    }


@router.get("/api/records/by-account/{account}")
async def lookup_by_account(
    account: str,
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_data_entry_access),
):
    record = await find_latest_by_account(db, account.strip())
    if not record:
        raise HTTPException(status_code=404, detail="Account not found")

    return {
        "account": record.account,
        "biller": record.biller,
        "customer_name": record.customer_name,
        "cp_number": record.cp_number,
        "due_date": record.due_date.isoformat() if record.due_date else "",
    }


@router.get("/api/records/mine")
async def get_my_transactions(
    from_date: Optional[date] = Query(default=None),
    to_date: Optional[date] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_data_entry_access),
):
    """Payments the signed-in user entered; defaults to today."""
    end = to_date or clock.today()
    start = from_date or end
    if start > end:
        raise HTTPException(status_code=400, detail="From date must be on or before To date")
    return await my_transactions(db, user_id=current_user.id, from_date=start, to_date=end)


@router.get("/api/records/{record_id}", response_model=RecordResponse)
async def get_record_endpoint(
    record_id: int,
    db: AsyncSession = Depends(get_db),
    _: UserAccount = Depends(require_owner_or_admin),
):
    return await get_record(db, record_id)


@router.get("/api/records/{record_id}/receipt", response_class=HTMLResponse)
async def receipt_page(
    record_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_data_entry_access),
):
    record = await get_record(db, record_id)
    return await _receipts_response(request, db, current_user, [record])


@router.get("/api/receipts/bills", response_class=HTMLResponse)
async def bills_receipt_page(
    request: Request,
    ids: str = Query(..., description="Bill record ids, comma-separated"),
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_data_entry_access),
):
    """Several bills paid together (shop register): one receipt per bill, printed as one job."""
    try:
        record_ids = [int(part) for part in ids.split(",") if part.strip()]
    except ValueError:
        raise HTTPException(status_code=400, detail="Bill ids must be numbers")
    if not record_ids or len(record_ids) > 50:
        raise HTTPException(status_code=400, detail="Give 1 to 50 bill ids")
    records = [await get_record(db, record_id) for record_id in record_ids]
    return await _receipts_response(request, db, current_user, records)


async def _receipts_response(
    request: Request, db: AsyncSession, current_user: UserAccount, records: list, payment: Optional[dict] = None
):
    business_profile = await _get_receipt_business_profile(db, current_user)
    try:
        copies = int(request.query_params.get("copies") or receipt_copies(business_profile))
    except ValueError:
        copies = receipt_copies(business_profile)
    return templates.TemplateResponse(
        request,
        "receipt.html",
        {
            "records": records,
            "copies": min(max(copies, 1), MAX_RECEIPT_COPIES),
            "business_profile": business_profile,
            "receipt_settings": _build_receipt_settings(business_profile),
            "payment": payment,
            "statement_left": await statement_left(db, records),
        },
    )


async def prepare_new_record(db: AsyncSession, payload: RecordCreate, current_user: UserAccount) -> dict:
    """Check a new bill as entered by current_user and return the payload for build_record/create_record."""
    payload.payment_method = _validate_payment_method(payload.payment_method, CUSTOMER_PAYMENT_METHODS)
    if payload.personal:
        if current_user.role != "admin" and not await is_business_owner(db, current_user.id):
            raise HTTPException(status_code=403, detail="Only an admin can enter a personal bill.")
        if payload.personal == "shop":
            # Nothing is received from anyone.
            payload.payment_method = None
            payload.confirmation_reference = None
    if payload.personal != "shop" and payload.payment_method is None:
        # Money was received, so how it was paid is needed (End of day counts bills by it).
        raise HTTPException(status_code=400, detail="Select the mode of payment.")

    if payload.txn_datetime is None:
        payload.txn_datetime = clock.now()
    if payload.txn_date is None:
        payload.txn_date = payload.txn_datetime.date()

    if payload.due_date is None:
        raise HTTPException(status_code=400, detail="Due date is required")

    if payload.bill_amt <= 0:
        raise HTTPException(status_code=400, detail="Bill amount is required")
    payload.cp_number = normalize_cp_number(payload.cp_number)
    if not _is_valid_cp_number(payload.cp_number):
        raise HTTPException(status_code=400, detail="CP number must be exactly 11 digits")
    account_error = await check_account_for_biller(db, payload.account, payload.biller)
    if account_error:
        raise HTTPException(status_code=400, detail=account_error)
    if payload.statement_amt:
        if payload.statement_amt <= payload.bill_amt:
            raise HTTPException(status_code=400, detail="The whole statement must be more than the amount paid now")
        error = await check_part_payment(db, payload.biller, payload.account, payload.statement_amt, payload.bill_amt)
        if error:
            raise HTTPException(status_code=400, detail=error)
    else:
        payload.statement_amt = None

    initial_payload = payload.model_dump()
    initial_payload["processed_by_user_id"] = current_user.id
    initial_payload["created_by_user_id"] = current_user.id
    return initial_payload


async def finish_new_record(db: AsyncSession, record, current_user: UserAccount, channel: str = "web") -> None:
    """After a new bill is saved: remember the customer, log it, and text the customer a confirmation."""
    await upsert_customer_from_record(
        db,
        account=record.account,
        biller=record.biller,
        customer_name=record.customer_name,
        phone=record.cp_number or "",
        txn_date=record.txn_date,
    )
    await _log_record_audit(
        db,
        action="create",
        status="success",
        current_user=current_user,
        channel=channel,
        record_id=record.id,
        detail=(
            f"reference={record.reference or '-'}, "
            f"payment_channel={record.payment_channel or '-'}"
        ),
    )
    if not comms_enabled():
        return  # customer confirmations are off (COMMS_ENABLED): nothing sent, nothing logged
    if _is_valid_cp_number(record.cp_number):
        eta = _posting_eta_for_channel(record.payment_channel)
        message = _build_confirmation_message(
            customer_name=record.customer_name or "CUSTOMER",
            biller=record.biller or "-",
            total=float(record.total or 0),
            reference=record.reference or "-",
            payment_channel=record.payment_channel,
            posting_eta=eta,
        )
        try:
            dispatch = get_confirmation_service().send_confirmation(
                phone=record.cp_number,
                message=message,
                preferred_channel="sms",
            )
            await _log_record_audit(
                db,
                action="notify_customer",
                status="success",
                current_user=current_user,
                channel=dispatch.channel,
                record_id=record.id,
                detail=(
                    f"provider={dispatch.provider}, message_id={dispatch.message_id}, "
                    f"posting_eta={eta}, phone={record.cp_number}"
                ),
            )
        except Exception as exc:  # pragma: no cover - best effort notification
            await _log_record_audit(
                db,
                action="notify_customer",
                status="failed",
                current_user=current_user,
                channel="sms",
                record_id=record.id,
                detail=str(exc),
            )
    else:
        await _log_record_audit(
            db,
            action="notify_customer",
            status="skipped",
            current_user=current_user,
            channel="sms",
            record_id=record.id,
            detail="cp_number_missing_or_invalid",
        )


@router.post("/api/records", response_model=RecordResponse, status_code=201)
async def create_record_endpoint(
    payload: RecordCreate,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_data_entry_access),
):
    from app import rights

    await rights.require(db, current_user, {"bills"})
    record = await create_record(db, await prepare_new_record(db, payload, current_user))
    await finish_new_record(db, record, current_user)
    return record


@router.put("/api/records/{record_id}", response_model=RecordResponse)
async def update_record_endpoint(
    record_id: int,
    payload: RecordUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    if "due_date" in updates and updates["due_date"] is None:
        raise HTTPException(status_code=400, detail="Due date is required")
    if "cp_number" in updates:
        updates["cp_number"] = normalize_cp_number(updates.get("cp_number"))
    if "cp_number" in updates and not _is_valid_cp_number(updates.get("cp_number")):
        raise HTTPException(status_code=400, detail="CP number must be exactly 11 digits")
    if "payment_method" in updates:
        updates["payment_method"] = _validate_payment_method(
            updates.get("payment_method"), PROCESSING_PAYMENT_METHODS
        )
    # Check the account format only when the account or biller changes, so older records stay editable.
    current = await get_record(db, record_id)
    new_account = str(updates.get("account", current.account) or "").strip().upper()
    new_biller = str(updates.get("biller", current.biller) or "").strip().upper()
    if new_account != str(current.account or "").upper() or new_biller != str(current.biller or "").upper():
        account_error = await check_account_for_biller(db, new_account, new_biller)
        if account_error:
            raise HTTPException(status_code=400, detail=account_error)
    if updates.get("statement_amt"):
        bill_amt = float(updates.get("bill_amt", current.bill_amt) or 0)
        if updates["statement_amt"] <= bill_amt:
            raise HTTPException(status_code=400, detail="The whole statement must be more than the amount paid now")
        error = await check_part_payment(db, new_biller, new_account, updates["statement_amt"], bill_amt, exclude_id=record_id)
        if error:
            raise HTTPException(status_code=400, detail=error)
    updates["processed_by_user_id"] = current_user.id

    record = await update_record(db, record_id, updates)
    await upsert_customer_from_record(
        db,
        account=record.account,
        biller=record.biller,
        customer_name=record.customer_name,
        phone=record.cp_number or "",
        txn_date=record.txn_date,
    )
    await _log_record_audit(
        db,
        action="update",
        status="success",
        current_user=current_user,
        channel="web",
        record_id=record_id,
        detail=(
            f"reference={record.reference or '-'}, "
            f"payment_channel={record.payment_channel or '-'}"
        ),
    )
    return record


class BillPaymentIn(BaseModel):
    """A payment to the biller on a bill paid a part at a time."""

    amount: float = Field(gt=0)
    paid_on: Optional[date] = None
    reference: Optional[str] = Field(default=None, max_length=120)
    channel: Optional[str] = Field(default=None, max_length=32)


@router.get("/api/records/{record_id}/payments")
async def list_bill_payments_endpoint(
    record_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    """The bill's payments to the biller, what the biller is owed and the balance."""
    record = await get_record(db, record_id)
    if await settle_fully_paid(db, [record_id]):
        await db.commit()
    return {**payments_summary(record, await bill_payments(db, record_id)), "payment_reference": record.payment_reference or "",
            "payment_channel": record.payment_channel or ""}


@router.post("/api/records/{record_id}/payments")
async def add_bill_payment_endpoint(
    record_id: int,
    payload: BillPaymentIn,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    """Pay part of the bill to the biller: the balance goes down; the bill stays Pending until it's all paid."""
    record = await get_record(db, record_id)
    old_reference = record.payment_reference
    summary = await add_bill_payment(
        db, record, amount=payload.amount, paid_on=payload.paid_on, reference=payload.reference,
        channel=await _checked_channel(db, payload.channel), user_id=current_user.id,
    )
    await db.commit()
    await _log_record_audit(
        db, action="biller_payment", status="success", current_user=current_user, channel="web", record_id=record_id,
        detail=(f"reference={record.reference or '-'}, paid={payload.amount:,.2f}, balance={summary['balance']:,.2f}"
                + (f", old payment_reference={old_reference}" if old_reference and old_reference != record.payment_reference else "")),
    )
    return {**summary, "payment_reference": record.payment_reference or "",
            "payment_channel": record.payment_channel or ""}


class PaymentCorrectionIn(BaseModel):
    """What really happened when a processed bill was paid to the biller (BPS-335)."""

    paid_at: datetime
    channel: str = Field(min_length=1, max_length=32)
    payout: float = Field(gt=0, lt=10_000_000)  # what left the shop: the bill plus any late charge or fee paid with it
    payment_reference: Optional[str] = Field(default=None, max_length=120)
    reason: str = Field(min_length=5, max_length=300)


@router.post("/api/records/{record_id}/payment-correction")
async def correct_payment_endpoint(
    record_id: int,
    payload: PaymentCorrectionIn,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    """
    Correct a processed bill's payment to the biller: when it was really paid, from which channel and how much left
    (e.g. a reference typed by mistake stamped the wrong day, and it was paid later with a late charge). End of day and
    the channel balances follow these fields, so both days come out right. The old and new values and the reason go
    to the audit log, and the reason to the bill's notes.
    """
    record = await get_record(db, record_id)
    if await bill_payments(db, record_id):
        raise HTTPException(status_code=400, detail="This bill is paid to the biller a part at a time: change its payments instead")
    reference = (payload.payment_reference or "").strip() or (record.payment_reference or "").strip()
    if not reference:
        raise HTTPException(status_code=400, detail="Type the biller's payment reference: only a processed bill can be corrected")
    paid_at = payload.paid_at.replace(tzinfo=None, microsecond=0)
    if paid_at > clock.now():
        raise HTTPException(status_code=400, detail="The date paid can't be in the future")
    if record.txn_datetime and paid_at < record.txn_datetime.replace(microsecond=0):
        raise HTTPException(status_code=400, detail="The date paid can't be before the customer paid the bill")
    channel = await _checked_channel(db, payload.channel)
    reason = payload.reason.strip()
    before = (f"{record.settled_at:%Y-%m-%d %H:%M}" if record.settled_at else "-", record.payment_channel or "-",
              f"{record.biller_payout:,.2f}" if record.biller_payout is not None else "-", record.payment_reference or "-")
    record.payment_reference = reference
    record.settled_at = paid_at
    record.payment_channel = channel
    record.biller_payout = round(payload.payout, 2)
    note = f"PAYMENT CORRECTED {clock.today():%m/%d/%Y}: {reason}"
    notes = f"{record.notes.strip()} | {note}" if (record.notes or "").strip() else note
    if len(notes) > 500:  # the notes hold 500 characters
        raise HTTPException(status_code=400, detail="The bill's notes are too long to add this reason: shorten the notes or the reason")
    record.notes = notes
    record.updated_at = clock.now()
    db.add(record)
    await db.commit()
    await _log_record_audit(
        db, action="payment_correction", status="success", current_user=current_user, channel="web", record_id=record_id,
        # The audit row holds 255 characters: the changes first, then as much of the reason as fits (all of it is in the notes).
        detail=(f"paid {before[0]}→{paid_at:%Y-%m-%d %H:%M}; channel {before[1]}→{channel}; payout {before[2]}→"
                f"{payload.payout:,.2f}; ref {before[3]}→{reference}; reason: {reason}")[:255],
    )
    return RecordResponse.model_validate(await get_record(db, record_id))


@router.delete("/api/records/{record_id}/payments/{payment_id}")
async def delete_bill_payment_endpoint(
    record_id: int,
    payment_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    """Remove a payment entered by mistake."""
    record = await get_record(db, record_id)
    summary = await delete_bill_payment(db, record, payment_id)
    await db.commit()
    await _log_record_audit(
        db, action="biller_payment_delete", status="success", current_user=current_user, channel="web",
        record_id=record_id, detail=f"reference={record.reference or '-'}, payment_id={payment_id}",
    )
    return {**summary, "payment_reference": record.payment_reference or "",
            "payment_channel": record.payment_channel or ""}


@router.delete("/api/records/{record_id}", status_code=204)
async def delete_record_endpoint(
    record_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    try:
        record = await get_record(db, record_id)
        reference = record.reference or "-"
        await delete_record(db, record_id)
        await _log_record_audit(
            db,
            action="delete",
            status="success",
            current_user=current_user,
            channel="api",
            record_id=record_id,
            detail=f"reference={reference}",
        )
        return None
    except HTTPException as exc:
        await _log_record_audit(
            db,
            action="delete",
            status="failed",
            current_user=current_user,
            channel="api",
            record_id=record_id,
            detail=str(exc.detail),
        )
        raise


@router.post("/api/records/import-csv")
async def import_csv_endpoint(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    try:
        if not file.filename.lower().endswith(".csv"):
            raise HTTPException(status_code=400, detail="Please upload a CSV file")

        file_bytes = await file.read()
        try:
            result = await import_csv_records(
                db,
                file_bytes,
                processed_by_user_id=current_user.id,
                source_filename=file.filename,
            )
        except ImportFormatError as exc:
            raise HTTPException(status_code=400, detail=f"{exc} Fix the header row and import again.")
        except NoActiveBillerRulesError:
            raise HTTPException(
                status_code=400,
                detail="No active biller rules found. Add biller rules in Settings before importing records.",
            )
        await _log_record_audit(
            db,
            action="import_csv",
            status="success",
            current_user=current_user,
            channel="csv_upload",
            detail=(
                f"created={result.get('created', 0)}, "
                f"duplicates={result.get('duplicates', 0)}, "
                f"skipped={result.get('skipped', 0)}, "
                f"raw_logged={result.get('raw_logged', 0)}, "
                f"batch={result.get('import_batch_id', '')}"
            ),
        )
        return result
    except HTTPException as exc:
        await _log_record_audit(
            db,
            action="import_csv",
            status="failed",
            current_user=current_user,
            channel="csv_upload",
            detail=str(exc.detail),
        )
        raise
