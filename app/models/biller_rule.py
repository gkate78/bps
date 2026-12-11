import json
from datetime import datetime
from typing import Optional

from app.money import money_column
import sqlalchemy as sa
from sqlmodel import Field, SQLModel
from app import clock


class BillerRule(SQLModel, table=True):
    __tablename__ = "biller_rules"

    id: Optional[int] = Field(default=None, primary_key=True)
    biller: str = Field(max_length=120, index=True, unique=True, nullable=False)
    service_charge: float = Field(default=0, sa_column=money_column("service_charge"))
    system_charge_cash: float = Field(default=0, sa_column=money_column("system_charge_cash"))
    system_charge_gcash: float = Field(default=0, sa_column=money_column("system_charge_gcash"))
    system_charge_maya: float = Field(default=0, sa_column=money_column("system_charge_maya"))
    # Bayad: system_charge_bayad is the rebate that comes back to the shop; bayad_fee is added to the bill when paying.
    system_charge_bayad: float = Field(default=0, sa_column=money_column("system_charge_bayad"))
    bayad_fee: float = Field(default=0, sa_column=money_column("bayad_fee"))
    system_charge_bpi_cc: float = Field(default=0, sa_column=money_column("system_charge_bpi_cc"))
    system_charge_bpi: float = Field(default=0, sa_column=money_column("system_charge_bpi"))
    # Fees for this biller through the other payment channels (Settings), in centavos: {"GCREDIT": 1000}.
    # A channel left out costs its own fee. Read and set in pesos with channel_fees / set_channel_fees.
    channel_fees_json: str = Field(default="{}", sa_column=sa.Column(sa.Text, nullable=False, default="{}", server_default="{}"))
    late_charge: float = Field(default=0, sa_column=money_column("late_charge"))
    # Percent of the bill amount added to the late charge when overdue (e.g. 10 for a water district's 10%).
    late_charge_rate: float = Field(default=0, nullable=False)
    # Required account length (digits, or letters+numbers for ALPHANUMERIC billers like SSS).
    account_digits: Optional[int] = Field(default=None, nullable=True)
    # NUMERIC: numbers only. ALPHANUMERIC: letters and numbers (e.g. SSS, PhilHealth references).
    account_format: str = Field(default="NUMERIC", max_length=16, nullable=False)
    # Kind of bill for reports (ELECTRICITY, WATER, INTERNET, ...); see app/biller_categories.py.
    category: str = Field(default="", max_length=30, nullable=False)
    is_active: bool = Field(default=True, nullable=False, index=True)
    created_at: datetime = Field(default_factory=clock.utcnow, nullable=False)
    updated_at: datetime = Field(default_factory=clock.utcnow, nullable=False)

    @property
    def channel_fees(self) -> dict[str, float]:
        """Channel code → fee in pesos for this biller (only the channels it sets)."""
        try:
            raw = json.loads(self.channel_fees_json or "{}")
        except ValueError:
            return {}
        return {str(k).upper(): round(int(v) / 100, 2) for k, v in raw.items() if isinstance(v, int) and v >= 0}

    def set_channel_fees(self, fees: dict[str, float]) -> None:
        from app.money import to_cents

        self.channel_fees_json = json.dumps({str(k).upper(): to_cents(v) for k, v in sorted(fees.items())})
