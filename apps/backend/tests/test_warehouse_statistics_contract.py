from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlencode,parse_qs
from seller.mcp_catalog import Empty,WarehouseReport,CATALOG
from seller.remaining_reads import remaining_payload
from seller.shipping_contract import form_fields

def test_official_warehouse_statistics_forms():
    day=(datetime.now(ZoneInfo("Asia/Jakarta")).date()-timedelta(days=2)).isoformat()
    filters={"goodsSkuOuterIds":"","goodsSkuOuterIdsRp":"ss","goodsName":"","gmtStart":day,"gmtEnd":day}
    scope=WarehouseReport(warehouse_id="WAREHOUSE")
    key="warehouse_goods_sales_summary"
    assert (CATALOG[key].method,CATALOG[key].path)==("POST","/api/stat/goods/getGoodsSaleSumData")
    assert form_fields(remaining_payload(key,scope,["SHOP1","SHOP2"]))=={**filters,"warehouseIds[0]":"WAREHOUSE","shopIds[0]":"SHOP1","shopIds[1]":"SHOP2","bundleGoodsSaleSearchType":"subSkuCount","shopFilterType":"shopId"}
    key="warehouse_stock_movement_count"
    assert (CATALOG[key].method,CATALOG[key].path)==("POST","/api/stat/goods/getGoodsStockOutInDataList")
    assert form_fields(remaining_payload(key,scope))=={**filters,"warehouseIds[0]":"WAREHOUSE","sortField":"endDtStockNum","sortType":"desc","page":"1","pageSize":"20"}
    key="packaging_usage_summary"
    assert (CATALOG[key].method,CATALOG[key].path)==("GET","/api/stat/goods/getPackagingSumData")
    query=urlencode(remaining_payload(key,Empty(),["SHOP1","SHOP2"]),doseq=True)
    assert parse_qs(query,keep_blank_values=True)=={"page":["1"],"pageSize":["20"],"gmtStart":[day],"gmtEnd":[day],"sortField":[""],"sortType":[""],"packagingCodesRp":["ss"],"packagingCodes":[""],"name":[""],"shopFilterType":["shopId"],"shopIds[]":["SHOP1","SHOP2"]}
