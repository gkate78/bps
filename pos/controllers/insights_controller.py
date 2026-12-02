"""
Register sales for the Insights page: what the shop earned from the register (service sales, load income and
GCash/Maya fees), counted the same way as the register's Summary: voided sales and transactions are left out, and
an admin's own sales paid from shop funds earn nothing. Bills are in Insights already, so they aren't counted here.
"""
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from pos.controllers.sale_controller import day_range, day_summary
from pos.models import PosSale, PosSaleLine, PosWalletTxn

TOP_SERVICES = 8


def _pesos(cents: int) -> float:
    return round(cents / 100, 2)


def _totals(s) -> dict:
    fees = s.cash_in_fees_cents + s.cash_out_fees_cents
    return {
        "sales": s.sale_count,
        "services": _pesos(s.service_sales_cents),
        "loads": s.load_count,
        "load_income": _pesos(s.load_income_cents),
        "cash_ins": s.cash_in_count,
        "cash_outs": s.cash_out_count,
        "ewallet_fees": _pesos(fees),
        "income": _pesos(s.income_cents),
    }


def period_key(day: date, granularity: str) -> str:
    return day.isoformat() if granularity == "day" else day.strftime("%Y-%m")


async def register_insights(db: AsyncSession, from_date: date, to_date: date, prev_from: date, prev_to: date,
                            granularity: str) -> dict:
    current = await day_summary(db, from_date, to_date)
    previous = await day_summary(db, prev_from, prev_to)

    trend: dict[str, dict] = {}
    cursor = from_date
    while cursor <= to_date:
        key = period_key(cursor, granularity)
        trend.setdefault(key, {"period": key, "transactions": 0, "services": 0, "load_income": 0, "ewallet_fees": 0})
        cursor += timedelta(days=1)

    lo, hi = day_range(from_date, to_date)
    sales = {s.id: s for s in (await db.execute(
        select(PosSale).where(PosSale.created_at >= lo, PosSale.created_at < hi, PosSale.status == "completed")
    )).scalars().all()}
    services: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # name -> [qty, cents]
    networks: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])  # name -> [count, sent, income]
    heat = [[0] * 24 for _ in range(7)]
    with_lines: set[int] = set()
    if sales:
        lines = (await db.execute(select(PosSaleLine).where(PosSaleLine.sale_id.in_(list(sales))))).scalars().all()
        for line in lines:
            sale = sales[line.sale_id]
            with_lines.add(sale.id)
            if sale.payment_method == "shop" or line.kind == "payback":
                continue  # from shop funds: nothing earned; paybacks are money back, not income
            bucket = trend[period_key(sale.created_at.date(), granularity)]
            if line.kind == "load":
                income = line.line_total_cents - line.cost_cents
                bucket["load_income"] += income
                n = networks[line.network_name or "(none)"]
                n[0] += 1
                n[1] += line.load_cents
                n[2] += income
            else:
                bucket["services"] += line.line_total_cents
                s = services[line.service_name or "(none)"]
                s[0] += line.qty or 1
                s[1] += line.line_total_cents
    for sale in sales.values():
        if sale.id in with_lines:  # a sale of only bills, cash-ins or cash-outs is counted in those
            trend[period_key(sale.created_at.date(), granularity)]["transactions"] += 1
            heat[sale.created_at.weekday()][sale.created_at.hour] += 1

    txns = (await db.execute(
        select(PosWalletTxn).where(PosWalletTxn.created_at >= lo, PosWalletTxn.created_at < hi, PosWalletTxn.status == "completed")
    )).scalars().all()
    ewallet = {"cash_in": [0, 0, 0], "cash_out": [0, 0, 0]}  # kind -> [count, amount, fees]
    for txn in txns:
        bucket = trend[period_key(txn.created_at.date(), granularity)]
        bucket["transactions"] += 1
        bucket["ewallet_fees"] += txn.fee_cents
        heat[txn.created_at.weekday()][txn.created_at.hour] += 1
        e = ewallet["cash_in" if txn.kind == "cash_in" else "cash_out"]
        e[0] += 1
        e[1] += txn.amount_cents
        e[2] += txn.fee_cents

    top = sorted(services.items(), key=lambda kv: kv[1][1], reverse=True)
    if len(top) > TOP_SERVICES:
        rest = top[TOP_SERVICES - 1:]
        top = top[:TOP_SERVICES - 1] + [("OTHER", [sum(v[0] for _, v in rest), sum(v[1] for _, v in rest)])]

    for bucket in trend.values():
        for key in ("services", "load_income", "ewallet_fees"):
            bucket[key] = _pesos(bucket[key])
    return {
        "totals": _totals(current),
        "previous_totals": _totals(previous),
        "trend": list(trend.values()),
        "services": [{"service": name, "qty": qty, "sales": _pesos(cents)} for name, (qty, cents) in top],
        "networks": sorted(({"network": name, "loads": c, "sent": _pesos(sent), "income": _pesos(inc)}
                            for name, (c, sent, inc) in networks.items()), key=lambda n: n["income"], reverse=True),
        "ewallet": [{"kind": label, "count": ewallet[k][0], "amount": _pesos(ewallet[k][1]), "fees": _pesos(ewallet[k][2])}
                    for k, label in (("cash_in", "Cash-in"), ("cash_out", "Cash-out"))],
        "heatmap": heat,
    }
