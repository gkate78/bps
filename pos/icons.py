"""
Emoji under the labels of the register's buttons (BPS-331, DEC-120).

Each service picks one from ICONS in Register settings; until it does (icon is empty), one is guessed from its name.
LOAD, CASH-IN, CASH-OUT and BILL have fixed ones, and so do the Paid with choices (cash, each GCash/Maya account, banks).
Only emoji from Unicode 11 or older, so Windows 10 shows them all.

What the buttons show (LABEL_STYLES) is the shop's choice in Register settings, which each user may change for
themselves on the register (BPS-332).
"""

# emoji → what it stands for, as listed in the Settings picker
ICONS = {
    "🖨️": "Printer",
    "📑": "Copies",
    "📄": "Document",
    "📸": "Camera",
    "🖼️": "Picture",
    "💌": "Invitation",
    "🎉": "Party",
    "🛡️": "Lamination",
    "🚩": "Banner",
    "🔍": "Scan",
    "✏️": "Supplies",
    "📦": "Box",
    "✂️": "Cutting",
    "🎨": "Design",
    "📎": "Binding",
    "📌": "Other",
}
DEFAULT = "📌"
# Looked for in the name in this order (PHOTOCOPY is copies, not a photo).
GUESSES = (
    ("XEROX", "📑"),
    ("COPY", "📑"),
    ("PRINT", "🖨️"),
    ("PICTURE", "📸"),
    ("PHOTO", "📸"),
    ("INVIT", "💌"),
    ("LAMIN", "🛡️"),
    ("TARP", "🚩"),
    ("BANNER", "🚩"),
    ("SCAN", "🔍"),
    ("SUPPL", "✏️"),
    ("DESIGN", "🎨"),
    ("BIND", "📎"),
)
FIXED = {"load": "📱", "cash_in": "💵", "cash_out": "💸", "bill": "🧾"}


def guess(name: str) -> str:
    upper = (name or "").upper()
    for key, emoji in GUESSES:
        if key in upper:
            return emoji
    return "📸" if "ID" in upper.split() else DEFAULT


def icon_for(service) -> str:
    """The service's chosen icon, or the guess from its name."""
    chosen = getattr(service, "icon", None)
    return chosen if chosen in ICONS else guess(getattr(service, "name", ""))


# Paid with: cash, the shop's GCash/Maya accounts (by name) and the banks.
CASH = "💵"
BANK = "🏦"


def wallet_icon(name: str) -> str:
    upper = (name or "").upper()
    if "GCASH" in upper:
        return "💙"
    if "MAYA" in upper:
        return "💚"
    return "📲"


# What the register's buttons show. A user's own choice wins; empty follows the shop's.
LABEL_STYLES = {"both": "Text and icon", "text": "Text only", "icon": "Icon only"}
DEFAULT_STYLE = "both"


def label_style(shop_style, user_style=None) -> str:
    if user_style in LABEL_STYLES:
        return user_style
    return shop_style if shop_style in LABEL_STYLES else DEFAULT_STYLE
