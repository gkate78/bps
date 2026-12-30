"""The owner's Taxes page (BPS-342, DEC-127): a filing log, its attached files, and each tax year's choices.
Owner only: these tables aren't in Admin → Database or the Google Sheets backup, only in the .db backups."""
from datetime import date, datetime
from typing import Optional

from sqlalchemy import Column, LargeBinary, UniqueConstraint
from sqlmodel import Field, SQLModel
from app import clock


class PosTaxYear(SQLModel, table=True):
    """What applies in one tax year. A year without a row: graduated rates, employees and expanded withholding."""

    __tablename__ = "pos_tax_years"

    year: int = Field(primary_key=True)
    income_option: str = Field(default="graduated", max_length=10, nullable=False)  # graduated or 8pct (pos/taxes.py)
    employees: bool = Field(default=True, nullable=False)  # compensation withholding forms
    expanded: bool = Field(default=True, nullable=False)  # expanded withholding forms
    updated_at: datetime = Field(default_factory=clock.now, nullable=False)


class PosTaxFiling(SQLModel, table=True):
    """One return or remittance as filed: form and period (as pos/taxes.py names them), when, how much and how paid."""

    __tablename__ = "pos_tax_filings"
    __table_args__ = (UniqueConstraint("form", "period", name="uq_pos_tax_filings_form_period"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    form: str = Field(max_length=12, nullable=False)
    period: str = Field(max_length=10, nullable=False)
    due_date: date = Field(nullable=False)
    filed_on: date = Field(nullable=False)
    amount_cents: int = Field(default=0, nullable=False)  # what was paid; 0 for a no-payment return
    channel: Optional[str] = Field(default=None, max_length=60)  # e.g. LANDBANK Link.BizPortal
    reference: Optional[str] = Field(default=None, max_length=80)
    note: Optional[str] = Field(default=None, max_length=500)
    updated_by: int = Field(nullable=False)
    updated_at: datetime = Field(default_factory=clock.now, nullable=False)


class PosTaxFile(SQLModel, table=True):
    """A file kept with a filing: the BIR confirmation, the payment receipt (PDF or picture, under 5 MB)."""

    __tablename__ = "pos_tax_files"

    id: Optional[int] = Field(default=None, primary_key=True)
    filing_id: int = Field(foreign_key="pos_tax_filings.id", index=True, nullable=False)
    kind: str = Field(max_length=12, nullable=False)  # confirmation, receipt or other
    filename: str = Field(max_length=160, nullable=False)
    mime: str = Field(max_length=40, nullable=False)
    size: int = Field(nullable=False)
    data: bytes = Field(sa_column=Column(LargeBinary, nullable=False))
    uploaded_by: int = Field(nullable=False)
    uploaded_at: datetime = Field(default_factory=clock.now, nullable=False)
