"""Focused wire-contract and file guard regression; no live mutations."""
import base64
from io import BytesIO
import json
from zipfile import ZipFile
import httpx
from seller import price_move_actions as contract
from seller.native_actions import PriceWarningSettings
from test_mcp import mcp_env,login,call
from test_foundation import db

def xlsx(rows=2,extra=None,formula="",pad=0,include_sheet=True):
    out=BytesIO()
    with ZipFile(out,"w") as book:
        book.writestr("[Content_Types].xml","<Types/>")
        book.writestr("xl/workbook.xml","<workbook/>")
        if include_sheet:
            book.writestr("xl/worksheets/sheet1.xml",'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'+("<row>"+formula+"</row>")*rows+"</sheetData>"+" "*pad+"</worksheet>")
        for name,body in (extra or {}).items():book.writestr(name,body)
    return base64.b64encode(out.getvalue()).decode()

def test_price_and_migration_contract(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    settings={"status":"normal","warning_way":"popupWindow","currency":"IDR","default_origin_price":10000,"more_cost":False,
        "platform_charge_percent":1,"wastage_charge_percent":0,"withdraw_charge_percent":0,"other_charge_amount":0,"logistics_fixed_charge":0,"profit_percent":10}
    config=contract.settings_fields(PriceWarningSettings(**settings))
    state={"config":config,"calc":{"isWarning":0},"result":"success","message":{"reasonList":[]}}
    writes=[]
    def handler(req):
        path=req.url.path
        if path==contract.PRICE_ROOT+"calculateProfit":
            return httpx.Response(200,json={"result":state["result"],"calculateResult":state["calc"]})
        if path==contract.PRICE_ROOT+"getAndInitPriceWarningConfig":
            writes.append(path)
            return httpx.Response(200,json={"result":state["result"],"priceWarningConfig":state["config"]})
        if path==contract.PRICE_ROOT+"savePriceWarningConfig" or path.startswith(contract.MOVE_ROOT):
            writes.append(path)
            if path.startswith(contract.MOVE_ROOT):
                assert b'import.xlsx' in req.content
            return httpx.Response(200,json={"result":state["result"],"message":state["message"]})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(name,params):
        return call(env.client,access,"easyboss_native_"+name,{"account_id":"A",**params})
    def preview(name,params):
        r=run(name,params)["structuredContent"]
        assert r["dry_run"] and not r["upstream_dispatched"]
        return {**params,"dry_run":False,"confirm":True,"intent_token":r["intent_token"]}
    def confirmed(name,params):
        return run(name,preview(name,params))
    calc={"settings":settings,"sale_price":20000,"source_origin_price":10000}
    estimated=run("price_warning_calculate",calc)["structuredContent"]
    assert len(estimated["missing_fields"])==3
    assert estimated["local_estimate"]["profit"]=="10000.00"
    assert run("price_warning_calculate",{**calc,"settings":{**settings,"more_cost":True,"platform_charge_percent":100}})["structuredContent"]["local_estimate"]["suggestedMinPrice"] is None
    assert run("price_warning_calculate",{**calc,"settings":{**settings,"profit_percent":0}})["isError"]
    state["calc"]={}
    assert run("price_warning_calculate",calc)["isError"]
    state["calc"]={"isWarning":1,"profit":100,"profitPercent":10,"suggestedMinPrice":50}
    assert not run("price_warning_calculate",calc)["structuredContent"]["missing_fields"]
    state["result"]="fail"
    assert run("price_warning_calculate",calc)["isError"]
    state["result"]="success"
    assert run("price_warning_initialize",{})["isError"]
    init={"acknowledge_initialization":True}
    pending=preview("price_warning_initialize",init)
    assert not writes
    assert run("price_warning_initialize",pending)["structuredContent"]["config_sha256"]==contract.digest(config)
    assert run("price_warning_initialize",pending)["isError"]
    for bad in ([],{"status":"normal"}):
        state["config"]=bad
        assert confirmed("price_warning_initialize",init)["isError"]
    state["config"]=config
    update={"settings":settings,"expected_config_sha256":contract.digest(config)}
    assert confirmed("price_warning_update",update)["structuredContent"]["completion_verified"]
    assert confirmed("price_warning_update",{**update,"settings":{**settings,"profit_percent":20}})["isError"]
    assert not contract.equivalent_config({**config,"defaultOriginPrice":"bad"},config)
    assert confirmed("price_warning_update",{**update,"expected_config_sha256":"0"*64})["isError"]
    for bad in ({**config,"unexpected":1},{**config,"priceWarningConfigId":{"bad":1}}):
        state["config"]=bad
        assert confirmed("price_warning_update",{**update,"expected_config_sha256":contract.digest(bad)})["isError"]
    assert "bs" in run("move_goods_options",{})["structuredContent"]["sources"]
    move={"source":"bs","operation":"goods","goods_mode":"single","file_base64":xlsx(pad=14000,extra={"xl/":""})}
    before=len(writes)
    for bad in ("bad",base64.b64encode(b"x"*(contract.MAX_FILE_BYTES+1)).decode(),xlsx(include_sheet=False),xlsx(rows=1),xlsx(extra={"../x.xml":"<x/>"}),xlsx(formula="<f>1+1</f>"),xlsx(extra={"a.rels":'<Relationship TargetMode="External"/>'}),xlsx(extra={"a.xml":"<!DOCTYPE x><x/>"}),xlsx(extra={"a.xml":""})):
        assert run("move_goods_import",{**move,"file_base64":bad})["isError"]
    assert run("move_goods_import",{**move,"source":"qy","file_base64":xlsx(rows=1002)})["isError"]
    assert run("move_goods_import",{**move,"goods_mode":"bundle"})["isError"]
    assert run("move_goods_import",{**move,"source":"mbhw"})["isError"]
    assert run("move_goods_import",{**move,"operation":"match"})["isError"]
    assert run("move_goods_import",{**move,"source":"mbhw","currency":"IDR"})["structuredContent"]["dry_run"]
    pending=preview("move_goods_import",move)
    assert len(writes)==before
    assert run("move_goods_import",{**pending,"file_base64":xlsx(rows=3)})["isError"]
    result=run("move_goods_import",pending)["structuredContent"]
    assert result["dispatch_status"]=="accepted" and result["data_rows"]==1 and "file_base64" not in result["parameters"]
    assert run("move_goods_import",pending)["isError"]
    state["message"]={"reasonList":["failed"]}
    assert confirmed("move_goods_import",{**move,"operation":"storage","goods_mode":None})["isError"]
    # Other tools must retain the original request-size limit.
    res=env.client.post("/mcp",headers={"Authorization":"Bearer "+access},json={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"easyboss_native_move_goods_options","arguments":{"padding":"x"*17000}}})
    assert res.status_code==413

def test_purchase_import_contract(mcp_env,monkeypatch):
    from seller import mcp_read
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    writes=[]
    state={"message":{"reasonList":[],"successCnt":1,"failCnt":0}}
    monkeypatch.setattr(mcp_read,"xhr",lambda b,c,k,a:{"warehouses":[{"warehouseId":"W","warehouseName":"Internal"}]})
    def handler(req):
        if req.url.path=="/api/warehouse/goods_purchase/importGoodsPurchaseOrder":
            writes.append(req.content)
            return httpx.Response(200,json={"result":"success","message":state["message"]})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(args):return call(env.client,access,contract.PO_IMPORT_TOOL,{"account_id":"A",**args})
    args={"warehouse_id":"W","file_base64":xlsx(pad=14000),"acknowledge_purchase_import":True}
    for bad in ({"acknowledge_purchase_import":False},{"warehouse_id":"X"},{"file_base64":xlsx(rows=1002)}):
        assert run({**args,**bad})["isError"]
    r=run(args)["structuredContent"]
    assert r["target"]["data_rows"]==1 and not writes
    confirmation={**args,"dry_run":False,"confirm":True,"intent_token":r["intent_token"]}
    assert run({**confirmation,"file_base64":xlsx(rows=3)})["isError"]
    result=run(confirmation)["structuredContent"]
    assert result["reported_success_count"]==1 and "file_base64" not in result["parameters"]
    assert b'name="importFile"' in writes[0] and b'name="warehouseId"' in writes[0]
    assert run(confirmation)["isError"]
    state["message"]={"reasonList":[{"reason":"bad"}],"successCnt":0,"failCnt":1}
    r=run(args)["structuredContent"]
    assert run({**confirmation,"intent_token":r["intent_token"]})["isError"]
