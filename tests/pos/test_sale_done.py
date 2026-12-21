"""The last sale saved and its change show beside Park and Save & Print, where the cashier is looking (BPS-336)."""


def test_the_saved_message_sits_with_the_sale_buttons(shop):
    page = shop.client.get("/pos").text
    done, park, save = (page.index(f'id="{name}"') for name in ("saleDone", "parkSale", "saveSale"))
    assert done < park < save and park - done < 300  # in the same row, just before Park
    script = shop.client.get("/pos/static/js/register.js").text
    assert "saleDone(\n                `Saved ${" in script and "the next sale has started" in script
