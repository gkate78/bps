"""Settings → Other Payment Channels: each control in its own column, tied to its row's form (BPS-338)."""
import re

from sqlmodel import Session, select

from app.models import PaymentChannel


def test_each_channel_row_has_one_control_per_column_and_saves(shop):
    client = shop.client
    client.post("/admin/settings/payment-channels", data={"code": "CC_SAMPLE", "name": "", "fee": "10", "is_active": "1"})
    page = client.get("/admin/settings").text
    row = re.search(r"<tr>\s*<td><strong>CC_SAMPLE</strong></td>(.*?)</tr>", page, re.S).group(1)
    assert 'colspan' not in row and row.count("<td") == 4  # name, fee, Active, Save
    form_id = re.search(r'<form id="([^"]+)"', row).group(1)
    assert all(f'form="{form_id}"' in field for field in re.findall(r"<input[^>]*name=\"(?:name|fee|is_active)\"[^>]*>", row))

    # What the browser sends from that row: the inputs tied to the form; unticked Active sends nothing.
    client.post("/admin/settings/payment-channels", data={"code": "CC_SAMPLE", "name": "SHOP CARD", "fee": "15.50"})
    with Session(shop.engine) as s:
        saved = s.exec(select(PaymentChannel).where(PaymentChannel.code == "CC_SAMPLE")).one()
    assert (saved.name, saved.fee, saved.is_active) == ("SHOP CARD", 15.5, False)
