"""The shop's logo and colour: served to every page, and set by the admin in Settings → Business & bills → Look."""
from typing import Optional
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app import branding, clock
from app.auth import require_owner_or_admin
from app.database import get_db
from app.models import BusinessProfile, UserAccount

router = APIRouter(tags=["branding"])

# The URLs carry a version (a hash of the logo, or of the colour and name), so a new look gets a new URL.
_CACHE_FOR_A_YEAR = {"Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"}


@router.get("/branding/logo", include_in_schema=False)
async def logo() -> Response:
    data, mime = branding.current_logo()
    if not data:
        return Response(status_code=404)
    return Response(content=data, media_type=mime, headers=_CACHE_FOR_A_YEAR)


@router.get("/branding/mark.svg", include_in_schema=False)
async def mark() -> Response:
    return Response(content=branding.mark_svg(), media_type="image/svg+xml", headers=_CACHE_FOR_A_YEAR)


def _back(message: str, ok: bool = False) -> RedirectResponse:
    # Back to the top of Settings, where the message shows (the Look panel is just below the business details).
    return RedirectResponse(url=f"/admin/settings?{'success' if ok else 'error'}={quote_plus(message)}", status_code=303)


@router.post("/admin/settings/look", include_in_schema=False)
async def save_look(
    logo: Optional[UploadFile] = File(None),
    remove_logo: Optional[str] = Form(None),
    brand_color: str = Form(""),
    default_color: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: UserAccount = Depends(require_owner_or_admin),
):
    profile = (
        await db.execute(select(BusinessProfile).where(BusinessProfile.admin_user_id == current_user.id))
    ).scalar_one_or_none()
    if profile is None:
        return _back("Save the business details first, then the look")

    if default_color is not None:
        profile.brand_color = None
    else:
        color = brand_color.strip().lower()
        if not branding.HEX_COLOR.match(color):
            return _back("Pick a colour")
        # The picker starts on the default colour: leaving it there (e.g. only changing the logo) keeps the default look.
        if not (profile.brand_color is None and color == branding.DEFAULT_COLOR):
            profile.brand_color = color

    if remove_logo is not None:
        profile.logo_data, profile.logo_mime = None, None
    elif logo is not None and logo.filename:
        data = await logo.read(branding.LOGO_MAX_BYTES + 1)
        if len(data) > branding.LOGO_MAX_BYTES:
            return _back("The logo is too big: use an image under 1 MB")
        mime = branding.logo_type(data)
        if mime is None:
            return _back("The logo must be a PNG, JPEG or WebP image")
        profile.logo_data, profile.logo_mime = data, mime

    profile.updated_at = clock.now()
    db.add(profile)
    await db.commit()
    await branding.load_branding(db)  # every page shows the new look straight away
    return _back("Look saved", ok=True)
