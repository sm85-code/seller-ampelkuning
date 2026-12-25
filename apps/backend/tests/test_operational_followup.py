"""Verify only the newly reviewed UI forms; never dispatch to a live account."""
from types import SimpleNamespace
import pytest
from seller import operational_followup as op
from seller.easyboss import BrokerError,Denied

def test_operational_contract(monkeypatch):
    sku={"goodsSkuId":"I","goodsMode":"single","goodsStatus":"normal"}
    order={"goodsPurchaseOrderId":"P","goodsPurchaseOrderInternalSn":"SN","status":"inDraft","createType":"sku","warehouse":{"warehouseId":"W"},
           "goodsPurchaseOrderSkuList":[{"goodsSkuId":"I","purchaseNum":"5","receiveNum":"1","returnNum":"1","boxSn":""}]}
    rule={"opOrderPackageAutoArrangeRuleId":"R","isEnabled":"1","ruleName":"Synthetic"}
    slot={"warehouseShelfCellId":"C","cellType":"1","useStatus":"normal"}
    cfg={"toggle":"0","itemRangeType":"onSale","createDaysValue":"3","sellCntOp":"gt","sellCntValue":"100"}
    account={"result":"success","extConfig":{"currency":"IDR"}}
    reads={"purchase_suppliers":{"rows":[{"goodsSupplierId":"S"}]},"warehouse_list":{"warehouses":[{"warehouseId":"W"}]},
           "warehouse_goods_single":{"goods":[sku]},"price_templates_shopee":{"rows":[{"priceTemplateId":"T"}]},"boost_config_shopee":{"values":cfg}}
    req={"result":"success","list":[order],"total":1}
    pack={"result":"success","opOrderPackageAutoArrangeRuleList":[rule],"total":1}
    def request(b,c,m,p,d):
        if p.endswith("getAccountInfo"):return account
        if p.startswith(op.PACK):return pack
        return req
    monkeypatch.setattr(op,"request_json",request)
    monkeypatch.setattr(op,"xhr",lambda b,c,k,a:reads[k])
    monkeypatch.setattr(op,"no_active_stocktake",lambda *a:None)
    monkeypatch.setattr(op,"all_slots",lambda *a:[slot])
    def plan(action,**args):return op.plan(None,[],action,SimpleNamespace(**args))
    create=dict(acknowledge_draft=True,supplier_id="S",supplier_page=1,warehouse_id="W",goods_sku_id="I",sku_page=1,currency="IDR",
                created_at="2026-12-25 08:00:00",arrival_at="2026-12-26 08:00:00",quantity=2,unit_price=10,shipping_fee=5,other_fee=1,note="")
    path,fields,target=plan("po_create_draft",**create)
    assert path.endswith("addGoodsPurchaseOrder") and fields["saveOption"]=="save" and fields["customCurrencyPrice"]==26 and target["draft_only"]
    for bad in ({"acknowledge_draft":False},{"arrival_at":"2026-12-24 08:00:00"},{"created_at":"2026-02-30 08:00:00"},{"created_at":"2026-2-03 08:00:00"},{"supplier_id":"BAD"}):
        with pytest.raises(Denied):plan("po_create_draft",**{**create,**bad})
    sku["goodsStatus"]="disabled"
    with pytest.raises(Denied):plan("po_create_draft",**create)
    sku["goodsStatus"]="normal";account["extConfig"]["currency"]="USD"
    with pytest.raises(Denied):plan("po_create_draft",**create)
    account["extConfig"]["currency"]="IDR"
    sku2={**sku,"goodsSkuId":"J"}
    reads["warehouse_goods_single"]["goods"].append(sku2)
    line1=SimpleNamespace(goods_sku_id="I",sku_page=1,quantity=2,unit_price=10)
    line2=SimpleNamespace(goods_sku_id="J",sku_page=1,quantity=3,unit_price=20)
    _,multi_fields,multi_target=plan("po_create_draft",**{**create,"lines":[line1,line2]})
    assert multi_fields["customCurrencyPrice"]==86 and multi_fields["saveOption"]=="save"
    assert [item["goodsSkuId"] for item in multi_fields["goodsSkuList"]]==["I","J"]
    assert multi_target["skus"]==[sku,sku2]
    with pytest.raises(Denied):plan("po_create_draft",**{**create,"lines":[line1,line1]})
    line2.sku_page=2
    assert plan("po_create_draft",**{**create,"lines":[line1,line2]})[1]["customCurrencyPrice"]==86
    # Required coverage of the bounded draft editor; no upstream writes.
    from copy import deepcopy
    draft=deepcopy(order)
    draft.update(customCurrency="IDR",customShippingFeeCurrency="IDR",customOtherFeeCurrency="IDR",goodsShareFeeType="1",
                 shippingList=[],confirmPaymentAmount=0,goodsPurchaseOrderSupplier={"goodsSupplierId":"S","shopName":"Supplier"},shippingFee=5,otherFee=1,
                 accountNote="Original",gmtCustomCreate="2026-12-25 08:00:00",gmtPredictArrival="2026-12-26 08:00:00")
    draft["goodsPurchaseOrderSkuList"]=[{"goodsSkuId":"I","goodsPurchaseOrderSkuId":"L1","purchaseNum":2,"customPurchasePrice":10,"receiveNum":0,"returnNum":0,"boxSn":""},
                                       {"goodsSkuId":"J","goodsPurchaseOrderSkuId":"L2","purchaseNum":3,"customPurchasePrice":20,"receiveNum":0,"returnNum":0,"boxSn":""}]
    req["list"]=[draft]
    edit=dict(record_id="P",page=1,supplier_page=1,lines=[line1],note=None,acknowledge_draft=True)
    path,fields,target=plan("po_edit_draft",**edit)
    assert path.endswith("updateGoodsPurchaseOrder") and fields["saveOption"]=="save" and fields["customCurrencyPrice"]==86
    assert fields["goodsSkuList"][1]["goodsPurchaseOrderSkuId"]=="L2" and fields["accountNote"]=="Original" and target["draft_only"]
    assert op.verify_draft_edit(None,[],SimpleNamespace(**edit),fields)
    changed=plan("po_edit_draft",**{**edit,"note":"New"})[1]
    with pytest.raises(BrokerError):op.verify_draft_edit(None,[],SimpleNamespace(**edit),changed)
    detail=op.purchase_detail(None,[],SimpleNamespace(record_id="P",page=1,tab="inDraft"))
    assert detail["line_count"]==2 and detail["detail"]["warehouse"]["warehouseId"]=="W"
    for k,v in (("status","hasSend"),("shippingList",[{}]),("confirmPaymentAmount",1),("goodsPurchaseOrderSupplier",None),("accountNote",None)):
        old=draft[k];draft[k]=v
        with pytest.raises(Denied):plan("po_edit_draft",**edit)
        draft[k]=old
    account["extConfig"]["currency"]="USD"
    with pytest.raises(Denied):plan("po_edit_draft",**edit)
    account["extConfig"]["currency"]="IDR"
    for bad in ({"record_id":"bad"},{"lines":[line1,line1]},{"acknowledge_draft":False}):
        with pytest.raises(Denied):plan("po_edit_draft",**{**edit,**bad})
    entry=draft["goodsPurchaseOrderSkuList"][0]
    for k,v in (("receiveNum",1),("purchaseNum",0),("goodsPurchaseOrderSkuId","")):
        old=entry[k];entry[k]=v
        # Zero original quantity may be replaced by the explicit new quantity.
        if k!="purchaseNum":
            with pytest.raises(Denied):plan("po_edit_draft",**edit)
        entry[k]=old
    draft["goodsPurchaseOrderSkuList"][1]["purchaseNum"]=0
    with pytest.raises(Denied):plan("po_edit_draft",**edit)
    draft["goodsPurchaseOrderSkuList"][1]["purchaseNum"]=3
    sku["goodsStatus"]="disabled"
    with pytest.raises(Denied):plan("po_edit_draft",**edit)
    sku["goodsStatus"]="normal"
    req["total"]=2
    with pytest.raises(BrokerError):op.purchase_detail(None,[],SimpleNamespace(record_id="P",page=1,tab="all"))
    req["total"]=1;req["list"]=[order]
    review=dict(operation="submit",page=1,record_id="P",acknowledge_purchase=True)
    assert plan("po_submit",**review)[0].endswith("batchSubmitAuditGoodsPurchaseOrder")
    for bad in ({"acknowledge_purchase":False},{"operation":"approve"}):
        with pytest.raises(Denied):plan("po_submit",**{**review,**bad})
    req["total"]=2
    with pytest.raises(BrokerError):plan("po_submit",**review)
    req["total"]=1;order["goodsPurchaseOrderSkuList"][0]["purchaseNum"]=0
    with pytest.raises(Denied):plan("po_submit",**review)
    order["goodsPurchaseOrderSkuList"][0]["purchaseNum"]="5";order["status"]="waitAudit"
    assert plan("po_approve",**{**review,"operation":"approve"})[1]["pass"]==1
    rejected=plan("po_reject",**{**review,"operation":"reject","reason":"Supplier quote changed"})
    assert rejected[1]=={"goodsPurchaseOrderIds":["P"],"pass":0,"reason":"Supplier quote changed"}
    with pytest.raises(Denied):plan("po_reject",**{**review,"operation":"reject","reason":" "})
    order["status"]="auditFail"
    assert plan("po_submit",**review)[2]["status"]=="auditFail"
    req["list"]=[draft];draft["status"]="inDraft"
    deletion=plan("po_delete",**{**review,"operation":"delete"})
    assert deletion[0].endswith("batchDeleteGoodsPurchaseOrder")
    note=dict(record_id="P",page=1,tab="inDraft",note="New note",acknowledge_purchase=True)
    update=plan("po_note",**note)
    assert update[1]["accountNote"]=="New note"
    with pytest.raises(Denied):plan("po_note",**{**note,"note":"Original"})
    with pytest.raises(Denied):plan("po_note",**{**note,"acknowledge_purchase":False})
    draft["goodsPurchaseOrderInternalSn"]=""
    with pytest.raises(Denied):plan("po_delete",**{**review,"operation":"delete"})
    with pytest.raises(Denied):plan("po_note",**note)
    draft["goodsPurchaseOrderInternalSn"]="SN"
    draft["confirmPaymentAmount"]=1
    with pytest.raises(Denied):plan("po_delete",**{**review,"operation":"delete"})
    draft["confirmPaymentAmount"]=0
    draft["status"]="hasSend"
    reason_map={"result":"success","cancelReasonMap":{x:x for x in ("outOfStock","exchangeGoods","dontWant","other")}}
    def cancel_request(b,c,m,p,d):
        return reason_map if p.endswith("getGoodsPurchaseOrderCancelReasonMap") else request(b,c,m,p,d)
    monkeypatch.setattr(op,"request_json",cancel_request)
    cancel=dict(record_id="P",page=1,tab="hasSend",reason="other",note="No shipment",acknowledge_purchase=True)
    cancelled=plan("po_cancel",**cancel)
    assert cancelled[1]=={"goodsPurchaseOrderId":"P","cancelReason":"other","cancelNote":"No shipment"}
    for changes in ({"reason":"unknown"},{"acknowledge_purchase":False}):
        with pytest.raises(Denied):plan("po_cancel",**{**cancel,**changes})
    draft["status"]="waitAudit"
    with pytest.raises(Denied):plan("po_cancel",**cancel)
    reason_map["cancelReasonMap"]["other"]=""
    with pytest.raises(BrokerError):op.cancellation_reasons(None,[])
    reason_map["cancelReasonMap"]["other"]="Other"
    req["total"]=2
    with pytest.raises(BrokerError):op.verify_purchase_change(None,[],"po_note",SimpleNamespace(**note),update[1],update[2])
    req["total"]=1
    draft["accountNote"]="New note"
    assert op.verify_purchase_change(None,[],"po_note",SimpleNamespace(**note),update[1],update[2])
    draft["status"]="auditFail"
    assert op.verify_purchase_change(None,[],"po_reject",SimpleNamespace(**review),rejected[1],rejected[2])
    draft["status"]="cancel"
    assert op.verify_purchase_change(None,[],"po_cancel",SimpleNamespace(**cancel),cancelled[1],cancelled[2])
    with pytest.raises(BrokerError):op.verify_purchase_change(None,[],"po_reject",SimpleNamespace(**review),rejected[1],rejected[2])
    with pytest.raises(BrokerError):op.verify_purchase_change(None,[],"po_delete",SimpleNamespace(**review),deletion[1],deletion[2])
    req["list"]=[];req["total"]=0
    assert op.verify_purchase_change(None,[],"po_delete",SimpleNamespace(**review),deletion[1],deletion[2])
    req["list"]=[order];req["total"]=1
    order["status"]="hasSend"
    receive=dict(record_id="P",order_number="SN",warehouse_id="W",goods_sku_id="I",slot_id="C",quantity=3,acknowledge_stock_receipt=True)
    assert plan("po_receive",**receive)[1]["receiveGoodsPurchaseOrderList"][0]["receiveSkuList"][0]["storageList"][0]["receiveNum"]==3
    for bad in ({"quantity":4},{"warehouse_id":"BAD"},{"acknowledge_stock_receipt":False}):
        with pytest.raises(Denied):plan("po_receive",**{**receive,**bad})
    slot["cellType"]="2"
    with pytest.raises(Denied):plan("po_receive",**receive)
    slot["cellType"]="1"
    order["goodsPurchaseOrderSkuList"].append({"goodsSkuId":"J","purchaseNum":"8","receiveNum":"2","returnNum":"1","boxSn":""})
    receive1=SimpleNamespace(goods_sku_id="I",slot_id="C",quantity=3)
    receive2=SimpleNamespace(goods_sku_id="J",slot_id="C",quantity=5)
    _,multi_fields,multi_target=plan("po_receive",**{**receive,"lines":[receive1,receive2]})
    assert [row["goodsSkuId"] for row in multi_fields["receiveGoodsPurchaseOrderList"][0]["receiveSkuList"]]==["I","J"]
    assert [row["remaining"] for row in multi_target["lines"]]==[3,5]
    with pytest.raises(Denied):plan("po_receive",**{**receive,"lines":[receive1,receive1]})
    receive2.quantity=6
    with pytest.raises(Denied):plan("po_receive",**{**receive,"lines":[receive1,receive2]})
    packargs=dict(record_id="R",acknowledge_rule_change=True)
    assert plan("pack_disable",**packargs)[1]["isEnabled"]=="0"
    with pytest.raises(Denied):plan("pack_delete",**packargs)
    pack["total"]=2
    with pytest.raises(BrokerError):plan("pack_disable",**packargs)
    pack["total"]=1;rule["isEnabled"]="0"
    assert plan("pack_delete",**packargs)[0].endswith("deleteRule")
    assert plan("price_template_delete",record_id="T",page=1,acknowledge_template_delete=True)[1]=={"priceTemplateIds":["T"]}
    with pytest.raises(Denied):plan("price_template_delete",record_id="T",page=1,acknowledge_template_delete=False)
    path,fields,target=plan("boost_toggle",enabled=True,acknowledge_account_scope=True)
    assert fields["shopIdAndFixedPlatformItemIdsMapJson"]=="{}" and fields["toggle"]=="1"
    with pytest.raises(Denied):plan("boost_toggle",enabled=True,acknowledge_account_scope=False)
    cfg["sellCntValue"]="bad"
    with pytest.raises(Denied):plan("boost_toggle",enabled=True,acknowledge_account_scope=True)
    pack["result"]="fail"
    with pytest.raises(BrokerError):plan("pack_disable",**packargs)
    for action,response in (("po_create_draft",{}),("po_receive",{"successCount":0})):
        with pytest.raises(BrokerError):op.check_response(action,response)
    op.check_response("po_create_draft",{"goodsPurchaseOrderInternalSn":"NEW"})
    op.check_response("po_receive",{"successCount":1,"failCount":0})

from urllib.parse import parse_qs
import httpx
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_operational_confirmation(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    writes=[]
    def handler(req):
        if req.url.path in (op.PO+"updateGoodsPurchaseOrder",op.PO+"updateGoodsPurchaseOrderAccountNote",op.PO+"batchSubmitAuditGoodsPurchaseOrder",op.PACK+"setRuleIsEnabled","/api/platform/shopee/move/collect_box/copyCollectBoxDetail"):
            writes.append((req.url.path,parse_qs(req.content.decode())))
            return httpx.Response(200,json={"result":"success","collectBoxCopyTaskId":"C","failCount":0,"totalCount":1})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def plan(b,c,action,args):
        if action=="po_edit_draft":
            return op.PO+"updateGoodsPurchaseOrder",{"goodsPurchaseOrderId":"P"},{"id":"P"}
        if action=="po_note":
            return op.PO+"updateGoodsPurchaseOrderAccountNote",{"goodsPurchaseOrderId":"P","accountNote":args.note},{"id":"P","number":"SN"}
        if action=="po_submit":
            return op.PO+"batchSubmitAuditGoodsPurchaseOrder",{"goodsPurchaseOrderIds":["P"]},{"id":"P"}
        if action=="draft_copy":
            return "/api/platform/shopee/move/collect_box/copyCollectBoxDetail",{"targetShopIds":["T"],"collectBoxDetailIds":["D"]},{"id":"D"}
        assert action=="pack_disable"
        return op.PACK+"setRuleIsEnabled",{"opOrderPackageAutoArrangeRuleId":"R","isEnabled":"0"},{"id":"R"}
    monkeypatch.setattr(op,"plan",plan)
    monkeypatch.setattr(op,"verify_draft_edit",lambda *args: True)
    monkeypatch.setattr(op,"verify_purchase_change",lambda *args:True)
    monkeypatch.setattr(op,"cancellation_reasons",lambda *args:{"reasons":[{"value":"other","label":"Other"}]})
    assert call(env.client,access,"easyboss_native_purchase_cancel_reasons",{"account_id":"A"})["structuredContent"]["reasons"][0]["value"]=="other"
    monkeypatch.setattr(op,"purchase_detail",lambda b,c,a:{"record_id":a.record_id})
    assert call(env.client,access,"easyboss_native_purchase_order_detail",{"account_id":"A","record_id":"P"})["structuredContent"]["record_id"]=="P"
    for name,params in (("review_purchase_order",{"record_id":"P","operation":"submit","acknowledge_purchase":True}),
                        ("change_auto_pack_rule",{"record_id":"R","operation":"disable","acknowledge_rule_change":True}),
                        ("copy_shopee_draft",{"record_id":"D","source_store_id":"S","target_store_id":"T","acknowledge_draft_copy":True}),
                        ("edit_purchase_draft",{"record_id":"P","lines":[{"goods_sku_id":"I","quantity":2,"unit_price":10}],"acknowledge_draft":True}),
                        ("update_purchase_note",{"record_id":"P","note":"New note","acknowledge_purchase":True})):
        tool="easyboss_native_"+name
        args={"account_id":"A",**params}
        preview=call(env.client,access,tool,args)["structuredContent"]
        assert preview["dry_run"] and not preview["upstream_dispatched"]
        before=len(writes)
        confirmed={**args,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
        assert call(env.client,access,tool,confirmed)["structuredContent"]["dispatch_status"]=="accepted"
        assert len(writes)==before+1 and call(env.client,access,tool,confirmed)["isError"]
    assert writes[0][1]=={"goodsPurchaseOrderIds[0]":["P"]}
    assert writes[1][1]["isEnabled"]==["0"]
    assert writes[2][1]=={"targetShopIds[0]":["T"],"collectBoxDetailIds[0]":["D"]}


def test_shopee_draft_copy_contract(monkeypatch):
    calls=[]
    monkeypatch.setattr(op.product_lifecycle,"shop",lambda b,c,a:calls.append((a.platform,a.store_id)))
    rows=[{"collectBoxDetailId":"D","shopId":"S","title":"Synthetic"}]
    def read(b,c,k,a,ids):
        assert k=="drafts_shopee" and a["status"]=="unpublished" and ids==["S"]
        return {"drafts":rows}
    monkeypatch.setattr(op,"xhr",read)
    args=dict(source_store_id="S",target_store_id="T",record_id="D",page=1,acknowledge_draft_copy=True)
    def plan(**overrides):return op.plan(None,[],"draft_copy",SimpleNamespace(**{**args,**overrides}))
    path,fields,target=plan()
    assert calls==[("shopee","S"),("shopee","T")]
    assert path=="/api/platform/shopee/move/collect_box/copyCollectBoxDetail"
    assert fields=={"targetShopIds":["T"],"collectBoxDetailIds":["D"]} and target["draft_only"]
    for override in ({"target_store_id":"S"},{"acknowledge_draft_copy":False},{"record_id":"X"}):
        with pytest.raises(Denied):plan(**override)
    rows[0]["shopId"]="foreign"
    with pytest.raises(Denied):plan()
    op.check_response("draft_copy",{"collectBoxCopyTaskId":"C","failCount":0,"totalCount":1})
    for bad in ({},{"collectBoxCopyTaskId":"C","failCount":1,"totalCount":1},{"collectBoxCopyTaskId":"C","failCount":0,"totalCount":2}):
        with pytest.raises(BrokerError):op.check_response("draft_copy",bad)
