import pytest
from seller.display_data import enrich_order, enrich_product, product_detail_fields, media_url, masked_name, order_phase
from seller.mcp_read import output, normalized_status
from seller.mcp_catalog import resolve
from seller.order_actions import label_allowed

@pytest.mark.parametrize("platform,source,package,base,expected",[
 ("lazada","pending","packed","to_ship","packed"),
 ("lazada","ready_to_ship",None,"to_ship","ready_to_ship"),
 ("lazada","delivered","delivered","completed","delivered"),
 ("lazada","shipped","shipped","shipping","shipping"),
 ("shopee","PROCESSED",None,"to_process","to_process_easyboss"),
 ("shopee","PROCESSED",None,"to_ship","awaiting_collection"),
 ("shopee","TO_CONFIRM_RECEIVE",None,"shipping","awaiting_receipt"),
 ("tiktok","AWAITING_COLLECTION",None,"to_ship","awaiting_collection"),
 ("tiktok","PARTIALLY_SHIPPING",None,"shipping","partially_shipping"),
 ("tiktok","DELIVERED",None,"shipping","delivered"),
 ("tiktok","DELIVERED",None,"completed","completed"),
 ("tiktok","COMPLETED",None,"completed","completed"),
 ("shopee","IN_CANCEL",None,"cancelled","cancel_requested"),
 ("shopee","CANCELLED",None,"cancelled","cancelled"),
 ("lazada","pending",None,"unpaid","unpaid"),
 ("tiktok","ON_HOLD",None,"hold","hold"),
 ("tiktok","IN_TRANSIT",None,"return","return"),
 ("shopee","READY_TO_SHIP",None,"to_process","to_process"),
])
def test_phase(platform,source,package,base,expected):
 assert order_phase(dict(platform=platform,platformOrderStatus=source,platformPackageStatus=package,order_status=base))==expected

def test_hold_and_partial_mapping():
 assert normalized_status({"platformOrderStatus":"ON_HOLD"},"waitProcess")=="hold"
 assert normalized_status({"platformOrderStatus":"PARTIALLY_SHIPPING"},"all")=="shipping"
 assert order_phase({"platformOrderStatus":"AWAITING_SHIPMENT","order_status":"to_process","isOnHoldOrder":True})=="hold"

def test_order_projection_and_privacy():
 raw={"shopId":"s","opOrderPackageId":"p","shopName":"Toko","logisticsNo":"TRK",
      "gmtLastDelivery":"2026-12-21T12:00:00Z","orderInfo":{"platformOrderSn":"o","platform":"lazada",
      "platformOrderStatus":"pending","buyerUsername":"Customer","buyerMessage":"A note","email":"private",
      "orderAmount":"10000","paymentMethod":"COD","gmtLastDelivery":None},"platformPackageStatus":"packed",
      "consigneeInfo":{"city":"City","name":"Masked","phone":"0123","fullAddress":"Street","email":"private"},
      "items":{"line":{"opOrderItemId":999999999999999999,"title":"Product","quantity":"2",
                       "skuSubName":"Variant","picUrl":"https://example.invalid/image.png","password":"secret"}},
      "orderPackageAmountDetail":{"payAmount":"10000","incomeDetail":{"commissionFee":"1000","secret":"never"}}}
 _,a=resolve("orders",{"platform":"lazada"})
 item=output("orders",{"packageList":[raw],"total":1},a,[])["orders"][0]
 assert item["shopName"]=="Toko" and item["buyerDisplay"]=="C***" and item["city"]=="City"
 assert item["order_phase"]=="packed" and item["gmtLastDelivery"]==raw["gmtLastDelivery"]
 assert item["items"][0]["opOrderItemId"]=="999999999999999999"
 assert item["items"][0]["picUrl"]=="https://example.invalid/image.png"
 assert "recipient" not in item and "incomeDetail" not in item and "private" not in str(item)
 _,b=resolve("order_detail",{"order_number":"o"})
 mcp=output("order_detail",{"packageList":[raw]},b,[])["orders"][0]
 assert "recipient" not in mcp and mcp["incomeDetail"]=={"commissionFee":"1000"}
 dash=output("order_detail",{"packageList":[raw]},b,[],dashboard_detail=True)["orders"][0]
 assert dash["recipient"]["fullAddress"]=="Street" and "email" not in dash["recipient"]
 assert dash["amountDetail"]["payAmount"]=="10000"
 item={"order_status":"unknown"}
 enrich_order(item,{"orderInfo":{},"items":{"bad":None},"orderPackageAmountDetail":{}},[],detail=True)
 assert item["items"]==[] and item["amountDetail"]=={}
 assert masked_name("M***",[])=="M***" and masked_name("",[]) is None
 assert media_url("javascript:alert(1)",[]) is None and media_url(None,[]) is None
 assert media_url("https://x.invalid/SECRET",["SECRET"]) is None

def test_product_projection():
 item={"skus":[{"picUrl":"https://example.invalid/v.jpg"}]}
 enrich_product(item,{"shopId":"s","picUrl":"https://example.invalid/p.jpg",
   "shopInfo":{"shopId":"s","platformShopName":"Toko","secret":"never"}},[])
 assert item["platformShopName"]=="Toko" and item["picUrl"].endswith("p.jpg")
 assert item["skus"][0]["picUrl"].endswith("v.jpg")
 unrelated={}
 enrich_product(unrelated,{"shopId":"s","shopInfo":{"shopId":"other","platformShopName":"Wrong"}},[])
 assert "platformShopName" not in unrelated
 detail=product_detail_fields({"platformItemId":999999999999999999,"description":"x"*3000,
   "imageUrls":["https://example.invalid/p.jpg","http://insecure.invalid","https://example.invalid/SECRET"],
   "dimension":{"packageLength":10,"password":"never"},"attributeList":[{"attributeId":7,"attributeValueList":[{"valueId":8,"customValue":"value"}]}],
   "subAttributeValueMap":{"Color":"Red","accessToken":"bad","SECRET":"secret"},
   "saleAttributeValueMap":{"Color":{"Red":{"imgUrls":["https://example.invalid/r.jpg"]}}},
   "skuMap":{";Red;":{"platformSkuId":123,"stock":1}},
   "unreviewed":"bad","cookie":"never"},["SECRET"])
 assert detail["platformItemId"]=="999999999999999999"
 assert len(detail["description"])==3000 and detail["imageUrls"]==["https://example.invalid/p.jpg",None,None]
 assert detail["dimension"]=={"packageLength":10}
 assert detail["attributeList"][0]["attributeId"]=="7"
 assert detail["subAttributeValueMap"]=={"Color":"Red"}
 assert detail["saleAttributeValueMap"]["Color"]["Red"]["imgUrls"]==["https://example.invalid/r.jpg"]
 assert detail["skuMap"][";Red;"]["platformSkuId"]=="123"
 assert "cookie" not in detail and "unreviewed" not in detail
 assert product_detail_fields({1:"bad"},[])=={}
 assert product_detail_fields("x",[],depth=9) is None

def test_label_eligibility():
 sh={"platform":"shopee","platformOrderStatus":"PROCESSED"}
 row={"isSplit":0,"appPackageOperateStatus":"wait_ship","logisticsNo":"TRACK"}
 assert label_allowed(row,sh)
 assert not label_allowed({**row,"logisticsNo":""},sh)
 assert not label_allowed({**row,"appPackageOperateStatus":"wait_audit"},sh)
 assert label_allowed({**row,"appPackageOperateStatus":"wait_audit","platformPackageStatus":"LOGISTICS_REQUEST_CREATED"},sh)
 assert not label_allowed({**row,"appPackageOperateStatus":"wait_audit","platformPackageStatus":"LOGISTICS_REQUEST_CREATED","isOnHoldOrder":True},sh)
 assert not label_allowed({**row,"isSplit":1},sh)
 la={"platform":"lazada","platformOrderStatus":"pending"}
 assert label_allowed({"isSplit":0,"platformPackageStatus":"packed"},la)
 assert not label_allowed({"isSplit":0,"platformPackageStatus":"pending"},la)
 assert not label_allowed({"isSplit":1,"platformPackageStatus":"packed"},la)

def test_order_counts_schema():
    from seller.mcp_read import output
    from seller.mcp_catalog import resolve, payload
    from seller.easyboss import BrokerError
    _,args=resolve("order_counts",{"platform":"shopee","tab":"waitShip"})
    assert payload("order_counts",args)=={"platform":"shopee","appPackageTab":"waitShip","isShopGroup":0}
    good={"shopId":123,"platform":"shopee","orderCount":7}
    assert output("order_counts",{"shopAndCountMap":[good]},args,[])["stores"]==[dict(good,shopId="123")]
    for bad in ({**good,"orderCount":-1},{**good,"orderCount":"7"},{**good,"shopId":None},{**good,"platform":"tiktok"}):
        with pytest.raises(BrokerError):output("order_counts",{"shopAndCountMap":[bad]},args,[])
    with pytest.raises(BrokerError):output("order_counts",{"shopAndCountMap":[good,good]},args,[])

@pytest.mark.parametrize("currency,split,platform,amounts,expected",[
 ("IDR",0,"shopee",("15.00","15","15"),"15.00"),
 ("IDR",0,"shopee",("15","12","15"),None),
 ("IDR",0,"shopee",("NaN","15","15"),None),
 ("IDR",0,"shopee",("bad","15","15"),None),
 ("IDR",0,"tiktok",("15","15","15"),None),
 ("USD",0,"shopee",("15","15","15"),None),
 ("IDR",1,"shopee",("15","15","15"),None),
])
def test_shopee_net_income(currency,split,platform,amounts,expected):
    item={"order_status":"shipping","platform":platform}
    raw={"isSplit":split,"orderInfo":{"platform":platform,"currency":currency,"escrowAmount":amounts[0],"gmtSettlement":"2026-12-19"},
         "orderPackageAmountDetail":{"escrowAmount":amounts[1],"incomeDetail":{"escrowAmount":amounts[2]}}}
    enrich_order(item,raw,[])
    assert item.get("shopeeNetIncome")==expected
    assert ("shopeeIncomeSettled" in item)==(expected is not None)
