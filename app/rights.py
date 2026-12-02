"""
What an encoder may do at the register besides shop sales: loads, GCash/Maya cash-ins and cash-outs, bills, and
End of day. Each is off until the admin turns it on for that encoder (Admin Settings → Encoder access). End of day
goes to one encoder at a time, the one with the cash drawer. Admins and the
business owner can do everything. The server checks every save; the register only hides what isn't allowed.
"""
from typing import Iterable, Optional

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import is_business_owner
from app.models import UserAccount

RIGHTS = {"load": "Load", "cash_in": "Cash-in", "cash_out": "Cash-out", "bills": "Bills", "eod": "End of day (cash drawer)"}
ONE_AT_A_TIME = {"eod"}  # given to one encoder, it's taken from the others


def has_right(user: Optional[UserAccount], right: str) -> bool:
    """For menus (no database): admins have every right, encoders what they were given. The server checks with require()."""
    if not user:
        return False
    return user.role == "admin" or (user.role == "encoder" and right in parse(user.register_rights))


def parse(text: Optional[str]) -> set[str]:
    return {r.strip() for r in str(text or "").split(",") if r.strip() in RIGHTS}


def to_text(rights: Iterable[str]) -> Optional[str]:
    given = set(rights)
    chosen = [r for r in RIGHTS if r in given]
    return ",".join(chosen) or None


async def rights_for(db: AsyncSession, user: UserAccount) -> set[str]:
    if user.role == "admin" or await is_business_owner(db, user.id):
        return set(RIGHTS)
    if user.role != "encoder":
        return set()
    return parse(user.register_rights)


async def require(db: AsyncSession, user: UserAccount, needed: Iterable[str]) -> None:
    """403 naming what's missing, e.g. "You can't do Load or Bills. Ask the admin to turn it on in Settings."."""
    needed = set(needed)
    missing = [r for r in RIGHTS if r in needed]
    if not missing:
        return
    have = await rights_for(db, user)
    missing = [r for r in missing if r not in have]
    if missing:
        names = " or ".join(RIGHTS[r] for r in missing)
        raise HTTPException(status_code=403, detail=f"You can't do {names}. Ask the admin to turn it on for you in Settings.")
