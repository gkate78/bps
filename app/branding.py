"""
The shop's name for the header on every page, from Settings → Business Profile (BPS until one is saved).
It's kept in memory: loaded at startup and refreshed when the business profile is saved.
"""
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select
from app import clock

_name = ""


def shop_name() -> str:
    return _name or "BPS"


def set_shop_name(name: str) -> None:
    global _name
    words = " ".join(str(name or "").split())
    # Stored in capitals (text fields are saved uppercase); shown in title case, e.g. "Sample Print Shop".
    _name = words.title() if words.isupper() else words


async def load_shop_name(db: AsyncSession) -> None:
    from app.models import BusinessProfile

    name = (await db.execute(select(BusinessProfile.business_name).order_by(BusinessProfile.id).limit(1))).scalar_one_or_none()
    set_shop_name(name or "")


def install(templates) -> None:
    """Make the shared header's helpers available to a set of templates."""
    from app.rights import has_right

    templates.env.globals["shop_name"] = shop_name
    templates.env.globals["shop_timezone"] = clock.SHOP_TIMEZONE.key  # pages read dates on the shop's clock (BPS-292)
    templates.env.globals.setdefault("has_right", has_right)
    templates.env.globals.setdefault("pos_enabled", False)
