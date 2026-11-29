"""
Money in the database: whole centavos (INTEGER), never floating-point pesos.

Columns that hold money are named `<field>_cents` and use the `Money` type: the code still reads and writes
pesos (`record.bill_amt = 1938.46`), and each value is rounded half-up to the centavo on the way in, so the
stored amount is exact (193846). Sums and comparisons in SQL run on the integers.
"""
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

import sqlalchemy as sa
from sqlalchemy.types import TypeDecorator


def to_cents(value) -> Optional[int]:
    """Pesos (float, int, Decimal or text) → whole centavos, half-up; None stays None."""
    if value is None:
        return None
    return int((Decimal(str(value)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


class Money(TypeDecorator):
    """Pesos in Python, whole centavos in the database."""

    impl = sa.Integer
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return to_cents(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return round(int(value) / 100, 2)


def money_column(field: str, *, nullable: bool = False, default=0) -> sa.Column:
    """A `<field>_cents` INTEGER column read and written in pesos as `<field>`."""
    return sa.Column(f"{field}_cents", Money(), nullable=nullable, default=default,
                     server_default=None if default is None else sa.text(str(to_cents(default))))
