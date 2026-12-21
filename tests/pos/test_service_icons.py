"""Emoji under the register's button labels (BPS-331): guessed from the service's name until one is picked in Settings.
What the buttons show, text, icon or both, is the shop's setting, which each user may change for themselves (BPS-332)."""
from sqlmodel import Session, select

from app.models import UserAccount
from pos.icons import BANK, CASH, DEFAULT, FIXED, ICONS, guess, icon_for, label_style, wallet_icon
from pos.models import PosService, PosSettings
from tests.conftest import ENCODER_PHONE, ENCODER_PIN


def test_the_guess_follows_the_name():
    assert guess("PRINTING") == "🖨️" and guess("XEROX") == "📑" and guess("PHOTOCOPY") == "📑"
    assert guess("ID PICTURE") == "📸" and guess("TARPAULIN") == "🚩" and guess("LAMINATION") == "🛡️"
    assert guess("SLIDE SHOW") == DEFAULT  # "ID" only as a word
    assert guess("") == DEFAULT
    assert set(FIXED) == {"load", "cash_in", "cash_out", "bill"}
    assert all(emoji in ICONS for _, emoji in __import__("pos.icons", fromlist=["GUESSES"]).GUESSES)


def service(shop, name: str) -> PosService:
    with Session(shop.engine) as s:
        found = s.exec(select(PosService).where(PosService.name == name)).first()
    return found or shop.add(PosService(name=name, sort_order=99))


def test_buttons_show_the_icon_under_the_label_and_settings_change_it(shop):
    printing = service(shop, "PRINTING")
    page = shop.client.get("/pos").text
    assert '<span class="btn-text">PRINTING</span><span class="svc-icon" aria-hidden="true">🖨️</span>' in page
    assert f'<span class="btn-text">LOAD</span><span class="svc-icon" aria-hidden="true">{FIXED["load"]}</span>' in page

    r = shop.client.post(f"/pos/settings/services/{printing.id}/icon", data={"icon": "🎨"}, follow_redirects=False)
    assert r.status_code == 303
    assert '<span class="btn-text">PRINTING</span><span class="svc-icon" aria-hidden="true">🎨</span>' in shop.client.get("/pos").text
    settings = shop.client.get("/pos/settings").text
    assert 'value="🎨" selected' in settings and ">Auto</option>" in settings

    shop.client.post(f"/pos/settings/services/{printing.id}/icon", data={"icon": "💣"})  # not in the set: refused
    with Session(shop.engine) as s:
        assert s.get(PosService, printing.id).icon == "🎨"

    shop.client.post(f"/pos/settings/services/{printing.id}/icon", data={"icon": ""})  # back to the guess
    with Session(shop.engine) as s:
        saved = s.get(PosService, printing.id)
    assert saved.icon is None and icon_for(saved) == "🖨️"


def test_encoders_cant_change_icons(shop):
    printing = service(shop, "PRINTING")
    shop.add_user(ENCODER_PHONE, ENCODER_PIN, "encoder", "ENCODER")
    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)
    shop.client.post(f"/pos/settings/services/{printing.id}/icon", data={"icon": "🎨"})
    with Session(shop.engine) as s:
        assert s.get(PosService, printing.id).icon is None


def test_label_styles_and_paid_with_icons():
    assert label_style("text") == "text" and label_style("text", "icon") == "icon"  # the user's own choice wins
    assert label_style("text", None) == "text" and label_style(None) == "both" and label_style("bad", "bad") == "both"
    assert wallet_icon("GCASH SHOP") == "💙" and wallet_icon("MAYA 1") == "💚" and wallet_icon("SHOPEEPAY") == "📲"


def register_class(shop) -> str:
    page = shop.client.get("/pos").text
    return page.split('<section id="tab-shop" class="register ', 1)[1].split('"', 1)[0]


def test_the_shop_chooses_and_each_user_may_change_it(shop):
    page = shop.client.get("/pos").text
    assert register_class(shop) == "labels-both"
    assert f'<span class="pay-icon" aria-hidden="true">{CASH}</span><span class="btn-text">Cash</span>' in page
    assert f'<span class="pay-icon" aria-hidden="true">{BANK}</span><span class="btn-text">BDO</span>' in page

    r = shop.client.post("/pos/settings/business", data={"receipt_footer": "THANK YOU", "default_starting_cash": "0",
                                                         "button_labels": "text"}, follow_redirects=False)
    assert r.status_code == 303
    assert register_class(shop) == "labels-text"
    assert "Shop's (text only)" in shop.client.get("/pos").text

    r = shop.client.post("/pos/api/me/button-labels", json={"labels": "icon"})
    assert r.json() == {"labels": "icon", "own": "icon"}
    assert register_class(shop) == "labels-icon"
    assert shop.client.post("/pos/api/me/button-labels", json={"labels": "big"}).status_code == 400

    assert shop.client.post("/pos/api/me/button-labels", json={"labels": ""}).json()["labels"] == "text"  # back to the shop's
    shop.client.post("/pos/settings/business", data={"receipt_footer": "THANK YOU", "button_labels": "huge"})
    with Session(shop.engine) as s:
        assert s.exec(select(PosSettings)).first().button_labels == "text"  # refused
        assert all(u.button_labels is None for u in s.exec(select(UserAccount)).all())


def test_an_encoders_choice_is_their_own(shop):
    shop.add_user(ENCODER_PHONE, ENCODER_PIN, "encoder", "ENCODER")
    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)
    assert shop.client.post("/pos/api/me/button-labels", json={"labels": "icon"}).status_code == 200
    assert register_class(shop) == "labels-icon"
    with Session(shop.engine) as s:
        owners = {u.phone: u.button_labels for u in s.exec(select(UserAccount)).all()}
    assert owners[ENCODER_PHONE] == "icon" and list(owners.values()).count("icon") == 1


# A made-up image: only its first bytes matter to the check (never a real brand logo in the tests).
SAMPLE_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def test_paid_with_logos_upload_show_and_remove(shop):
    from pos.models import PosButtonImage, PosWallet

    with Session(shop.engine) as s:
        wallet = s.exec(select(PosWallet)).first()
    key = f"wallet-{wallet.id}"
    r = shop.client.post(f"/pos/settings/images/{key}", files={"logo": ("logo.png", SAMPLE_PNG, "image/png")},
                         follow_redirects=False)
    assert r.status_code == 303
    page = shop.client.get("/pos").text
    assert f'<img class="pay-icon pay-logo" src="/pos/button-image/{key}?v=' in page
    assert '<span class="pay-icon" aria-hidden="true">💵</span><span class="btn-text">Cash</span>' in page  # no logo: emoji
    served = shop.client.get(f"/pos/button-image/{key}")
    assert served.content == SAMPLE_PNG and served.headers["content-type"] == "image/png"
    assert "nosniff" in served.headers["x-content-type-options"]
    assert f'src="/pos/button-image/{key}?v=' in shop.client.get("/pos/settings").text

    svg = b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'
    for bad in (("logo.svg", svg, "image/svg+xml"), ("big.png", SAMPLE_PNG + b"\x00" * (1024 * 1024), "image/png")):
        shop.client.post("/pos/settings/images/bank-BDO", files={"logo": bad})
    shop.client.post("/pos/settings/images/wallet-99999", files={"logo": ("x.png", SAMPLE_PNG, "image/png")})
    shop.client.post("/pos/settings/images/anything", files={"logo": ("x.png", SAMPLE_PNG, "image/png")})
    with Session(shop.engine) as s:
        assert [row.key for row in s.exec(select(PosButtonImage)).all()] == [key]  # SVG, too big and unknown keys refused

    shop.client.post(f"/pos/settings/images/{key}", data={"remove": "1"})
    assert shop.client.get(f"/pos/button-image/{key}").status_code == 404
    assert f"/pos/button-image/{key}" not in shop.client.get("/pos").text


def test_encoders_see_logos_but_cant_upload_them(shop):
    shop.client.post("/pos/settings/images/cash", files={"logo": ("logo.png", SAMPLE_PNG, "image/png")})
    shop.add_user(ENCODER_PHONE, ENCODER_PIN, "encoder", "ENCODER")
    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)
    assert shop.client.get("/pos/button-image/cash").content == SAMPLE_PNG
    shop.client.post("/pos/settings/images/cash", data={"remove": "1"})
    assert shop.client.get("/pos/button-image/cash").status_code == 200  # still there


def test_a_service_can_use_its_own_picture(shop):
    from pos.models import PosButtonImage

    printing = service(shop, "PRINTING")
    key = f"service-{printing.id}"
    r = shop.client.post(f"/pos/settings/images/{key}", files={"logo": ("printer.png", SAMPLE_PNG, "image/png")},
                         follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("#services")
    page = shop.client.get("/pos").text
    assert f'<span class="btn-text">PRINTING</span><img class="svc-icon svc-img" src="/pos/button-image/{key}?v=' in page
    assert shop.client.get(f"/pos/button-image/{key}").content == SAMPLE_PNG
    assert f'src="/pos/button-image/{key}?v=' in shop.client.get("/pos/settings").text
    shop.client.post("/pos/settings/images/service-99999", files={"logo": ("x.png", SAMPLE_PNG, "image/png")})
    with Session(shop.engine) as s:
        assert [row.key for row in s.exec(select(PosButtonImage)).all()] == [key]  # unknown services refused

    shop.client.post(f"/pos/settings/images/{key}", data={"remove": "1"})
    assert '<span class="btn-text">PRINTING</span><span class="svc-icon" aria-hidden="true">🖨️</span>' in shop.client.get("/pos").text


def test_logos_uploaded_before_0012_are_kept(tmp_path, monkeypatch):
    # 0011 kept the Paid with logos in pos_pay_logos; 0012 moves them to pos_button_images with the service pictures.
    import sqlite3

    from tests.pos.test_schema import start_app

    db = tmp_path / "bills_admin.db"
    start_app(db, monkeypatch)  # a new database, at the newest version
    with sqlite3.connect(db) as conn:  # wound back to how 0011 left it, with one logo uploaded
        conn.execute("ALTER TABLE pos_button_images RENAME TO pos_pay_logos")
        conn.execute("INSERT INTO pos_pay_logos (key, data, mime, version, updated_at) VALUES "
                     "('bank-BDO', ?, 'image/png', 'v1', '2026-12-21 10:00:00')", (SAMPLE_PNG,))
        conn.execute("UPDATE alembic_version SET version_num = '0011_button_icons'")
    start_app(db, monkeypatch)
    with sqlite3.connect(db) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        rows = conn.execute("SELECT key, version FROM pos_button_images").fetchall()
    assert "pos_pay_logos" not in tables and rows == [("bank-BDO", "v1")]
