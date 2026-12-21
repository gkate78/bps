from datetime import timedelta
from pathlib import Path

from fastapi.templating import Jinja2Templates
from jinja2 import ChoiceLoader, FileSystemLoader

from app import branding
from app.rights import has_right
from app.static_version import add_version_filter
from pos import button_images, icons
from pos.money import fmt, peso

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
# BPS's templates too, for the bill receipt (_bill_receipt.html) printed with a sale.
templates.env.loader = ChoiceLoader(
    [templates.env.loader, FileSystemLoader(str(Path(__file__).parent.parent / "app" / "templates"))]
)
templates.env.filters["peso"] = peso
templates.env.filters["fmt"] = fmt
templates.env.globals["timedelta"] = timedelta
templates.env.globals["has_right"] = has_right
templates.env.globals["pos_enabled"] = True
templates.env.globals["icon_for"] = icons.icon_for
templates.env.globals["button_icons"] = icons.FIXED
templates.env.globals["service_icons"] = icons.ICONS
templates.env.globals["wallet_icon"] = icons.wallet_icon
templates.env.globals["wallet_emoji"] = button_images.wallet_emoji
templates.env.globals["pay_icons"] = {"cash": icons.CASH, "bank": icons.BANK}
templates.env.globals["label_styles"] = icons.LABEL_STYLES  # register pages exist only when the register is on
branding.install(templates)
add_version_filter(templates)


def pesos_input(cents) -> str:
    """Value for a money input: 150000 -> '1500', 1234567 -> '12345.67'."""
    cents = int(cents or 0)
    return str(cents // 100) if cents % 100 == 0 else f"{cents / 100:.2f}"


templates.env.filters["pesos_input"] = pesos_input
