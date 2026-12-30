"""
The owner's Taxes page (BPS-342, DEC-127): BIR deadlines by rule each year, a log of what was filed and paid with its
files, and each quarter's gross receipts from BPS with the percentage tax and the 8% option worked out as a guide.

Only the business owner (business_profiles.admin_user_id) can open it, and only after turning it on in Settings;
everyone else, other admins included, gets "Not found", as if it weren't there.
"""
from datetime import date
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app import branding, clock
from app.models import BusinessProfile
from pos import taxes
from pos.auth_adapter import User, page_user
from pos.controllers import sale_controller as sales
from pos.controllers.settings_controller import add_audit, list_wallets
from pos.controllers.sale_controller import clean_text
from pos.database import get_db
from pos.models import PosTaxFile, PosTaxFiling, PosTaxYear
from pos.money import MoneyError, to_cents
from pos.templating import templates

router = APIRouter(prefix="/pos/taxes")

FILE_MAX_BYTES = 5 * 1024 * 1024
FILE_KINDS = {"confirmation": "BIR confirmation", "receipt": "Payment receipt", "other": "Other"}
PAY_CHANNELS = ("LANDBANK Link.BizPortal", "Maya", "MyEG", "DBP PayTax", "UnionBank", "Bank (over the counter)",
                "No payment")


async def _profile(db: AsyncSession) -> Optional[BusinessProfile]:
    return (await db.execute(select(BusinessProfile).order_by(BusinessProfile.id).limit(1))).scalar_one_or_none()


async def owner(user: User = Depends(page_user), db: AsyncSession = Depends(get_db)) -> User:
    """The business owner, whatever their role; anyone else gets Not found."""
    profile = await _profile(db)
    if profile is None or profile.admin_user_id != user.id:
        raise HTTPException(status_code=404, detail="Not Found")
    return user


async def owner_with_page(user: User = Depends(owner), db: AsyncSession = Depends(get_db)) -> User:
    profile = await _profile(db)
    if not profile.tax_page:
        raise HTTPException(status_code=404, detail="Not Found")
    return user


def _plain(value: Optional[str], max_len: int) -> Optional[str]:
    """Trimmed and single-spaced, case kept (channel names and file names); None when blank."""
    return " ".join(str(value or "").split())[:max_len] or None


def _file_type(data: bytes) -> Optional[str]:
    """PDF, PNG, JPEG or WebP, recognised by the first bytes (not the file name)."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    return branding.logo_type(data)


def _back(request: Request, year: int, message: str = "", error: str = "", anchor: str = "") -> RedirectResponse:
    request.session["pos_flash"] = {"message": message, "error": error}
    return RedirectResponse(url=f"/pos/taxes?year={year}{'#' + anchor if anchor else ''}", status_code=303)


async def _choices(db: AsyncSession) -> dict[int, taxes.YearChoices]:
    rows = (await db.execute(select(PosTaxYear))).scalars().all()
    return {r.year: taxes.YearChoices(r.income_option, r.employees, r.expanded) for r in rows}


def _year(value) -> int:
    try:
        year = int(value)
    except (TypeError, ValueError):
        return clock.today().year
    return year if 2020 <= year <= 2100 else clock.today().year


async def _gross_by_quarter(db: AsyncSession, year: int, today: date) -> list[int]:
    """Each quarter's income as Reports counts it (services, load income, GCash/Maya fees, bills' service charges), up
    to today; quarters not started yet are left out."""
    wallets = [w for w in await list_wallets(db) if w.is_active]
    out = []
    for q in range(1, 5):
        start, end = taxes.quarter_dates(year, q)
        if start > today:
            break
        part = await sales.day_summary(db, start, min(end, today))
        await sales.add_bills(db, part, start, min(end, today), wallets)
        out.append(part.total_income_cents)
    return out


@router.post("/switch", include_in_schema=False)
async def switch(
    on: Optional[str] = Form(None),
    user: User = Depends(owner),
    db: AsyncSession = Depends(get_db),
):
    """Settings → the owner's Taxes page on or off. Turning it off hides it; nothing filed is deleted."""
    profile = await _profile(db)
    profile.tax_page = on is not None
    if profile.tax_page and profile.tax_tracking_from is None:
        profile.tax_tracking_from = clock.today()
    profile.updated_at = clock.now()
    db.add(profile)
    await db.commit()
    branding.set_owner(profile.admin_user_id, profile.tax_page)
    if profile.tax_page:
        return RedirectResponse(url="/pos/taxes", status_code=303)
    return RedirectResponse(url="/admin/settings?success=Taxes+page+turned+off", status_code=303)


@router.get("", response_class=HTMLResponse, include_in_schema=False)
async def taxes_page(
    request: Request,
    year: Optional[str] = None,
    user: User = Depends(owner_with_page),
    db: AsyncSession = Depends(get_db),
):
    today = clock.today()
    y = _year(year)
    profile = await _profile(db)
    choices = await _choices(db)
    filings = {(f.form, f.period): f for f in (await db.execute(select(PosTaxFiling))).scalars().all()}
    files: dict[int, list] = {}
    for f in (await db.execute(select(PosTaxFile.id, PosTaxFile.filing_id, PosTaxFile.kind, PosTaxFile.filename,
                                       PosTaxFile.size).order_by(PosTaxFile.id))).all():
        files.setdefault(f.filing_id, []).append(f)
    rows = []
    for d in taxes.deadlines(y, choices):
        filing = filings.get((d.form, d.period))
        rows.append({"d": d, "filing": filing, "files": files.get(filing.id, []) if filing else [],
                     "status": taxes.status(d, filing.filed_on if filing else None, today, profile.tax_tracking_from)})
    months = {}
    for row in rows:
        months.setdefault(row["d"].due.month, []).append(row)
    this_year = choices.get(y, taxes.YearChoices())
    figures = taxes.quarter_figures(y, await _gross_by_quarter(db, y, today))
    flash = request.session.pop("pos_flash", None) or {}
    return templates.TemplateResponse(
        request,
        "pos/taxes.html",
        {"user": user, "year": y, "today": today, "months": months, "month_names": taxes.MONTHS,
         "groups": taxes.GROUPS, "choices": this_year, "options": taxes.INCOME_OPTIONS, "figures": figures,
         "eight_limit": taxes.EIGHT_PERCENT_LIMIT_CENTS, "pay_channels": PAY_CHANNELS, "file_kinds": FILE_KINDS,
         "tracking_from": profile.tax_tracking_from, "counts": _counts(rows),
         "message": flash.get("message", ""), "error": flash.get("error", "")},
    )


def _counts(rows: list) -> dict:
    out = {"filed": 0, "overdue": 0, "soon": 0, "later": 0, "before": 0}
    for row in rows:
        out[row["status"]] += 1
    return out


@router.post("/year", include_in_schema=False)
async def save_year(
    request: Request,
    year: str = Form(...),
    income_option: str = Form(taxes.GRADUATED),
    employees: Optional[str] = Form(None),
    expanded: Optional[str] = Form(None),
    user: User = Depends(owner_with_page),
    db: AsyncSession = Depends(get_db),
):
    y = _year(year)
    if income_option not in taxes.INCOME_OPTIONS:
        return _back(request, y, error="Choose graduated rates or 8%", anchor="year")
    row = await db.get(PosTaxYear, y) or PosTaxYear(year=y)
    row.income_option = income_option
    row.employees = employees is not None
    row.expanded = expanded is not None
    row.updated_at = clock.now()
    db.add(row)
    await db.commit()
    return _back(request, y, message=f"{y} saved: {taxes.INCOME_OPTIONS[income_option]}", anchor="year")


@router.post("/filings", include_in_schema=False)
async def save_filing(
    request: Request,
    year: str = Form(...),
    form: str = Form(...),
    period: str = Form(...),
    filed_on: str = Form(""),
    amount: str = Form("0"),
    channel: str = Form(""),
    reference: str = Form(""),
    note: str = Form(""),
    user: User = Depends(owner_with_page),
    db: AsyncSession = Depends(get_db),
):
    """Mark a deadline filed, or change what was recorded for it."""
    y = _year(year)
    match = next((d for d in taxes.deadlines(y, await _choices(db)) if d.form == form and d.period == period), None)
    if match is None:
        return _back(request, y, error="That deadline isn't on this year's list")
    anchor = f"f-{form}-{period}"
    try:
        filed = date.fromisoformat(filed_on) if filed_on.strip() else clock.today()
    except ValueError:
        return _back(request, y, error="Filed on must be a date", anchor=anchor)
    if filed > clock.today():
        return _back(request, y, error="Filed on can't be in the future", anchor=anchor)
    try:
        paid = to_cents(amount or "0", field="Amount paid")
    except MoneyError as exc:
        return _back(request, y, error=str(exc), anchor=anchor)
    row = (await db.execute(select(PosTaxFiling).where(PosTaxFiling.form == form, PosTaxFiling.period == period))).scalar_one_or_none()
    row = row or PosTaxFiling(form=form, period=period, due_date=match.due, filed_on=filed, updated_by=user.id)
    row.due_date = match.due
    row.filed_on = filed
    row.amount_cents = paid
    row.channel = _plain(channel, 60)
    row.reference = clean_text(reference, 80) or None
    row.note = (note or "").strip()[:500] or None
    row.updated_by = user.id
    row.updated_at = clock.now()
    db.add(row)
    await db.flush()
    add_audit(db, "tax_filing", row.id, "save", user.id, {"form": form, "period": period})
    await db.commit()
    late = " (late: check the penalty)" if filed > match.due else ""
    return _back(request, y, message=f"{form} {period} filed {filed.isoformat()}{late}", anchor=anchor)


@router.post("/filings/{filing_id}/undo", include_in_schema=False)
async def undo_filing(
    request: Request,
    filing_id: int,
    year: str = Form(...),
    user: User = Depends(owner_with_page),
    db: AsyncSession = Depends(get_db),
):
    """Not filed after all: removes the record and its files."""
    y = _year(year)
    row = await db.get(PosTaxFiling, filing_id)
    if row is None:
        return _back(request, y, error="Not found")
    for f in (await db.execute(select(PosTaxFile).where(PosTaxFile.filing_id == row.id))).scalars().all():
        await db.delete(f)
    add_audit(db, "tax_filing", row.id, "undo", user.id, {"form": row.form, "period": row.period})
    await db.delete(row)
    await db.commit()
    return _back(request, y, message=f"{row.form} {row.period} is back to not filed", anchor=f"f-{row.form}-{row.period}")


@router.post("/filings/{filing_id}/files", include_in_schema=False)
async def add_file(
    request: Request,
    filing_id: int,
    year: str = Form(...),
    kind: str = Form("other"),
    upload: Optional[UploadFile] = File(None),
    user: User = Depends(owner_with_page),
    db: AsyncSession = Depends(get_db),
):
    y = _year(year)
    row = await db.get(PosTaxFiling, filing_id)
    if row is None:
        return _back(request, y, error="Not found")
    anchor = f"f-{row.form}-{row.period}"
    if upload is None or not upload.filename:
        return _back(request, y, error="Choose a file first", anchor=anchor)
    data = await upload.read(FILE_MAX_BYTES + 1)
    if len(data) > FILE_MAX_BYTES:
        return _back(request, y, error="The file is too big: keep it under 5 MB", anchor=anchor)
    mime = _file_type(data)
    if mime is None:
        return _back(request, y, error="The file must be a PDF or a PNG, JPEG or WebP picture", anchor=anchor)
    name = _plain(upload.filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1], 160) or "file"
    db.add(PosTaxFile(filing_id=row.id, kind=kind if kind in FILE_KINDS else "other", filename=name, mime=mime,
                      size=len(data), data=data, uploaded_by=user.id))
    await db.commit()
    return _back(request, y, message=f"{FILE_KINDS.get(kind, 'File')} kept with {row.form} {row.period}", anchor=anchor)


@router.get("/files/{file_id}", include_in_schema=False)
async def get_file(file_id: int, user: User = Depends(owner_with_page), db: AsyncSession = Depends(get_db)) -> Response:
    row = await db.get(PosTaxFile, file_id)
    if row is None:
        return Response(status_code=404)
    return Response(content=row.data, media_type=row.mime, headers={
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(row.filename)}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; plugin-types application/pdf",
    })


@router.post("/files/{file_id}/delete", include_in_schema=False)
async def delete_file(
    request: Request,
    file_id: int,
    year: str = Form(...),
    user: User = Depends(owner_with_page),
    db: AsyncSession = Depends(get_db),
):
    y = _year(year)
    row = await db.get(PosTaxFile, file_id)
    if row is None:
        return _back(request, y, error="Not found")
    filing = await db.get(PosTaxFiling, row.filing_id)
    await db.delete(row)
    await db.commit()
    return _back(request, y, message=f"Removed {row.filename}", anchor=f"f-{filing.form}-{filing.period}" if filing else "")


@router.get("/due", include_in_schema=False)
async def due_soon(user: User = Depends(owner_with_page), db: AsyncSession = Depends(get_db)) -> dict:
    """For the header's reminder: deadlines overdue or due within 7 days and not filed yet."""
    today = clock.today()
    profile = await _profile(db)
    choices = await _choices(db)
    filed = {(f.form, f.period) for f in (await db.execute(select(PosTaxFiling))).scalars().all()}
    items = []
    seen = set()
    for y in (today.year - 1, today.year, today.year + 1):
        for d in taxes.deadlines(y, choices):
            if (d.form, d.period) in seen:
                continue
            seen.add((d.form, d.period))
            state = taxes.status(d, today if (d.form, d.period) in filed else None, today, profile.tax_tracking_from)
            if state in ("overdue", "soon"):
                items.append({"form": d.form, "what": d.what, "due": d.due.isoformat(), "status": state})
    items.sort(key=lambda i: i["due"])
    return {"count": len(items), "items": items}
