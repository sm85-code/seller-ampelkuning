"""Verified contract replay: synthetic data only; never calls live EasyBoss."""
import base64
from types import SimpleNamespace
from urllib.parse import parse_qs
import httpx
import pytest
from seller.crypto import SecretBox
from seller.easyboss import BrokerError
from seller.order_actions import ArrangeOrder, LABEL, label_allowed, pdf_label, xhr, validate_arranged
from seller.shipping_contract import (OPTIONS, SAVE, PROVIDERS, ShippingInputError, form_fields, shopee_options,
    shipping_plan, issue_intent, verify_intent, branch_ids, identifier, mapping, array)
from test_dashboard import dashboard
from test_mcp import mcp_env
from test_foundation import db, cookies

TARGET = {"account_id":"A","store_id":"A","order_id":"ORDER-A"}
SLOT = {"pickupTimeId":"S1","timeText":"09-12","date":"2026-12-12","extra":1}
def response(value):
    return {"result":"success","opOrderPackageIdAndDeliveryOptionInfoMap":{"A":value},"errors":[]}
def choices():
    return response({"pickUp":{"options":{"addressList":[{"addressId":"ADDR","timeSlotList":[SLOT]}]}},
                     "dropOff":{"options":{"slugList":[{"slug":"JNE"}],"branchMd5":"M"}}}) | {
                         "branchMd5AndBranchListMap":{"M":[{"children":[{"branchId":123}]}]}}
def plan(platform, row, **kwargs):
    result = kwargs.pop("response", choices())
    target = ArrangeOrder(**TARGET,**kwargs)
    return shipping_plan(row,{"platform":platform,"opOrderId":"O"},"A",target,lambda *a:result)

def test_form_and_shopee_options():
    assert form_fields({"a":[{"b":True,"c":None,"d":"x"}]}) == {"a[0][b]":"true","a[0][c]":"","a[0][d]":"x"}
    assert shopee_options(response([]),"A").public([])["supported_methods"] == ["platform_default"]
    data=shopee_options(choices(),"A").public([])
    assert data["supported_methods"] == ["platform_default","pickUp","dropOff"]
    assert data["pickup_slots"] == [{"address_id":"ADDR","pickup_time_id":"S1","time_text":"09-12","date":"2026-12-12"}]
    assert data["dropoff_slugs"]==["JNE"] and data["dropoff_branch_ids"]==["123"]
    for bad in ({"errors":[{}]},response({}),response("wrong"),{"opOrderPackageIdAndDeliveryOptionInfoMap":{}},
                response({"dropOff":{"options":{"branchMd5":"missing"}}}) | {"branchMd5AndBranchListMap":{}},
                response({"pickUp":{"options":{"addressList":{}}}})):
        with pytest.raises(ShippingInputError): shopee_options(bad,"A")
    for call in (lambda:branch_ids({"wrong":1}),lambda:identifier(None),lambda:mapping([]),lambda:array({})):
        with pytest.raises(ShippingInputError): call()
    assert branch_ids([])==[]

def test_shopee_plan():
    row={"deliveryOption":"dropOff","logisticsNo":"T"}
    assert plan("shopee",row,response=response([]))==(None,{})
    save,arrange=plan("shopee",row,method="pickUp",pickup_time_id="S1",address_id="ADDR")
    assert arrange=={}
    assert save["isSetDeliverToAllWaitProcess"]==0
    flat=form_fields(save)
    assert flat["opOrderPackageIdAndDeliveryOptionMap[A]"]=="pickUp"
    assert flat["opOrderPackageIdAndDeliveryOptionParamsMap[A][timeSlot][extra]"]=="1"
    save,_=plan("shopee",row,method="dropOff",slug="JNE",branch_id="123",tracking_no="T2")
    assert save["opOrderPackageIdAndDeliveryOptionParamsMap"]["A"]=={"slug":"JNE","branchId":"123","trackingNo":"T2"}
    for kwargs in ({"method":"pickUp"},{"method":"pickUp","slug":"JNE"},{"method":"dropOff"},
                   {"method":"dropOff","pickup_time_id":"S1"},{"method":"dropOff","slug":"JNE","branch_id":"wrong"},
                   {"method":"pickUp","pickup_time_id":"S1","address_id":"wrong"},
                   {"method":"pickUp","response":response({"dropOff":{"options":{}}})}):
        with pytest.raises(ShippingInputError): plan("shopee",row,**kwargs)
    with pytest.raises(ShippingInputError): plan("shopee",{})
    assert plan("shopee",{"deliveryOption":"dropOff"},response=response([]))[0]
    assert plan("tiktok",row)==(None,{})
    assert plan("tiktok",{},method="pickUp")[0]["opOrderPackageIdAndDeliveryOptionMap"]=={"A":"pickUp"}
    with pytest.raises(ShippingInputError): plan("tiktok",row,slug="JNE")

def test_lazada_plan():
    row={"items":{"I1":{},"I2":{}}}
    target=ArrangeOrder(**TARGET)
    def read(key,body):
        assert key=="providers" and form_fields(body)=={"orderList[0][opOrderId]":"O","orderList[0][opOrderItemIds][0]":"I1","orderList[0][opOrderItemIds][1]":"I2"}
        return {"isShippingAllocateTypeTFS":1}
    assert shipping_plan(row,{"platform":"lazada","opOrderId":"O"},"A",target,read)==(None,{"shippingAllocateType":"TFS"})
    assert plan("lazada",row,response={"shippingAllocateTypeAndProviderInfoList":{"NTFS":[{"providerId":5,"name":"JNE","nested":{}}]}})==(None,{"providerId":5,"name":"JNE"})
    for response_data in ({},{"shippingAllocateTypeAndProviderInfoList":{"NTFS":[{},{}]}},{"shippingAllocateTypeAndProviderInfoList":{"NTFS":[{}]}},{"shippingAllocateTypeAndProviderInfoList":{"NTFS":[{"opOrderPackageIds":"bad"}]}}}):
        with pytest.raises(ShippingInputError): plan("lazada",row,response=response_data)
    with pytest.raises(ShippingInputError): plan("lazada",row,method="pickUp")
    with pytest.raises(ShippingInputError): plan("lazada",{"items":{}})

def test_intent_and_arrange(monkeypatch):
    box=SecretBox(b"x"*32)
    t=ArrangeOrder(**TARGET)
    token=issue_intent(box,"user",t,"A",[None,{}])
    t=ArrangeOrder(**TARGET,intent_token=token)
    verify_intent(box,"user",t,"A",[None,{}])
    for actor,plan_data in (("other",[None,{}]),("user",[{},{}])):
        with pytest.raises(ShippingInputError): verify_intent(box,actor,t,"A",plan_data)
    with pytest.raises(ShippingInputError): verify_intent(box,"user",ArrangeOrder(**TARGET),"A",[])
    monkeypatch.setattr("seller.shipping_contract.time.time",lambda:99999999999)
    with pytest.raises(ShippingInputError): verify_intent(box,"user",t,"A",[None,{}])
    good={"successOpOrderPackageIds":["A"],"failedCount":0,"errorMap":{},"skipOpOrderPackageIdIds":[]}
    validate_arranged(good,"A")
    for bad in ({"failedCount":1},{"errorMap":{"A":"bad"}},{"skipOpOrderPackageIdIds":["A"]},{"successOpOrderPackageIds":[]}, {"failedCount":None}):
        with pytest.raises(BrokerError): validate_arranged(good|bad,"A")

def test_shopee_labels():
    for status in ("SHIPPED","TO_CONFIRM_RECEIVE","COMPLETED"):
        assert label_allowed({"isSplit":0},{"platform":"shopee","platformOrderStatus":status})
    assert not label_allowed({"isSplit":0},{"platform":"shopee","platformOrderStatus":"CANCELLED"})
    with pytest.raises(BrokerError): pdf_label({"errors":[{}],"opPackageIdAndWaybillPdfDataBase64Map":[]},"A")
    assert pdf_label({"errors":[],"opPackageIdAndWaybillPdfDataBase64Map":{"A":base64.b64encode(b"%PDF-1.4").decode()}},"A")["available"]

@pytest.mark.parametrize("platform,method,extra", [("shopee","pickUp",{"pickup_time_id":"S1","address_id":"ADDR"}),
    ("shopee","dropOff",{"slug":"JNE","branch_id":"123"}),("tiktok","dropOff",{}),("lazada","platform_default",{})])
def test_rest_sequence(dashboard,platform,method,extra):
    env,session=dashboard
    original=env.broker._transport
    calls=[]
    def handler(req):
        path=req.url.path
        body=parse_qs(req.content.decode(),keep_blank_values=True)
        calls.append((path,body))
        if path.endswith("searchOrderPackageList"):
            return httpx.Response(200,json={"result":"success","total":1,"packageList":[{"opOrderPackageId":"A","shopId":"A","isSplit":0,
                "items":{"I1":{}}, "orderInfo":{"platformOrderSn":"ORDER-A","platform":platform,"opOrderId":"O","platformOrderStatus":"SHIPPED"}}]})
        if path==OPTIONS:
            assert body=={"opOrderPackageIds[0]":["A"]}
            return httpx.Response(200,json=choices())
        if path==SAVE:
            assert body["opOrderPackageIdAndDeliveryOptionMap[A]"]==[method]
            assert body["isSetDeliverToAllWaitProcess"]==["0"]
            assert req.headers["x-requested-with"]=="XMLHttpRequest"
            assert req.headers["content-type"]=="application/x-www-form-urlencoded"
            return httpx.Response(200,json={"errorMap":{}})
        if path==PROVIDERS:
            assert body=={"orderList[0][opOrderId]":["O"],"orderList[0][opOrderItemIds][0]":["I1"]}
            return httpx.Response(200,json={"result":"success","isShippingAllocateTypeTFS":1})
        if path.endswith("arrangeOpOrderPackages"):
            assert body["opOrderPackageIdAndExtInfoMap"]==[""]
            assert body["opOrderPackageIds[0]"]==["A"]
            if platform=="lazada": assert body["shippingAllocateType"]==["TFS"]
            return httpx.Response(200,json={"result":"success","successOpOrderPackageIds":["A"],"failedCount":0,"errorMap":{},"skipOpOrderPackageIdIds":[]})
        return original.handle_request(req)
    env.broker._transport=httpx.MockTransport(handler)
    c=session("admin")
    url="/api/dashboard/order-actions/"
    assert c.post(url+"options",json=TARGET).status_code==200
    if platform=="shopee":
        assert c.post(url+"label",json=TARGET).json()["available"]
    body={**TARGET,"method":method,**extra}
    dry=c.post(url+"arrange",json=body)
    assert dry.status_code==200,dry.text
    assert not any(p==SAVE or p.endswith("arrangeOpOrderPackages") for p,b in calls)
    assert c.post(url+"arrange",json=body|{"dry_run":False,"confirm":True}).status_code==403
    result=c.post(url+"arrange",json=body|{"dry_run":False,"confirm":True,"intent_token":dry.json()["intent_token"]})
    assert result.status_code==200,result.text
    mutations=[p for p,b in calls if p==SAVE or p.endswith("arrangeOpOrderPackages")]
    assert len(mutations)==(1 if platform=="lazada" else 2)
    if platform!="lazada": assert mutations[0]==SAVE

def test_save_error_and_non_object(mcp_env):
    e=mcp_env
    for value in ({"errorMap":{"A":"failure"}},[]):
        e.broker._transport=httpx.MockTransport(lambda r:httpx.Response(200,json=value))
        with pytest.raises(BrokerError): xhr(e.broker,cookies("synthetic-A"),"save","ORDER-A","A",params={"x":1})
