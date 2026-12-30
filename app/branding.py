"""
The shop's name, logo and colour for every page, from Settings → Business Profile (BPS and the default look until
they're set). Kept in memory: loaded at startup and refreshed when the business profile or its look is saved.

The colour is the shop's brand colour, usually taken from its logo. Everything else is worked out from it so text
stays readable whatever is picked (DEC-114, DEC-115):
- the colour itself is used only for shapes (the strip on the header, the mark);
- buttons, links and the current page use it darkened until it is 4.5:1 against white, both ways;
- tints for selected items and the register's money buttons. Charts keep their own colours (DEC-116).
With no colour saved, theme.css's defaults apply (the Ditto Digital PrintShop look).
"""
import hashlib
import math
import re
from html import escape
from typing import Optional

from markupsafe import Markup
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select
from app import clock

# Logos: PNG, JPEG or WebP, recognised by their first bytes (not the file name). SVG is refused: it can carry scripts.
LOGO_MAX_BYTES = 1024 * 1024
_LOGO_TYPES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
DEFAULT_COLOR = "#f03612"  # theme.css's --logo-red

_name = ""
_color: Optional[str] = None
_logo: Optional[bytes] = None
_logo_mime: Optional[str] = None
_logo_version = ""
# The owner (business_profiles.admin_user_id) and whether their Taxes page is on (BPS-342), for the header's link.
_owner_id: Optional[int] = None
_tax_page = False


def shop_name() -> str:
    return _name or "BPS"


def set_shop_name(name: str) -> None:
    global _name
    words = " ".join(str(name or "").split())
    # Stored in capitals (text fields are saved uppercase); shown in title case, e.g. "Sample Print Shop".
    _name = words.title() if words.isupper() else words


def set_look(color: Optional[str], logo: Optional[bytes], logo_mime: Optional[str]) -> None:
    global _color, _logo, _logo_mime, _logo_version
    _color = color.lower() if color and HEX_COLOR.match(color) else None
    _logo = logo or None
    _logo_mime = logo_mime if _logo else None
    _logo_version = hashlib.sha256(_logo).hexdigest()[:12] if _logo else ""


def set_owner(owner_id: Optional[int], tax_page: bool) -> None:
    global _owner_id, _tax_page
    _owner_id = owner_id
    _tax_page = bool(tax_page)


def taxes_enabled() -> bool:
    """Whether this server has the Taxes page at all (TAXES_PAGE=1, the shop computer only; BPS-347)."""
    from pos import taxes_enabled as enabled

    return enabled()


def taxes_link(user) -> bool:
    """The header shows Taxes only to the owner, and only once they've turned the page on (BPS-342), on a server that
    has it (BPS-347)."""
    return bool(user and _tax_page and _owner_id is not None and getattr(user, "id", None) == _owner_id
                and taxes_enabled())


def set_branding(profile) -> None:
    """Show this business profile's name, colour and logo on every page."""
    set_shop_name(profile.business_name if profile else "")
    set_owner(getattr(profile, "admin_user_id", None), getattr(profile, "tax_page", False))
    set_look(getattr(profile, "brand_color", None), getattr(profile, "logo_data", None), getattr(profile, "logo_mime", None))


async def load_branding(db: AsyncSession) -> None:
    from app.models import BusinessProfile

    profile = (await db.execute(select(BusinessProfile).order_by(BusinessProfile.id).limit(1))).scalar_one_or_none()
    set_branding(profile)


def logo_type(data: bytes) -> Optional[str]:
    """The image type of an uploaded logo, or None when it isn't a PNG, JPEG or WebP."""
    for magic, mime in _LOGO_TYPES:
        if data.startswith(magic):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def current_logo() -> tuple[Optional[bytes], Optional[str]]:
    return _logo, _logo_mime


def brand_color() -> str:
    """The saved brand colour, or the default; for the colour picker."""
    return _color or DEFAULT_COLOR


def has_custom_color() -> bool:
    return _color is not None


def logo_url() -> str:
    return f"/branding/logo?v={_logo_version}" if _logo else ""


def mark_url() -> str:
    """A square mark with the shop's initial on its colour, used when no logo is uploaded (header, tab icon)."""
    return f"/branding/mark.svg?v={hashlib.sha256((brand_color() + shop_name()).encode()).hexdigest()[:12]}"


def icon_url() -> str:
    return logo_url() or mark_url()


def mark_svg() -> str:
    initial = escape((shop_name().strip()[:1] or "B").upper())
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        f'<rect width="64" height="64" rx="14" fill="{brand_color()}"/>'
        '<text x="32" y="45" text-anchor="middle" font-family="Arial, Helvetica, sans-serif" font-size="38" '
        f'font-weight="700" fill="#ffffff">{initial}</text></svg>'
    )


# --- Colour --------------------------------------------------------------------------------------------------------

def _hex_to_rgb(color: str) -> tuple[float, float, float]:
    return tuple(int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def _rgb_to_hex(rgb) -> str:
    return "#" + "".join(f"{round(min(1.0, max(0.0, c)) * 255):02x}" for c in rgb)


def _to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _from_linear(c: float) -> float:
    return 12.92 * c if c <= 0.0031308 else 1.055 * max(c, 0.0) ** (1 / 2.4) - 0.055


def contrast(a: str, b: str) -> float:
    """WCAG 2 contrast ratio between two colours."""
    def lum(color):
        r, g, b_ = (_to_linear(c) for c in _hex_to_rgb(color))
        return 0.2126 * r + 0.7152 * g + 0.0722 * b_

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _to_oklch(color: str) -> tuple[float, float, float]:
    r, g, b = (_to_linear(c) for c in _hex_to_rgb(color))
    l_ = math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m_ = math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s_ = math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    A = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    B = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return L, math.hypot(A, B), math.atan2(B, A)


def _oklch_to_linear(L: float, C: float, H: float) -> tuple[float, float, float]:
    A, B = C * math.cos(H), C * math.sin(H)
    l_ = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3
    m_ = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3
    s_ = (L - 0.0894841775 * A - 1.2914855480 * B) ** 3
    return (
        4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
        -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
        -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
    )


def _oklch_hex(L: float, C: float, H: float) -> str:
    """The colour at this lightness and hue, with its chroma lowered until it fits on screen."""
    while True:
        rgb = _oklch_to_linear(L, C, H)
        if all(-1e-4 <= c <= 1 + 1e-4 for c in rgb) or C < 0.005:
            return _rgb_to_hex(_from_linear(c) for c in rgb)
        C -= 0.002


def _darken_until(color: str, ratio: float) -> str:
    """The colour, darkened in its own hue until it has this contrast with white."""
    L, C, H = _to_oklch(color)
    out = color
    while contrast(out, "#ffffff") < ratio and L > 0.05:
        L -= 0.01
        out = _oklch_hex(L, C, H)
    return out


def _mix_with_white(color: str, amount: float) -> str:
    return _rgb_to_hex(1 - amount * (1 - c) for c in _hex_to_rgb(color))


def palette(color: str) -> dict[str, str]:
    """theme.css's colour names, worked out from one brand colour."""
    color = color.lower()
    primary = _darken_until(color, 4.5)
    names = {
        "logo-red": color,
        "primary": primary,
        "primary-hover": _darken_until(primary, 7.0),
        "focus-ring": primary,
        "primary-tint": _mix_with_white(primary, 0.1),
        "primary-line": _mix_with_white(primary, 0.3),
    }
    return names


def brand_style() -> Markup:
    """A <style> setting the saved brand colour's palette, after theme.css; nothing with the default look."""
    if not _color:
        return Markup("")
    rules = "".join(f"--{name}:{value};" for name, value in palette(_color).items())
    return Markup(f"<style>:root{{{rules}}}</style>")


def install(templates) -> None:
    """Make the shared header's helpers available to a set of templates."""
    from app.rights import has_right

    templates.env.globals["shop_name"] = shop_name
    templates.env.globals["shop_timezone"] = clock.SHOP_TIMEZONE.key  # pages read dates on the shop's clock (BPS-292)
    templates.env.globals["brand_style"] = brand_style
    templates.env.globals["brand_logo_url"] = logo_url
    templates.env.globals["brand_mark_url"] = mark_url
    templates.env.globals["brand_icon_url"] = icon_url
    templates.env.globals["brand_color"] = brand_color
    templates.env.globals["brand_has_custom_color"] = has_custom_color
    templates.env.globals["taxes_link"] = taxes_link
    templates.env.globals["taxes_enabled"] = taxes_enabled
    templates.env.globals.setdefault("has_right", has_right)
    templates.env.globals.setdefault("pos_enabled", False)
