"""
Pictures on the register's buttons, uploaded by the admin in Register settings: logos for the Paid with choices
(BPS-333; the GCash, Maya and bank logos are the shop's own files, never part of BPS's code) and services' own icons
(BPS-337). A button without one shows its emoji.
"""
import hashlib

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from pos import icons
from pos.models import PosButtonImage

BANKS = ("BDO", "BPI")  # the banks the register takes (as in pos/templates/pos/register.html)


def choices(wallets) -> list[dict]:
    """Every Paid with choice that can have a logo: key, name and its emoji."""
    return (
        [{"key": "cash", "name": "Cash", "emoji": icons.CASH}]
        + [{"key": f"wallet-{w.id}", "name": w.name, "emoji": wallet_emoji(w)} for w in wallets]
        + [{"key": f"bank-{b}", "name": b, "emoji": icons.BANK} for b in BANKS]
    )


def service_key(service_id: int) -> str:
    return f"service-{service_id}"


def wallet_emoji(wallet) -> str:
    return icons.wallet_icon(f"{getattr(wallet, 'provider', '') or ''} {getattr(wallet, 'name', '')}")


def version_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]


async def versions(db: AsyncSession) -> dict[str, str]:
    """key → version for every uploaded picture, without loading the images."""
    rows = await db.execute(select(PosButtonImage.key, PosButtonImage.version))
    return {key: version for key, version in rows.all()}
