from datetime import date, datetime
from typing import Optional

from sqlmodel import Field, SQLModel


class BillPayment(SQLModel, table=True):
    """
    One payment to the biller on a bill paid a part at a time (e.g. a credit card paid in installments).
    The bill stays Pending until its payments add up to what the biller is owed (bill amount + late charge);
    then it's processed with the last payment's reference.
    """

    __tablename__ = "bill_payments"

    id: Optional[int] = Field(default=None, primary_key=True)
    record_id: int = Field(foreign_key="bill_records.id", index=True)
    paid_on: date = Field(index=True)
    # When it was entered; End of day takes it out of the drawer or wallet (by channel) on this time.
    paid_at: datetime = Field(default_factory=datetime.now, index=True)
    amount: float = Field(default=0)
    reference: Optional[str] = Field(default=None, max_length=120)
    channel: Optional[str] = Field(default=None, max_length=32)
    created_by_user_id: Optional[int] = Field(default=None, index=True)
