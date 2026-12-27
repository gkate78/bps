import html
import time
from datetime import date
from app import clock
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from pos.auth_adapter import User, get_current_user, page_admin, page_user, pin_matches
from app.auth import is_business_owner
from app import rights
from app.controllers.bill_controller import double_payment_reminders, get_distinct_billers, open_statement, statement_left
from app.models import UserAccount
from pos import button_images, icons
from pos.controllers import bill_checkout_controller as bills
from pos.controllers import draft_controller as drafts
from pos.controllers import parked_controller as parked
from pos.controllers import sale_controller as sales
from pos.controllers import stock_controller
from pos.controllers import suggest_controller as suggest
from pos.controllers.settings_controller import get_fee_schedule, get_settings, receipt_business, list_networks, list_services, list_wallets
from pos.database import get_db
from pos.fees import FeeError, load_cost, max_load_deducted, quote_load, quote_personal_load, quote_personal_wallet, quote_wallet
from pos.models import PosButtonImage, PosWallet
from pos.money import MoneyError, to_cents
from pos.schemas import BalancePaymentIn, BillsCheckoutIn, JobStatusIn, ParkIn, SaleIn, VoidIn, WalletTxnIn
from pos.templating import templates

router = APIRouter(prefix="/pos")

# Only a signed-in admin can void, confirming with their own PIN.
# Wrong PINs on void, per signed-in user: (failures, blocked_until). Stops PIN guessing at the counter.
VOID_PIN_MAX_FAILURES = 5
VOID_PIN_BLOCK_SECONDS = 15 * 60
_void_pin_failures: dict[int, tuple[int, float]] = {}


def _bad_request(exc: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@router.get("", response_class=HTMLResponse, include_in_schema=False)
async def register_page(request: Request, user: User = Depends(page_user), db: AsyncSession = Depends(get_db)):
    shop_labels = icons.label_style((await get_settings(db)).button_labels)
    return templates.TemplateResponse(
        request,
        "pos/register.html",
        {
            "user": user,
            "active": "register",
            "services": await list_services(db, active_only=True),
            "networks": await list_networks(db, active_only=True),
            "wallets": await list_wallets(db, active_only=True),
            "billers": await get_distinct_billers(db),
            # Personal bills: admins and the business owner, as on the entry form.
            "bills_personal": user.role == "admin" or await is_business_owner(db, user.id),
            "low_stock": await stock_controller.low_stock(db),
            "rights": await rights.rights_for(db, user),
            "shop_labels": shop_labels,
            "labels": icons.label_style(shop_labels, user.button_labels),
            "button_images": await button_images.versions(db),
        },
    )


@router.get("/button-image/{key}", include_in_schema=False)
async def button_image(key: str, _: User = Depends(page_user), db: AsyncSession = Depends(get_db)) -> Response:
    """An uploaded button picture: a Paid with logo or a service's icon (BPS-333, BPS-337). The register's URL carries
    its version, so it can be cached for good."""
    row = await db.get(PosButtonImage, key)
    if row is None:
        return Response(status_code=404)
    return Response(content=row.data, media_type=row.mime,
                    headers={"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"})


class ButtonLabelsIn(BaseModel):
    labels: str = ""  # both, text, icon, or empty for the shop's setting


@router.post("/api/me/button-labels")
async def set_my_button_labels(
    payload: ButtonLabelsIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """What the register's buttons show for this user; empty follows the shop's setting (BPS-332)."""
    chosen = payload.labels.strip() or None
    if chosen is not None and chosen not in icons.LABEL_STYLES:
        raise HTTPException(status_code=400, detail="Choose text, icon or both")
    account = await db.get(UserAccount, user.id)
    account.button_labels = chosen
    db.add(account)
    await db.commit()
    shop = icons.label_style((await get_settings(db)).button_labels)
    return {"labels": icons.label_style(shop, chosen), "own": chosen}


@router.get("/api/quote/load")
async def load_quote(
    amount: str = Query(""),
    promo: bool = Query(False),
    wallet_id: Optional[int] = Query(None),
    personal: bool = Query(False),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        cents = to_cents(amount, field="Load amount")
        q = quote_personal_load(cents) if personal else quote_load(cents, promo, await get_fee_schedule(db))
    except (MoneyError, FeeError) as exc:
        raise _bad_request(exc)
    wallet = await db.get(PosWallet, wallet_id) if wallet_id else None
    return {
        "cost_cents": load_cost(q.load_cents, wallet.load_discount_bp) if wallet else q.load_cents,
        "load_cents": q.load_cents,
        "max_deducted_cents": max_load_deducted(q.load_cents),
        "priced_cents": q.priced_cents,
        "fee_cents": q.fee_cents,
        "total_cents": q.total_cents,
    }


@router.get("/api/quote/sale-cash-out")
async def sale_cash_out_quote(
    due: str = Query(""), sent: str = Query(""), _: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    """The cash-out part when a GCash/Maya-paid sale's customer sent more than the amount due."""
    try:
        q = sales.quote_sale_cash_out(to_cents(due), to_cents(sent), await get_fee_schedule(db))
    except (MoneyError, sales.PosError) as exc:
        raise _bad_request(exc)
    if not q:
        return {"amount_cents": 0, "fee_cents": 0, "give_cents": 0}
    return {"amount_cents": q.amount_cents, "fee_cents": q.fee_cents, "give_cents": q.give_cents}


@router.get("/api/quote/wallet")
async def wallet_quote(
    kind: str = Query("cash_in"),
    amount: str = Query(""),
    fee_mode: str = Query("deducted"),
    personal: str = Query(""),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        if personal in ("paid", "shop"):
            q = quote_personal_wallet(kind, to_cents(amount), from_shop=personal == "shop")
        else:
            q = quote_wallet(kind, to_cents(amount), fee_mode, await get_fee_schedule(db))
    except (MoneyError, FeeError) as exc:
        raise _bad_request(exc)
    return {
        "amount_cents": q.amount_cents,
        "fee_cents": q.fee_cents,
        "collect_cents": q.collect_cents,
        "give_cents": q.give_cents,
    }


@router.get("/api/suggest/service")
async def suggest_service(
    service_id: int = Query(...),
    q: str = Query(""),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await suggest.service_descriptions(db, service_id, q)


@router.get("/api/wallet-txns/claimed")
async def cash_out_claimed(
    reference: str = Query(""), _: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    """Checked while the cashier types a GCash/Maya reference no., before any cash is handed over."""
    used = await sales.used_reference(db, reference)
    return {"claimed": bool(used), "message": sales.used_message(sales.clean_text(reference, 60) or "", used) if used else ""}


@router.get("/api/suggest/mobile")
async def suggest_mobile(q: str = Query(""), _: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await suggest.mobiles(db, q)


LINE_RIGHTS = {"load": "load", "cash_in": "cash_in", "cash_out": "cash_out", "bill": "bills"}


@router.post("/api/sales")
async def create_sale(data: SaleIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    needed = {LINE_RIGHTS[line.kind] for line in data.lines if line.kind in LINE_RIGHTS}
    if (data.amount_sent or "").strip():
        needed.add("cash_out")  # paid by GCash/Maya with extra sent: the extra is a cash-out
    await rights.require(db, user, needed)
    try:
        sale = await sales.create_sale(db, data, user)
    except sales.PosError as exc:
        raise _bad_request(exc)
    await drafts.clear(db, user, "sale")  # saved: its unsaved copy mustn't come back
    cash_out = await sales.linked_cash_out(db, sale.id)
    linked = [] if sale.payment_method == "wallet" else await sales.linked_wallet_txns(db, sale.id)
    bills = await sales.linked_bills(db, sale.id)
    return {
        "wallet_txns": [{"txn_no": t.txn_no, "kind": t.kind, "amount_cents": t.amount_cents, "fee_cents": t.fee_cents,
                         "collect_cents": t.collect_cents, "give_cents": t.give_cents, "customer_mobile": t.customer_mobile}
                        for t in linked],
        "bill_ids": [b.id for b in bills],
        "bill_references": [b.reference for b in bills],
        "id": sale.id,
        "sale_no": sale.sale_no,
        "change_cents": sale.change_cents,
        "balance_cents": sale.balance_cents,
        "cash_out": {"txn_no": cash_out.txn_no, "amount_cents": cash_out.amount_cents, "fee_cents": cash_out.fee_cents,
                     "give_cents": cash_out.give_cents} if cash_out else None,
    }


@router.get("/api/bills/reminders")
async def bill_reminders(
    account: str = Query(""),
    phone: str = Query(""),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Earlier bills paid twice to the biller for this account or CP number, not yet all paid back by the customer
    (with how much was paid back so far and what's left)."""
    items = await double_payment_reminders(db, account=account, phone=phone)
    paid = await sales.paid_back_cents(db, [r["reference"] for r in items if r["reference"]])
    for r in items:
        r["paid_back_cents"] = paid.get(r["reference"], 0)
        r["left_cents"] = int(round(r["bill_amt"] * 100)) - r["paid_back_cents"]
    return [r for r in items if r["left_cents"] > 0]


@router.get("/api/bills/statement")
async def bill_open_statement(
    biller: str = Query(""),
    account: str = Query(""),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """A statement of this account paid a part at a time, with something still left on it (or null)."""
    return await open_statement(db, biller, account)


@router.get("/api/quote/bill")
async def bill_quote(
    biller: str = Query(""),
    account: str = Query(""),
    amount: str = Query(""),
    due_date: Optional[date] = Query(None),
    personal: bool = Query(False),
    late_charge: str = Query(""),
    statement: str = Query(""),
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Charges for one bill before it goes on the list; needs_rule when the biller has no rule yet."""
    try:
        return await bills.quote(
            db, biller=biller, account=account, amount=amount, due_date=due_date, personal=personal, late_charge=late_charge,
            statement_amt=statement,
        )
    except sales.PosError as exc:
        raise _bad_request(exc)


@router.post("/api/bills")
async def checkout_bills(data: BillsCheckoutIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Several bills paid together; each is saved to bill_records like one from the entry form."""
    await rights.require(db, user, {"bills"})
    try:
        result = await bills.checkout(db, data, user)
    except sales.PosError as exc:
        raise _bad_request(exc)
    await drafts.clear(db, user, "bills")
    return result


@router.post("/api/wallet-txns")
async def create_wallet_txn(
    data: WalletTxnIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    await rights.require(db, user, {data.kind})
    try:
        txn = await sales.create_wallet_txn(db, data, user)
    except sales.PosError as exc:
        raise _bad_request(exc)
    await drafts.clear(db, user, "wallet")
    return {"id": txn.id, "txn_no": txn.txn_no, "change_cents": txn.change_cents, "give_cents": txn.give_cents}


@router.get("/api/drafts")
async def list_drafts(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """This cashier's unsaved work, to put back on the screen when the register opens again."""
    return await drafts.list_drafts(db, user)


@router.put("/api/drafts")
async def keep_draft(data: ParkIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    try:
        await drafts.keep(db, data, user)
    except parked.ParkError as exc:
        raise _bad_request(exc)
    return {"ok": True}


@router.delete("/api/drafts/{kind}")
async def clear_draft(kind: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await drafts.clear(db, user, kind)
    return {"ok": True}


@router.get("/api/parked")
async def list_parked(_: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await parked.list_parked(db)


@router.post("/api/parked")
async def park(data: ParkIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    try:
        row = await parked.park(db, data, user)
    except parked.ParkError as exc:
        raise _bad_request(exc)
    await drafts.clear(db, user, data.kind)  # parked instead
    return {"id": row.id, "label": row.label}


@router.post("/api/parked/{parked_id}/resume")
async def resume_parked(parked_id: int, _: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await parked.take(db, parked_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Already resumed or discarded (maybe on another computer)")
    return result


@router.post("/api/parked/{parked_id}/discard")
async def discard_parked(parked_id: int, _: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await parked.take(db, parked_id)
    return {"ok": True}


async def _approve_void(db: AsyncSession, user: User, pin: str) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Only an admin can void")
    failures, blocked_until = _void_pin_failures.get(user.id, (0, 0.0))
    if blocked_until > time.time():
        raise HTTPException(status_code=429, detail="Too many wrong PINs. Try again in 15 minutes.")
    if not pin_matches(user, pin):
        failures += 1
        block = time.time() + VOID_PIN_BLOCK_SECONDS if failures >= VOID_PIN_MAX_FAILURES else 0.0
        _void_pin_failures[user.id] = (0 if block else failures, block)
        raise HTTPException(status_code=400, detail="PIN is not correct")
    _void_pin_failures.pop(user.id, None)
    return user


@router.post("/api/sales/{sale_id}/void")
async def void_sale(
    sale_id: int, data: VoidIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    sale, _ = await sales.get_sale(db, sale_id)
    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")
    admin = await _approve_void(db, user, data.admin_pin)
    try:
        await sales.void_record(db, sale, "sale", data.reason, admin, user)
    except sales.PosError as exc:
        raise _bad_request(exc)
    return {"ok": True}


@router.post("/api/wallet-txns/{txn_id}/void")
async def void_wallet_txn(
    txn_id: int, data: VoidIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    txn = await sales.get_wallet_txn(db, txn_id)
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    admin = await _approve_void(db, user, data.admin_pin)
    try:
        await sales.void_record(db, txn, "wallet_txn", data.reason, admin, user)
    except sales.PosError as exc:
        raise _bad_request(exc)
    return {"ok": True}


@router.post("/api/sales/{sale_id}/payments")
async def collect_balance(
    sale_id: int, data: BalancePaymentIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    try:
        payment = await sales.collect_balance(db, sale_id, data, user)
    except sales.PosError as exc:
        raise _bad_request(exc)
    return {
        "id": payment.id,
        "payment_no": payment.payment_no,
        "change_cents": payment.change_cents,
        "balance_cents": payment.balance_after_cents,
    }


@router.post("/api/sales/{sale_id}/job-status")
async def set_job_status(
    sale_id: int, data: JobStatusIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    try:
        await sales.set_job_status(db, sale_id, data.status, user)
    except sales.PosError as exc:
        raise _bad_request(exc)
    return {"ok": True}


@router.post("/api/payments/{payment_id}/void")
async def void_payment(
    payment_id: int, data: VoidIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    payment = await sales.get_payment(db, payment_id)
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    admin = await _approve_void(db, user, data.admin_pin)
    try:
        await sales.void_record(db, payment, "sale_payment", data.reason, admin, user)
    except sales.PosError as exc:
        raise _bad_request(exc)
    return {"ok": True}


async def _cashier_name(db: AsyncSession, user_id: int) -> str:
    found = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    return found.first_name if found else ""


def _bills_payment(sale, bills: list) -> Optional[dict]:
    """How a sale of only bills was paid, for each bill's receipt: the one payment for all of them."""
    if sale.payment_method == "shop":
        return None  # from shop funds: nothing received (the bill receipt says so)
    total = sum(int(round(float(b.total or 0) * 100)) for b in bills)
    payment = {"sale_no": sale.sale_no, "count": len(bills), "total_cents": total, "parts": [], "cash_cents": None}
    if sale.payment_method in ("wallet", "bank"):
        payment["parts"].append((f"PAID VIA {sale.pay_wallet_name}", total, sale.payment_reference))
    else:
        if sale.split_cents:
            payment["parts"].append((f"PAID VIA {sale.split_wallet_name}", sale.split_cents, sale.split_reference))
        payment["cash_cents"], payment["change_cents"] = sale.cash_cents, sale.change_cents
    return payment


def _voided_page(no: str) -> HTMLResponse:
    """A voided transaction's receipt is not reprinted (it would look like a valid receipt)."""
    return HTMLResponse(
        f"<!doctype html><meta charset='utf-8'><title>Voided</title>"
        f"<p style='font-family:sans-serif;padding:16px'>{html.escape(no or '')} was voided. Its receipt can't be reprinted.</p>",
        status_code=409,
    )


@router.get("/receipt/sale/{sale_id}", response_class=HTMLResponse, include_in_schema=False)
async def sale_receipt(
    request: Request, sale_id: int, user: User = Depends(page_user), db: AsyncSession = Depends(get_db)
):
    sale, lines = await sales.get_sale(db, sale_id)
    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")
    if sale.status == "voided":
        return _voided_page(sale.sale_no)
    # Bills, cash-ins and cash-outs paid together with the sale; the cash-out of "Amount sent" is shown on its own.
    bills = await sales.linked_bills(db, sale.id)
    # Cash-in/cash-out items are only in cash sales; a GCash/Maya-paid sale's cash-out is its "Amount sent" extra.
    by_wallet = sale.payment_method == "wallet"
    wallet_txns = [] if by_wallet else await sales.linked_wallet_txns(db, sale.id)
    cash_out = await sales.linked_cash_out(db, sale.id) if by_wallet else None
    if bills and not lines and not wallet_txns and not cash_out:
        # Only bills: just each bill's own receipt (the copies set in Admin Settings), as from the Bills tab, no sale receipt.
        from app.routes.bill_routes import _receipts_response

        return await _receipts_response(request, db, user, bills, payment=_bills_payment(sale, bills))
    grand_total = (
        sale.total_cents
        + sum(int(round(float(b.total or 0) * 100)) for b in bills)
        + sum(t.collect_cents - t.give_cents for t in wallet_txns)
    )
    from app.routes.bill_routes import _build_receipt_settings, _get_receipt_business_profile, receipt_copies

    profile = await _get_receipt_business_profile(db, user) if bills else None
    return templates.TemplateResponse(
        request,
        "pos/receipt_sale.html",
        {
            "sale": sale,
            "lines": lines,
            "cash_out": cash_out,
            "wallet_txns": wallet_txns,
            "bills": bills,
            "grand_total_cents": grand_total,
            "business_profile": profile,
            "receipt_settings": _build_receipt_settings(profile) if bills else None,
            "bill_copies": receipt_copies(profile),
            "payment": {"with_sale": True, "sale_no": sale.sale_no},  # on each bill's own receipt
            "statement_left": await statement_left(db, bills),
            "settings": await get_settings(db),
            "business": await receipt_business(db),
            "cashier": await _cashier_name(db, sale.cashier_user_id),
        },
    )


@router.get("/receipt/wallet/{txn_id}", response_class=HTMLResponse, include_in_schema=False)
async def wallet_receipt(
    request: Request, txn_id: int, _: User = Depends(page_user), db: AsyncSession = Depends(get_db)
):
    txn = await sales.get_wallet_txn(db, txn_id)
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if txn.status == "voided":
        return _voided_page(txn.txn_no)
    return templates.TemplateResponse(
        request,
        "pos/receipt_wallet.html",
        {"txn": txn, "settings": await get_settings(db),
            "business": await receipt_business(db), "cashier": await _cashier_name(db, txn.cashier_user_id)},
    )


@router.get("/receipt/payment/{payment_id}", response_class=HTMLResponse, include_in_schema=False)
async def payment_receipt(
    request: Request, payment_id: int, _: User = Depends(page_user), db: AsyncSession = Depends(get_db)
):
    payment = await sales.get_payment(db, payment_id)
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    sale, lines = await sales.get_sale(db, payment.sale_id)
    if payment.status == "voided" or sale.status == "voided":
        return _voided_page(payment.payment_no if payment.status == "voided" else sale.sale_no)
    return templates.TemplateResponse(
        request,
        "pos/receipt_payment.html",
        {
            "payment": payment,
            "sale": sale,
            "lines": lines,
            "previously_paid_cents": sale.total_cents - payment.balance_after_cents - payment.amount_cents,
            "settings": await get_settings(db),
            "business": await receipt_business(db),
            "cashier": await _cashier_name(db, payment.cashier_user_id),
        },
    )


@router.get("/jobs", response_class=HTMLResponse, include_in_schema=False)
async def jobs_page(
    request: Request,
    show: str = "open",
    q: str = "",
    user: User = Depends(page_user),
    db: AsyncSession = Depends(get_db),
):
    show = show if show in ("open", "completed", "all") else "open"
    return templates.TemplateResponse(
        request,
        "pos/jobs.html",
        {
            "user": user,
            "active": "jobs",
            "rows": await sales.list_job_orders(db, show, q),
            "show": show,
            "q": q,
            "today": clock.today(),
            "wallets": await list_wallets(db, active_only=True),
        },
    )


def _parse_range(start: Optional[str], end: Optional[str]) -> tuple[date, date]:
    today = clock.today()
    try:
        start_d = date.fromisoformat(start) if start else today
    except ValueError:
        start_d = today
    try:
        end_d = date.fromisoformat(end) if end else start_d
    except ValueError:
        end_d = start_d
    if end_d < start_d:
        start_d, end_d = end_d, start_d
    return start_d, end_d


@router.get("/sales", response_class=HTMLResponse, include_in_schema=False)
async def sales_page(
    request: Request,
    start: Optional[str] = None,
    end: Optional[str] = None,
    kind: str = "all",
    q: str = "",
    user: User = Depends(page_user),
    db: AsyncSession = Depends(get_db),
):
    start_d, end_d = _parse_range(start, end)
    kind = kind if kind in ("all", "shop", "wallet") else "all"
    # Encoders see only the transactions they rang up; admins see everyone's.
    cashier_id = None if user.role == "admin" else user.id
    rows = await sales.list_transactions(db, start_d, end_d, kind, q, cashier_id)
    return templates.TemplateResponse(
        request,
        "pos/sales.html",
        {"user": user, "active": "sales", "rows": rows, "start": start_d, "end": end_d, "kind": kind, "q": q},
    )


@router.get("/summary", response_class=HTMLResponse, include_in_schema=False)
async def summary_page(
    request: Request,
    start: Optional[str] = None,
    end: Optional[str] = None,
    user: User = Depends(page_admin),
    db: AsyncSession = Depends(get_db),
):
    start_d, end_d = _parse_range(start, end)
    summary = await sales.day_summary(db, start_d, end_d)
    wallets = await list_wallets(db)
    active_wallets = [w for w in wallets if w.is_active]
    await sales.add_bills(db, summary, start_d, end_d, active_wallets)  # as End of day
    # A row per day (up to two months), per month (up to three years) or per year, counted the same way.
    by, periods = report_periods(start_d, end_d)
    breakdown = []
    if len(periods) > 1:
        for label, a, b in periods:
            part = await sales.day_summary(db, a, b)
            await sales.add_bills(db, part, a, b, active_wallets)
            breakdown.append((label, a, b, part))
    return templates.TemplateResponse(
        request,
        "pos/summary.html",
        {"user": user, "active": "summary", "s": summary, "start": start_d, "end": end_d, "wallets": wallets,
         "by": by, "breakdown": breakdown, "pending": await pending_bills(db, start_d, end_d),
         "quick": quick_ranges(clock.today())},
    )


def report_periods(start: date, end: date) -> tuple[str, list[tuple[str, date, date]]]:
    """Reports' breakdown: by day for up to 62 days, by month for up to three years, otherwise by year."""
    from datetime import timedelta

    days = (end - start).days + 1
    if days <= 62:
        return "day", [((start + timedelta(n)).strftime("%a %m/%d"), start + timedelta(n), start + timedelta(n))
                       for n in range(days)]
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    out = []
    if months <= 36:
        y, m = start.year, start.month
        for _ in range(months):
            first = date(y, m, 1)
            nxt = date(y + (m == 12), m % 12 + 1, 1)
            out.append((first.strftime("%b %Y"), max(first, start), min(nxt - timedelta(1), end)))
            y, m = nxt.year, nxt.month
        return "month", out
    return "year", [(str(y), max(date(y, 1, 1), start), min(date(y, 12, 31), end)) for y in range(start.year, end.year + 1)]


def quick_ranges(today: date) -> list[tuple[str, date, date]]:
    from datetime import timedelta

    return [
        ("Today", today, today),
        ("Yesterday", today - timedelta(1), today - timedelta(1)),
        ("This week", today - timedelta(today.weekday()), today),
        ("This month", today.replace(day=1), today),
        ("Last month", (today.replace(day=1) - timedelta(1)).replace(day=1), today.replace(day=1) - timedelta(1)),
        ("This year", today.replace(month=1, day=1), today),
    ]


async def pending_bills(db: AsyncSession, start: date, end: date) -> tuple[int, int]:
    """Bills taken in the period not yet paid to the biller (no payment reference): how many, and their bill amounts."""
    from sqlalchemy import func, or_

    from app.models import BillRecord

    count, amount = (await db.execute(
        select(func.count(), func.coalesce(func.sum(BillRecord.bill_amt), 0)).where(
            BillRecord.txn_date >= start, BillRecord.txn_date <= end,
            or_(BillRecord.payment_reference.is_(None), func.trim(BillRecord.payment_reference) == ""),
        )
    )).one()
    return int(count), int(round(float(amount or 0) * 100))



@router.post("/api/backup")
async def backup_now(user: User = Depends(get_current_user)):
    """The header's Back up now, for every staff member: a database copy on this computer and the Google Sheet."""
    from pos.controllers import gsheets_controller as gsheets

    ok, message = await gsheets.backup_now(user.id)
    return {"ok": ok, "message": message}
