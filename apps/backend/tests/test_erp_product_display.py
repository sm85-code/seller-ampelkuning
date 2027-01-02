from types import SimpleNamespace
from unittest.mock import patch

from seller.erp_product_read import read_display_detail


def test_display_uses_verified_product_identity():
    binding=SimpleNamespace(platform="shopee",easyboss_id="12",marketplace_id="34")
    with patch("seller.erp_product_read.product_target",return_value="target"), patch(
        "seller.erp_product_read.read_product_core",return_value=({}, "56", {"imageUrls":["https://example.com/photo"]}, None)
    ) as read:
        result=read_display_detail(None,None,[],"account",binding,"56")
    read.assert_called_once_with(None,[],"target",expected_native_id="56",fast_read=True)
    assert result["item_id"]=="56" and result["shop_id"]=="12"
    assert result["writes_enabled"] is False
