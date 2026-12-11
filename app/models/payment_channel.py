from datetime import datetime
from typing import Optional

from app.money import money_column
from sqlmodel import Field, SQLModel
from app import clock


class PaymentChannel(SQLModel, table=True):
    """A channel the shop pays billers through besides the built-in ones (e.g. a credit card), set in Settings.
    Each payment through it costs a fixed fee on top of the amount, taken from the same funds."""

    __tablename__ = "payment_channels"

    id: Optional[int] = Field(default=None, primary_key=True)
    code: str = Field(max_length=32, index=True, unique=True, nullable=False)  # e.g. CC_SHOP
    name: str = Field(default="", max_length=60, nullable=False)  # shown in the lists
    fee: float = Field(default=0, sa_column=money_column("fee"))  # pesos per payment
    is_active: bool = Field(default=True, nullable=False)
    # Funds on hand (e.g. the card's available credit) as of balance_since; payments after it lower it.
    starting_balance: Optional[float] = Field(default=None, sa_column=money_column("starting_balance", nullable=True, default=None))
    balance_since: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=clock.utcnow, nullable=False)
    updated_at: datetime = Field(default_factory=clock.utcnow, nullable=False)


class PaymentChannelEntry(SQLModel, table=True):
    """Money put back into a channel's funds (e.g. paying the credit card), or a correction (+ or −)."""

    __tablename__ = "payment_channel_entries"

    id: Optional[int] = Field(default=None, primary_key=True)
    channel_id: int = Field(foreign_key="payment_channels.id", index=True)
    kind: str = Field(default="replenish", max_length=16)  # replenish | adjust
    amount: float = Field(default=0, sa_column=money_column("amount"))  # pesos; replenish > 0, adjust + or −
    entry_at: datetime = Field(default_factory=clock.now, nullable=False)
    note: Optional[str] = Field(default=None, max_length=200)
    created_by_user_id: Optional[int] = Field(default=None)
    created_at: datetime = Field(default_factory=clock.now, nullable=False)
