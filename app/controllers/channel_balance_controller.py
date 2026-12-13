"""
Balances of the other payment channels (e.g. the shop's credit cards): a starting balance as of a time, less each
payment to a biller through the channel (amount + the channel's fee), plus replenishments and corrections.
"""
from datetime import date, datetime, time
from app import clock
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.controllers.bill_controller import list_payment_channels
from app.models import BillPayment, BillRecord, PaymentChannel, PaymentChannelEntry


def _fee(channel: PaymentChannel) -> float:
    return round(float(channel.fee or 0), 2)


def _paid(payout: Optional[float], amount, channel: PaymentChannel) -> float:
    """What the payment took from the channel: fixed when it was made, or amount + today's fee for old rows."""
    return round(float(payout), 2) if payout is not None else round(float(amount or 0) + _fee(channel), 2)


async def movements(db: AsyncSession, channel: PaymentChannel) -> list[dict]:
    """Everything that changed the channel's funds since its starting balance, oldest first (amounts in pesos, signed)."""
    since = channel.balance_since or datetime.min
    rows: list[dict] = []
    in_parts = set((await db.execute(select(BillPayment.record_id).distinct())).scalars().all())
    bills = (await db.execute(
        select(BillRecord).where(BillRecord.payment_channel == channel.code, BillRecord.settled_at >= since)
    )).scalars().all()
    for b in bills:
        if b.id in in_parts:
            continue  # counted by its payments below
        rows.append({"at": b.settled_at, "kind": "bill", "label": f"{b.biller} {b.account or ''}".strip(),
                     "reference": b.payment_reference or "", "bill_reference": b.reference or "", "record_id": b.id,
                     "amount": -_paid(b.biller_payout, b.bill_amt, channel)})
    parts = (await db.execute(
        select(BillPayment, BillRecord).join(BillRecord, BillRecord.id == BillPayment.record_id)
        .where(BillPayment.channel == channel.code, BillPayment.paid_at >= since)
    )).all()
    for p, b in parts:
        rows.append({"at": p.paid_at, "kind": "part", "label": f"{b.biller} {b.account or ''} (part)".strip(),
                     "reference": p.reference or "", "bill_reference": b.reference or "", "record_id": b.id,
                     "amount": -_paid(p.payout, p.amount, channel)})
    entries = (await db.execute(
        select(PaymentChannelEntry).where(PaymentChannelEntry.channel_id == channel.id, PaymentChannelEntry.entry_at >= since)
    )).scalars().all()
    for e in entries:
        rows.append({"at": e.entry_at, "kind": e.kind, "label": "Replenished" if e.kind == "replenish" else "Correction",
                     "reference": e.note or "", "bill_reference": "", "record_id": None, "entry_id": e.id,
                     "amount": round(float(e.amount), 2)})
    rows.sort(key=lambda r: r["at"] or datetime.min)
    return rows


async def balance(db: AsyncSession, channel: PaymentChannel) -> dict:
    rows = await movements(db, channel)
    used = round(-sum(r["amount"] for r in rows if r["kind"] in ("bill", "part")), 2)
    added = round(sum(r["amount"] for r in rows if r["kind"] not in ("bill", "part")), 2)
    start = channel.starting_balance
    left = None if start is None else round(float(start) - used + added, 2)
    running = None if start is None else float(start)
    for r in rows:
        if running is not None:
            running = round(running + r["amount"], 2)
        r["balance"] = running
    return {"channel": channel, "starting": start, "since": channel.balance_since, "used": used, "added": added,
            "left": left, "count": sum(1 for r in rows if r["kind"] in ("bill", "part")), "rows": rows}


async def balances(db: AsyncSession) -> list[dict]:
    return [await balance(db, c) for c in await list_payment_channels(db, active_only=False)]


async def get_channel(db: AsyncSession, code: str) -> PaymentChannel:
    channel = (await db.execute(select(PaymentChannel).where(PaymentChannel.code == code.strip().upper()))).scalar_one_or_none()
    if not channel:
        raise HTTPException(status_code=404, detail="Payment channel not found")
    return channel


def set_starting(channel: PaymentChannel, amount: float, as_of: Optional[date]) -> None:
    """The funds on hand as of the start of that day (today if none); earlier payments no longer count."""
    if amount < 0:
        raise HTTPException(status_code=400, detail="The starting balance must not be negative")
    channel.starting_balance = round(float(amount), 2)
    channel.balance_since = datetime.combine(as_of or clock.today(), time.min)
    channel.updated_at = clock.now()


def add_entry(db: AsyncSession, channel: PaymentChannel, kind: str, amount: float, on: Optional[date],
              note: Optional[str], user_id: Optional[int]) -> PaymentChannelEntry:
    if channel.starting_balance is None:
        raise HTTPException(status_code=400, detail="Set the starting balance first")
    if kind not in ("replenish", "adjust"):
        raise HTTPException(status_code=400, detail="Choose replenish or correction")
    amount = round(float(amount or 0), 2)
    if kind == "replenish" and amount <= 0:
        raise HTTPException(status_code=400, detail="Enter the amount put back")
    if kind == "adjust" and not amount:
        raise HTTPException(status_code=400, detail="Enter the correction (+ or −)")
    now = clock.now()
    at = now if not on or on == now.date() else datetime.combine(on, time(12))
    if channel.balance_since and at < channel.balance_since:
        raise HTTPException(status_code=400, detail="That date is before the starting balance")
    entry = PaymentChannelEntry(channel_id=channel.id, kind=kind, amount=amount, entry_at=at,
                                note=" ".join(str(note or "").split())[:200] or None, created_by_user_id=user_id)
    db.add(entry)
    return entry
