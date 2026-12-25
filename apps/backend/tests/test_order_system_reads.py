"""Native configuration read contracts; all fixtures synthetic."""
from urllib.parse import parse_qs
import httpx
import pytest
from seller.easyboss import BrokerError
from seller.mcp_catalog import CATALOG,Empty,WarehouseGoods,CommissionSettings
from seller.mcp_read import output
from seller.order_system_reads import CONFIG_READS,config_payload
from test_mcp import mcp_env,login,call
from test_foundation import db

def fixture(key,account="A",platform="tiktok"):
    _,group,mode,fields,identity,_=CONFIG_READS[key]
    if mode=="tax":
        return {group:[{"key":"other","name":"Other VAT","shopSettingMap":[]}],
                "countryOptions":[{"value":"ID","label":"Indonesia"}],
                "taxTypeOptions":[{"value":"VAT","label":"VAT"}]}
    if mode in ("settings","counts"):
        return {group:{f:0 if mode=="counts" else "0" for f in fields}}
    if mode=="codes":
        return {group:["IDR","USD"]}
    row={identity:"ID-"+account,"clientSecret":"hidden","lastLoginIp":"hidden","accessToken":"hidden"}
    if mode=="commission":
        row.update(platform=platform,commissionSetting=None)
    elif key=="order_auto_pack_rules":
        row.update(ruleContent={"autoType":"safe","private":"hidden"},shopIds=[9007199254740993,"shop"])
    data={group:[row]}
    if mode in ("rules","page"):
        data["total"]=1
    return data

def args_for(key):
    mode=CONFIG_READS[key][2]
    return WarehouseGoods() if mode=="page" else CommissionSettings(platform="tiktok") if mode=="commission" else Empty()

def test_native_configuration_reads(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    paths={spec[0]:key for key,spec in CONFIG_READS.items()}
    seen=[]
    def handler(req):
        key=paths.get(req.url.path)
        if not key:
            return original.handle_request(req)
        assert req.method=="GET" and req.url.host=="www.easyboss.com"
        account=req.headers["cookie"][-1]
        seen.append((account,key))
        args=args_for(key)
        expected=config_payload(key,args) or {}
        params=parse_qs(req.url.query.decode(),keep_blank_values=True)
        if key=="order_commission_settings":
            assert set(params)=={"platform"} and params["platform"][0] in ("lazada","tiktok","tokopediaTk")
            args=CommissionSettings(platform=params["platform"][0])
            expected=config_payload(key,args)
        if CONFIG_READS[key][2]=="page" and params.get("page")==["2"]:
            args=WarehouseGoods(page=2)
            expected=config_payload(key,args)
            data={CONFIG_READS[key][1]:[],"total":1}
        else:
            data=fixture(key,account,getattr(args,"platform","tiktok"))
        assert params=={k:[str(v)] for k,v in expected.items()}
        return httpx.Response(200,json={"result":"success",**data})
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    for account in ("A","B"):
        for key,spec in CONFIG_READS.items():
            params={"account_id":account}
            if spec[2]=="commission":
                params["platform"]="tiktok"
            result=call(env.client,access,"easyboss_native_"+key,params)["structuredContent"]
            assert result["operation"]==key and "hidden" not in str(result)
            if spec[4]:
                assert result["rows"][0][spec[4]]=="ID-"+account
            if key=="order_auto_pack_rules":
                assert result["rows"][0]["ruleContent"]=={"autoType":"safe"}
                assert result["rows"][0]["shopIds"]==["9007199254740993","shop"]
    assert len(seen)==28
    for platform in ("lazada","tokopediaTk"):
        assert call(env.client,access,"easyboss_native_order_commission_settings",{"account_id":"A","platform":platform})["structuredContent"]["rows"][0]["platform"]==platform
    for key in ("system_roles","system_members"):
        result=call(env.client,access,"easyboss_native_"+key,{"account_id":"A","page":2})["structuredContent"]
        assert result["page"]==2 and result["rows"]==[] and result["complete"]
    before=len(seen)
    assert call(env.client,access,"easyboss_native_order_commission_settings",{"account_id":"A","platform":"shopee"})["isError"]
    assert call(env.client,access,"easyboss_native_system_roles",{"account_id":"A","page_size":50})["isError"]
    assert len(seen)==before

@pytest.mark.parametrize("key",list(CONFIG_READS))
def test_configuration_shapes(key):
    _,group,mode,fields,identity,_=CONFIG_READS[key]
    args=args_for(key)
    assert output(key,fixture(key),args,[])["operation"]==key
    if mode=="tax":
        sample=fixture(key)
        assert output(key,sample,args,[])["groups"]==[{"key":"other","name":"Other VAT","setting_entry_count":0}]
        sample[group][0]["shopSettingMap"]={"private-shop":{"taxNumber":"hidden"}}
        result=output(key,sample,args,[])
        assert result["groups"][0]["setting_entry_count"]==1 and "hidden" not in str(result) and "private-shop" not in str(result)
        for row in ({"key":"other","name":"","shopSettingMap":[]},{"key":"other","name":"Other","shopSettingMap":None}):
            with pytest.raises(BrokerError):output(key,{**sample,group:[row]},args,[])
        for options in ([{"value":"ID"}],[{"value":"ID","label":""}]):
            with pytest.raises(BrokerError):output(key,{**sample,"countryOptions":options},args,[])
    elif mode=="settings":
        for data in ({group:{}},{group:{**fixture(key)[group],fields[0]:None}}):
            with pytest.raises(BrokerError):output(key,data,args,[])
    elif mode=="counts":
        for data in ({group:{}},{group:{**fixture(key)[group],fields[0]:-1}},{group:{**fixture(key)[group],fields[0]:True}}):
            with pytest.raises(BrokerError):output(key,data,args,[])
    elif mode=="codes":
        for codes in ([""],[1],["secret: bad"],["X"*17]):
            with pytest.raises(BrokerError):output(key,{group:codes},args,[])
    else:
        with pytest.raises(BrokerError):output(key,{group:[{}],"total":1},args,[])
        data={group:[],"total":0}
        assert output(key,data,args,[])["rows"]==[]
        if mode in ("page","rules"):
            for total in (False,-1):
                with pytest.raises(BrokerError):output(key,{group:[], "total":total},args,[])
            with pytest.raises(BrokerError):output(key,{group:[{identity:"X"}],"total":0},args,[])
        if mode=="page":
            with pytest.raises(BrokerError):output(key,{group:[], "total":1},args,[])
        if mode=="rules":
            assert not output(key,{group:[], "total":1},args,[])["complete"]
        if mode=="commission":
            for row in ({identity:"X","platform":"shopee","commissionSetting":None},{identity:"X","platform":"tiktok"}):
                with pytest.raises(BrokerError):output(key,{group:[row]},args,[])
            row={identity:"X","platform":"tiktok","commissionSetting":{"type":"shop","commissionRate":3.5,"private":"hidden"}}
            assert output(key,{group:[row]},args,[])["rows"][0]["commissionSetting"]=={"type":"shop","commissionRate":3.5}
        if key=="order_auto_pack_rules":
            with pytest.raises(BrokerError):output(key,{group:[{identity:"X","shopIds":[{}]}],"total":1},args,[])
            assert output(key,{group:[{identity:"X"}],"total":1},args,[])["rows"]==[{identity:"X"}]

def test_guarded_tax_setting(mcp_env, monkeypatch):
    import json
    from sqlalchemy import select
    from sqlalchemy.orm import Session as DB
    from seller.models import AuditLog
    from seller import tax_settings as tax
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    private="SYNTHETIC-TAX-VALUE"
    old={"shopId":"OTHER-SHOP","country":"ID","taxType":"OTHER","taxNumber":"SYNTHETIC-PRESERVE"}
    state={"result":"success","groups":[{"key":"OTHER","name":"Other","shopSettingMap":[]}],
           "choices":[{"value":"ID","label":"Indonesia"},{"value":"SG","label":"Singapore"}],"save":True}
    sent=[]
    def handler(req):
        path=req.url.path
        if path=="/api/auth/shop/getShopList":
            return httpx.Response(200,json={"result":"success","total":1,"shopList":[{"shopId":"S","platform":"shopee","status":"normal","authStatus":"valid","platformStatus":"normal","isCb":"0","isCnsc":"0","site":"ID"}]})
        if path==tax.ROOT+"getShopTaxSetting":
            assert req.method=="GET"
            return httpx.Response(200,json={"result":state["result"],"settingGroupList":state["groups"],"countryOptions":state["choices"]})
        if path==tax.ROOT+"saveShopTaxSetting":
            assert req.method=="POST"
            fields=parse_qs(req.content.decode())
            sent.append(fields)
            mapped={}
            for i in range(len(fields)//4):
                row={k:fields[f"shopTaxSettingList[{i}][{k}]"][0] for k in tax.KEYS}
                mapped[row["shopId"]]=row
            if state["save"]:
                state["groups"][0]["shopSettingMap"]=mapped
            return httpx.Response(200,json={"result":"success"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    base={"account_id":"A","platform":"shopee","store_id":"S"}
    args={**base,"country":"ID","tax_number":private,"acknowledge_tax_setting":True}
    def read(**more):
        return call(env.client,access,tax.READ,{**base,**more})
    def run(**more):
        return call(env.client,access,tax.TOOL,{**args,**more})
    def pending(**more):
        result=run(**more)["structuredContent"]
        assert result["dry_run"] and not result["upstream_dispatched"]
        assert private not in json.dumps(result) and "_private_snapshot" not in json.dumps(result)
        return {**more,"dry_run":False,"confirm":True,"intent_token":result["intent_token"]}
    assert read()["structuredContent"]=={"store_id":"S","group":"OTHER","configured":False,"country":None,"tax_type":None,"tax_identifiers_omitted":True}
    assert read(store_id="unknown")["isError"]
    assert run(acknowledge_tax_setting=False)["isError"]
    assert run(country="ZZ")["isError"]
    assert run(tax_number="  ")["isError"]
    assert run(tax_number="a\nb")["isError"]
    state["result"]="fail"
    assert read()["isError"]
    state["result"]="success"
    for bad in ([],[{"key":"EU","shopSettingMap":{}}],[{"key":"OTHER","shopSettingMap":None}],[{"key":"OTHER","shopSettingMap":{"S":{"taxNumber":"unverified"}}}]):
        state["groups"]=bad
        assert read()["isError"]
    state["groups"]=[{"key":"OTHER","name":"Other","shopSettingMap":{"OTHER-SHOP":old}}]
    for choices in ([],[{"value":"ID"},{"value":"ID"}]):
        saved=state["choices"];state["choices"]=choices
        assert read()["isError"]
        state["choices"]=saved
    token=pending()
    assert not sent
    assert run(**{**token,"tax_number":"SYNTHETIC-CHANGED"})["isError"]
    assert not sent
    state["groups"][0]["shopSettingMap"]["OTHER-SHOP"]={**old,"taxNumber":"SYNTHETIC-NEW-OTHER"}
    assert run(**token)["isError"]
    assert not sent
    state["groups"][0]["shopSettingMap"]["OTHER-SHOP"]=old
    result=run(**token)["structuredContent"]
    assert result["completion_verified"] and result["setting"]["configured"]
    assert private not in json.dumps(result)
    assert state["groups"][0]["shopSettingMap"]["OTHER-SHOP"]==old
    assert read()["structuredContent"]["country"]=="ID"
    assert private not in json.dumps(read())
    assert run(**token)["isError"] and len(sent)==1
    assert run()["isError"]
    state["save"]=False
    assert run(**pending(country="SG"))["isError"]
    assert len(sent)==2
    with DB(env.db) as d:
        assert all(private not in json.dumps(log.detail) and "SYNTHETIC-PRESERVE" not in json.dumps(log.detail) for log in d.scalars(select(AuditLog)))

