"""
BIR deadlines and tax estimates for the owner's Taxes page (BPS-342, DEC-127). Owner only and off by default.

General rules for a non-VAT sole proprietor in the Philippines, as public guides described them in December 2026 (not
the shop's own figures). Confirm them with the RDO or bir.gov.ph; the page says so.
- Percentage tax (2551Q): 3% of gross receipts, due 25 days after each quarter; not filed on the 8% option.
- Income tax: 1701Q for Q1-Q3 (May 15, Aug 15, Nov 15) and the annual return (1701/1701A, Apr 15). The 8% option
  (gross receipts up to ₱3M) is 8% of the year's gross receipts above ₱250,000, worked out year to date each quarter.
- Expanded withholding: 0619-E for the first two months of each quarter (10th of the next month), 1601-EQ for the
  quarter (last day of the next month), 2307 to payees within 20 days after the quarter, 1604-E by March 1.
- Compensation withholding: 1601-C each month (10th; December's by January 15), 1604-C and the employees' 2316 by
  January 31, the 2316 copies to the BIR by February 28.
- The annual registration fee (0605) was abolished by the EOPT Act in 2024, so it has no deadline.
A due date on a Saturday or Sunday moves to the Monday. Holidays aren't moved: the page says to check them.
"""
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

PERCENTAGE_TAX_BP = 300  # 3%, in basis points
EIGHT_PERCENT_BP = 800
EIGHT_PERCENT_ALLOWANCE_CENTS = 25_000_000  # ₱250,000 a year
EIGHT_PERCENT_LIMIT_CENTS = 300_000_000  # the 8% option is for gross receipts up to ₱3M a year

GRADUATED, EIGHT_PERCENT = "graduated", "8pct"
INCOME_OPTIONS = {GRADUATED: "Graduated rates", EIGHT_PERCENT: "8% of gross receipts"}

# Which tax each form belongs to; the page can leave out a whole group (no employees, nothing withheld).
GROUPS = {
    "percentage": "Percentage tax",
    "income": "Income tax",
    "expanded": "Withholding – expanded",
    "compensation": "Withholding – compensation",
}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


@dataclass(frozen=True)
class Deadline:
    form: str  # 2551Q, 1701Q, ...
    period: str  # what it covers, as a key: 2027-Q1, 2027-01, 2026
    group: str  # a GROUPS key
    what: str
    due: date


@dataclass(frozen=True)
class YearChoices:
    """The owner's answers for one tax year (pos_tax_years); a year with no row uses the defaults."""
    income_option: str = GRADUATED
    employees: bool = True
    expanded: bool = True


def business_day(d: date) -> date:
    """A Saturday or Sunday due date moves to the Monday."""
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _last_day(year: int, month: int) -> date:
    return date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)


def quarter_of(month: int) -> int:
    return (month - 1) // 3 + 1


def quarter_dates(year: int, quarter: int) -> tuple[date, date]:
    first = date(year, 3 * quarter - 2, 1)
    return first, _last_day(year, 3 * quarter)


def deadlines(year: int, choices: dict[int, YearChoices]) -> list[Deadline]:
    """Every deadline due in this calendar year, oldest first. Filings for the year before (its Q4 and annual returns)
    follow that year's choices, e.g. Q4 2026's 2551Q in January 2027 is skipped if 2026 was on the 8% option."""
    def pick(y: int) -> YearChoices:
        return choices.get(y, YearChoices())

    out: list[Deadline] = []

    def add(form: str, period: str, group: str, what: str, due: date) -> None:
        out.append(Deadline(form, period, group, what, business_day(due)))

    # Quarters whose returns fall in this year: Q4 of last year, then Q1-Q3.
    for y, q in ((year - 1, 4), (year, 1), (year, 2), (year, 3)):
        c = pick(y)
        due_month_year, due_month = (y + 1, 1) if q == 4 else (y, 3 * q + 1)
        label = f"Q{q} {y}"
        if c.income_option == GRADUATED:
            add("2551Q", f"{y}-Q{q}", "percentage", f"Percentage tax, {label}", date(due_month_year, due_month, 25))
        if c.expanded:
            add("1601-EQ", f"{y}-Q{q}", "expanded", f"Expanded withholding and list of payees (QAP), {label}",
                _last_day(due_month_year, due_month))
            add("2307", f"{y}-Q{q}", "expanded", f"Form 2307 to each payee you withheld from, {label}",
                date(due_month_year, due_month, 20))
    for q, (m, d) in ((1, (5, 15)), (2, (8, 15)), (3, (11, 15))):
        add("1701Q", f"{year}-Q{q}", "income", f"Quarterly income tax, Q{q} {year}", date(year, m, d))
    add("1701", f"{year - 1}", "income", f"Annual income tax return (1701 or 1701A) for {year - 1}", date(year, 4, 15))

    # Monthly withholding: December of last year, then January to November.
    for y, m in [(year - 1, 12)] + [(year, m) for m in range(1, 12)]:
        c = pick(y)
        due = date(y + 1, 1, 15) if m == 12 else date(y, m + 1, 10)
        if c.employees:
            add("1601-C", f"{y}-{m:02d}", "compensation", f"Compensation withholding for {MONTHS[m - 1]} {y}", due)
        if c.expanded and m % 3:  # the third month of each quarter goes on the 1601-EQ
            add("0619-E", f"{y}-{m:02d}", "expanded", f"Expanded withholding for {MONTHS[m - 1]} {y} (if any withheld)", due)

    last = pick(year - 1)
    if last.employees:
        add("1604-C", f"{year - 1}", "compensation", f"Annual compensation withholding and list of employees, {year - 1}",
            date(year, 1, 31))
        add("2316", f"{year - 1}", "compensation", f"Each employee's Form 2316 for {year - 1}", date(year, 1, 31))
        add("2316-BIR", f"{year - 1}", "compensation", f"Copies of the employees' 2316 for {year - 1} to the BIR",
            date(year, 2, 28))
    if last.expanded:
        add("1604-E", f"{year - 1}", "expanded", f"Annual expanded withholding and list of payees, {year - 1}",
            date(year, 3, 1))
    out.sort(key=lambda d: (d.due, d.form))
    return out


@dataclass(frozen=True)
class QuarterFigures:
    quarter: int
    start: date
    end: date
    gross_cents: int  # the shop's own income for the quarter, as Reports counts it
    percentage_tax_cents: int  # 3% of gross (graduated rates)
    year_to_date_cents: int
    eight_percent_due_cents: int  # this quarter's 1701Q on the 8% option (year to date, less earlier quarters)


def quarter_figures(year: int, gross_by_quarter: list[int]) -> list[QuarterFigures]:
    """Estimates from up to four quarters' gross receipts (centavos), rounded to the centavo."""
    out = []
    ytd = 0
    paid = 0
    for i, gross in enumerate(gross_by_quarter, start=1):
        ytd += gross
        eight_ytd = _percent(max(0, ytd - EIGHT_PERCENT_ALLOWANCE_CENTS), EIGHT_PERCENT_BP)
        start, end = quarter_dates(year, i)
        out.append(QuarterFigures(i, start, end, gross, _percent(gross, PERCENTAGE_TAX_BP), ytd, max(0, eight_ytd - paid)))
        paid = max(paid, eight_ytd)
    return out


def _percent(cents: int, bp: int) -> int:
    return (cents * bp + 5_000) // 10_000


def status(deadline: Deadline, filed_on: Optional[date], today: date, tracking_from: Optional[date]) -> str:
    """filed, overdue, soon (within 7 days), later, or before (due before the owner started tracking here)."""
    if filed_on:
        return "filed"
    if tracking_from and deadline.due < tracking_from:
        return "before"
    if deadline.due < today:
        return "overdue"
    if deadline.due <= today + timedelta(days=7):
        return "soon"
    return "later"
