from types import SimpleNamespace
import pytest
from seller import product_actions as p

ROW={"skuCount":"0","skus":[],"platformItemId":"I","shopId":"S"}
DETAIL={"hasModel":False,"platformItemId":"I","shopId":"S","modelList":[{"modelId":"0","priceInfo":{"originalPrice":53960},"stockInfo":{"currentStock":9999}}]}

def test_verified_single_model_and_actual_batch_contract():
    snapshot=p.verified_snapshot(ROW,"shopee",DETAIL)
    assert snapshot=={"0":{"item_sku_id":None,"price":53960,"stock":9999}}
    target=SimpleNamespace(platform="shopee",store_id="S")
    for kind,before,after in (("price",53960,55000),("stock",9999,10)):
        sku={"skuId":0,"isMock":True,kind:before}
        if kind=="stock":
            sku["sellerStock"]=[{"locationId":"IDZ","stock":before}]
        result={"result":"success","itemList":[{"shopId":"S","platformItemId":"I","oldValue":{"skus":[sku]}}]}
        old,new=p.batch_values(result,target,"I",kind,"0",snapshot,after)
        assert old["skus"][0][kind]==before
        assert new["skus"][0][kind]==after
        if kind=="stock":
            assert new["skus"][0]["sellerStock"][0]["stock"]==after

@pytest.mark.parametrize("change",[{"hasModel":True},{"platformItemId":"OTHER"},{"shopId":"OTHER"},{"modelList":[]},{"modelList":[{"modelId":"1"}]}])
def test_single_model_rejects_unverified_shape(change):
    with pytest.raises(p.ProductDenied):
        p.verified_snapshot(ROW,"shopee",{**DETAIL,**change})
