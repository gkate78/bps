from datetime import date, datetime
from typing import Optional

from sqlalchemy import Column, LargeBinary
from sqlmodel import Field, SQLModel
from app import clock
from app.money import money_column


class BusinessProfile(SQLModel, table=True):
    __tablename__ = "business_profiles"

    id: Optional[int] = Field(default=None, primary_key=True)
    admin_user_id: int = Field(index=True, unique=True, nullable=False)
    business_name: str = Field(max_length=160, nullable=False)
    business_address: str = Field(max_length=255, nullable=False)
    business_phone: Optional[str] = Field(default=None, max_length=40)
    business_email: Optional[str] = Field(default=None, max_length=120)
    tin_number: Optional[str] = Field(default=None, max_length=64)
    receipt_footer: Optional[str] = Field(default=None, max_length=255)
    receipt_show_headings: bool = Field(default=True, nullable=False)
    receipt_visible_fields: str = Field(
        default="reference,txn_datetime,account,biller,customer_name,bill_amt,late_charge,charge,total,cash,change_amt",
        max_length=255,
        nullable=False,
    )
    receipt_show_business_name: bool = Field(default=True, nullable=False)
    receipt_show_business_address: bool = Field(default=True, nullable=False)
    receipt_show_business_phone: bool = Field(default=True, nullable=False)
    receipt_show_business_email: bool = Field(default=False, nullable=False)
    receipt_show_business_tin: bool = Field(default=False, nullable=False)
    receipt_show_footer: bool = Field(default=True, nullable=False)
    # How many copies of each bill's receipt print (1 to 3), from the Bills side or with a sale (BPS-323).
    receipt_copies: int = Field(default=2, nullable=False)
    # The shop's look (Settings → Business & bills → Look): brand colour like #f03612, and the logo image itself, kept in
    # the database so the .db backups carry it. None: the default look, and the shop's initial instead of a logo.
    brand_color: Optional[str] = Field(default=None, max_length=7)
    logo_data: Optional[bytes] = Field(default=None, sa_column=Column(LargeBinary, nullable=True))
    logo_mime: Optional[str] = Field(default=None, max_length=40)
    # The owner's Taxes page (BPS-342): off until the owner turns it on in Settings, and only the owner sees it.
    # tax_tracking_from: the day it was first turned on; deadlines before it aren't shown as overdue.
    tax_page: bool = Field(default=False, nullable=False)
    tax_tracking_from: Optional[date] = Field(default=None)
    # An extra service charge on every bill dated on or after bill_charge_extra_from (Settings → Bill charge increase,
    # BPS-343). Added on top of the biller's charge and the bigger-bill steps; 0 or no date: none.
    bill_charge_extra: float = Field(default=0, sa_column=money_column("bill_charge_extra"))
    bill_charge_extra_from: Optional[date] = Field(default=None)

    created_at: datetime = Field(default_factory=clock.now, nullable=False)
    updated_at: datetime = Field(default_factory=clock.now, nullable=False)
