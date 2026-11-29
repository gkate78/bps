from datetime import date, datetime
from typing import Optional

from app.money import money_column
from sqlmodel import Field, SQLModel


class BillRecord(SQLModel, table=True):
    __tablename__ = "bill_records"

    id: Optional[int] = Field(default=None, primary_key=True)
    txn_datetime: datetime = Field(default_factory=datetime.now, index=True, nullable=False)
    txn_date: date = Field(index=True)
    account: str = Field(max_length=64, index=True)
    biller: str = Field(max_length=120, index=True)
    customer_name: str = Field(max_length=160, index=True)
    cp_number: str = Field(max_length=32)

    bill_amt: float = Field(default=0, sa_column=money_column("bill_amt"))
    # Legacy storage column kept for backward DB compatibility.
    amt2: float = Field(default=0, sa_column=money_column("amt2"))
    late_charge: float = Field(default=0, sa_column=money_column("late_charge"))
    charge: float = Field(default=0, sa_column=money_column("charge"))
    total: float = Field(default=0, sa_column=money_column("total"))
    cash: float = Field(default=0, sa_column=money_column("cash"))
    change_amt: float = Field(default=0, sa_column=money_column("change_amt"))

    due_date: Optional[date] = Field(default=None, index=True)
    notes: Optional[str] = Field(default=None, max_length=500)
    reference: Optional[str] = Field(default=None, max_length=120)
    confirmation_reference: Optional[str] = Field(default=None, max_length=120)
    payment_reference: Optional[str] = Field(default=None, max_length=120)
    payment_method: Optional[str] = Field(default=None, max_length=32)
    payment_channel: Optional[str] = Field(default=None, max_length=32, index=True)
    processed_by_user_id: Optional[int] = Field(default=None, index=True)
    # Who entered the record; unlike processed_by_user_id it never changes on later edits.
    created_by_user_id: Optional[int] = Field(default=None, index=True)
    # JSON note set on import when the file's amounts differ from the biller rules or don't add up.
    amount_review: Optional[str] = Field(default=None)
    # When the bill was paid to the biller (payment_reference first set); End of day uses it with
    # payment_channel to take the money out of the drawer or wallet. Not set by CSV import.
    settled_at: Optional[datetime] = Field(default=None, index=True)
    # Admin's own bill, no service charge: "paid" (paid like a customer) or "shop" (from shop funds,
    # nothing collected, so End of day leaves it out of the money received).
    personal: Optional[str] = Field(default=None, max_length=8)
    # Part payment: the whole amount on the customer's statement (e.g. a credit card bill), when only
    # part of it (bill_amt) is paid to the biller now. The payments with the same biller, account and
    # statement amount add up to what's been paid on it; the rest is still left to pay.
    statement_amt: Optional[float] = Field(default=None, sa_column=money_column("statement_amt", nullable=True, default=None))
    # What left the drawer, wallet or card when the bill was paid to the biller (bill amount + the channel's charge),
    # fixed at that time so a later change to a fee or rule doesn't rewrite past days (app/payouts.py).
    biller_payout: Optional[float] = Field(default=None, sa_column=money_column("biller_payout", nullable=True, default=None))

    created_at: datetime = Field(default_factory=datetime.utcnow, nullable=False)
    updated_at: datetime = Field(default_factory=datetime.utcnow, nullable=False)
