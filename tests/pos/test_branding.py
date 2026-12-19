"""The shop's look: the admin sets a logo and a brand colour in Settings, and every page follows (DEC-115)."""
import pytest

from app import branding
from tests.conftest import ENCODER_PHONE, ENCODER_PIN

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 64
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def save_look(client, color="#f03612", logo=None, **extra):
    files = {"logo": ("logo.png", logo, "image/png")} if logo is not None else {"logo": ("", b"", "application/octet-stream")}
    return client.post("/admin/settings/look", data={"brand_color": color, **extra}, files=files, follow_redirects=False)


@pytest.mark.parametrize("color", ["#f03612", "#ffed00", "#1565c0", "#00ff00", "#ffffff", "#000000", "#7a3cff"])
def test_any_brand_colour_gives_readable_buttons_and_links(color):
    names = branding.palette(color)
    assert names["logo-red"] == color
    # White text on a button and coloured text on white both reach 4.5:1; hover is darker still.
    assert branding.contrast(names["primary"], "#ffffff") >= 4.5
    assert branding.contrast(names["primary-hover"], "#ffffff") >= 7.0
    # The heatmap runs light to dark.
    heat = [branding.contrast(names[f"heat-{i}"], "#ffffff") for i in range(1, 8)]
    assert heat == sorted(heat)


def test_the_default_look_until_the_admin_sets_one(shop):
    page = shop.client.get("/admin/settings").text
    assert "<style>:root{" not in page  # theme.css's defaults
    assert 'class="app-mark" src="/branding/mark.svg?v=' in page and "app-logo" not in page
    mark = shop.client.get("/branding/mark.svg")
    # The shop name's initial (the fixture adds its profile after startup, so the header still says BPS here).
    assert mark.headers["content-type"].startswith("image/svg+xml") and f">{branding.shop_name()[0]}</text>" in mark.text
    assert shop.client.get("/branding/logo").status_code == 404


@pytest.mark.parametrize("image,mime", [(PNG, "image/png"), (JPEG, "image/jpeg"), (WEBP, "image/webp")])
def test_an_uploaded_logo_shows_in_the_header_and_tab(shop, image, mime):
    r = save_look(shop.client, logo=image)
    assert r.status_code == 303 and "success" in r.headers["location"]
    page = shop.client.get("/pos").text
    url = branding.logo_url()
    assert url.startswith("/branding/logo?v=") and f'class="app-logo" src="{url}"' in page
    assert f'<link rel="icon" href="{url}">' in page
    served = shop.client.get(url)
    assert served.content == image and served.headers["content-type"] == mime
    assert served.headers["x-content-type-options"] == "nosniff"
    # Only the logo changed: the picker was left on the default colour, so the default look stays.
    assert branding.has_custom_color() is False and "<style>:root{" not in page


@pytest.mark.parametrize("data,message", [(SVG, "PNG, JPEG or WebP"), (b"hello", "PNG, JPEG or WebP"),
                                          (PNG + b"\x00" * branding.LOGO_MAX_BYTES, "under 1 MB")])
def test_a_file_that_isnt_a_small_image_is_refused(shop, data, message):
    r = save_look(shop.client, logo=data)
    assert "error" in r.headers["location"]
    assert message in shop.client.get(r.headers["location"]).text
    assert branding.logo_url() == ""


def test_the_logo_can_be_removed(shop):
    save_look(shop.client, logo=PNG)
    assert branding.logo_url()
    save_look(shop.client, remove_logo="on")
    assert branding.logo_url() == "" and "app-mark" in shop.client.get("/pos").text


def test_a_brand_colour_restyles_every_page_until_reset(shop):
    r = save_look(shop.client, color="#1565C0")
    assert "success" in r.headers["location"]
    for path in ("/pos", "/admin/records", "/auth/signin"):
        assert "<style>:root{--logo-red:#1565c0;--primary:" in shop.client.get(path).text
    assert 'value="#1565c0"' in shop.client.get("/admin/settings").text
    assert "error" in save_look(shop.client, color="red").headers["location"]
    assert branding.brand_color() == "#1565c0"
    save_look(shop.client, color="#1565c0", default_color="on")
    assert branding.has_custom_color() is False and "<style>:root{" not in shop.client.get("/pos").text


def test_only_the_admin_sets_the_look(shop):
    shop.add_user(ENCODER_PHONE, ENCODER_PIN, "encoder", "ANA")
    shop.sign_in(ENCODER_PHONE, ENCODER_PIN)
    r = save_look(shop.client, color="#1565c0", logo=PNG)
    assert r.status_code in (302, 303, 401, 403) and "success" not in r.headers.get("location", "")
    assert branding.has_custom_color() is False and branding.logo_url() == ""


def test_the_database_page_shows_the_logo_by_its_size(shop):
    save_look(shop.client, logo=PNG)
    page = shop.client.get("/admin/database?table=business_profiles").text
    assert f"(image, {len(PNG):,} bytes)" in page
