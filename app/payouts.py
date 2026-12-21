"""
What left the drawer, wallet or card when a bill was paid to the biller, fixed at that moment.

Whenever a bill record or a payment to the biller is saved, `before_flush` works out its payout (amount + the
channel's charge, from the biller rules and payment channels as they are then) if it's new, or if its amount,
biller, channel or paid-to-biller time changed, unless the payout itself was set in the same save (a correction). End of day, Summary and Card balances read the stored payout, so
changing a fee or rule later doesn't rewrite past days. Bills not yet paid to the biller have none.
"""
from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session

from app.models.bill_payment import BillPayment
from app.models.bill_record import BillRecord
from app.models.biller_rule import BillerRule
from app.models.payment_channel import PaymentChannel

_RECORD_FIELDS = ("settled_at", "payment_channel", "bill_amt", "biller")
_PAYMENT_FIELDS = ("amount", "channel", "record_id")


def _changed(obj, fields) -> bool:
    state = inspect(obj)
    return state.pending or any(state.attrs[f].history.has_changes() for f in fields)


def _set_by_hand(record) -> bool:
    state = inspect(record)
    return not state.pending and record.biller_payout is not None and state.attrs["biller_payout"].history.has_changes()


@event.listens_for(Session, "before_flush")
def _fix_payouts(session: Session, flush_context, instances) -> None:
    objects = [o for o in (*session.new, *session.dirty) if isinstance(o, (BillRecord, BillPayment))]
    records = [o for o in objects if isinstance(o, BillRecord)]
    payments = [o for o in objects if isinstance(o, BillPayment)]
    for record in records:
        if record.settled_at is None:
            record.biller_payout = None
    # A payout set on purpose in this save (Correct payment to biller, BPS-335: what really left, e.g. with a late
    # charge and reconnection fee) is kept; otherwise it's worked out again when its fields change.
    records = [
        r for r in records
        if r.settled_at is not None and not _set_by_hand(r) and (r.biller_payout is None or _changed(r, _RECORD_FIELDS))
    ]
    payments = [p for p in payments if p.payout is None or _changed(p, _PAYMENT_FIELDS)]
    if not records and not payments:
        return
    from app.controllers.bill_controller import biller_payout, system_charge_maps

    with session.no_autoflush:
        rules = session.execute(select(BillerRule).where(BillerRule.is_active == True)).scalars().all()  # noqa: E712
        channels = session.execute(select(PaymentChannel)).scalars().all()
        maps = system_charge_maps(rules, channels)
        for record in records:
            record.biller_payout = biller_payout(record.biller, record.payment_channel, record.bill_amt, maps)
        if payments:
            ids = {p.record_id for p in payments}
            billers = dict(session.execute(select(BillRecord.id, BillRecord.biller).where(BillRecord.id.in_(ids))).all())
            for payment in payments:
                payment.payout = biller_payout(billers.get(payment.record_id), payment.channel, payment.amount, maps)
