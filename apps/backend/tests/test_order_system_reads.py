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

def test_logistics_rule_followup(mcp_env,monkeypatch):
    from seller import logistics_rule_actions as rule
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    row={"logisticsMatchRuleId":"R","ruleName":"Synthetic","logisticsType":"self","isEnabled":"1",
         "distributionMethod":"1","distributionLogisticsConfigIds":"C","ruleContent":{"shopIds":["S"],"consigneeName":"private condition"}}
    state={"rows":[row],"result":"success","readback":True,"detail":None,"total_delta":0,"ignore_filter":False}
    writes=[]
    def handler(req):
        if not req.url.path.startswith(rule.ROOT):
            return original.handle_request(req)
        op=req.url.path.rsplit("/",1)[-1]
        if op=="searchLogisticsMatchRuleList":
            status=req.url.params.get("isEnabled")
            name=req.url.params.get("ruleName")
            selected=[r for r in state["rows"] if (state["ignore_filter"] or not status or r["isEnabled"]==status) and (not name or name in r["ruleName"])]
            return httpx.Response(200,json={"result":state["result"],"total":len(selected)+state["total_delta"],"logisticsMatchRuleList":selected})
        if op=="getOpOrderPackageLogisticsMatchRuleInfo":
            return httpx.Response(200,json={"result":"success","opOrderPackageAuditRuleInfo":state["detail"] if state["detail"] is not None else row})
        fields=parse_qs(req.content.decode())
        writes.append((op,fields))
        if state["readback"]:
            if op=="deleteLogisticsMatchRuleRule":state["rows"]=[]
            elif op=="updateLogisticsMatchRuleSort":
                for r in state["rows"]:
                    r["sort"]=int(fields[f"logisticsMatchRuleIdAndSortMap[{r['logisticsMatchRuleId']}]"][0])
                state["rows"].sort(key=lambda r:r["sort"])
            else:row["isEnabled"]=fields["isEnabled"][0]
        return httpx.Response(200,json={"result":"success"})
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(name,**args):
        return call(env.client,access,name,{"account_id":"A",**args})
    assert run(rule.LIST,filter_status="enabled")["structuredContent"]["total"]==1
    assert run(rule.LIST,filter_status="disabled")["structuredContent"]["total"]==0
    assert run(rule.LIST,name_query="no match")["structuredContent"]["total"]==0
    state["result"]="fail";assert run(rule.LIST)["isError"];state["result"]="success"
    state["total_delta"]=1;assert run(rule.LIST)["isError"];state["total_delta"]=0
    state["ignore_filter"]=True;assert run(rule.LIST,filter_status="disabled")["isError"];state["ignore_filter"]=False
    old=row["ruleName"];row["ruleName"]="";assert run(rule.LIST)["isError"];row["ruleName"]=old
    state["detail"]={**row,"ruleName":"changed"};assert run(rule.DETAIL,record_id="R")["isError"]
    state["detail"]={**row,"ruleContent":[]};assert run(rule.DETAIL,record_id="R")["isError"]
    state["detail"]=None
    def detail():
        return run(rule.DETAIL,record_id="R")["structuredContent"]
    assert detail()["condition_fields"]==["consigneeName","shopIds"] and "private condition" not in str(detail())
    def args(operation,**kw):
        return {"record_id":"R","operation":operation,"expected_snapshot_sha256":detail()["snapshot_sha256"],"acknowledge_rule_change":True,**kw}
    assert run(rule.TOOL,**args("disable",acknowledge_rule_change=False))["isError"]
    assert run(rule.TOOL,**args("disable",expected_snapshot_sha256="0"*64))["isError"]
    assert run(rule.TOOL,**args("delete"))["isError"]
    row["logisticsType"]="third";assert run(rule.TOOL,**args("disable"))["isError"];row["logisticsType"]="self"
    def confirmed(operation):
        a=args(operation)
        preview=run(rule.TOOL,**a)["structuredContent"]
        assert preview["scope"]=="single_logistics_rule" and not preview["upstream_dispatched"]
        return {**a,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
    state["readback"]=False
    assert run(rule.TOOL,**confirmed("disable"))["isError"]
    state["readback"]=True
    assert run(rule.TOOL,**confirmed("disable"))["structuredContent"]["completion_verified"]
    previous=row["ruleContent"];row["ruleContent"]={}
    assert run(rule.TOOL,**args("enable"))["isError"];row["ruleContent"]=previous
    row["ruleContent"]["unknown"]=[]
    assert run(rule.TOOL,**args("enable"))["isError"];row["ruleContent"].pop("unknown")
    assert run(rule.TOOL,**confirmed("enable"))["structuredContent"]["completion_verified"]
    assert run(rule.TOOL,**confirmed("disable"))["structuredContent"]["completion_verified"]
    state["readback"]=False
    assert run(rule.TOOL,**confirmed("delete"))["isError"]
    state["readback"]=True
    result=run(rule.TOOL,**confirmed("delete"))["structuredContent"]
    assert result["completion_verified"] and not result["refresh_orders"]
    assert run(rule.LIST)["structuredContent"]["total"]==0
    assert all(op in ("setLogisticsMatchRuleIsEnabled","deleteLogisticsMatchRuleRule") for op,_ in writes)
    state["rows"]=[{**row,"sort":10},{**row,"logisticsMatchRuleId":"R2","ruleName":"Other","sort":30}]
    def sort_args(**kw):
        return {"rule_ids":["R2","R"],"acknowledge_rule_change":True,
                "expected_snapshot_sha256":run(rule.LIST)["structuredContent"]["snapshot_sha256"],**kw}
    for overrides in ({"acknowledge_rule_change":False},{"rule_ids":["R","R2"]},{"rule_ids":["R","missing"]},
                      {"expected_snapshot_sha256":"0"*64}):
        assert run(rule.SORT_TOOL,**sort_args(**overrides))["isError"]
    state["rows"][1]["logisticsType"]="third"
    assert run(rule.SORT_TOOL,**sort_args())["isError"]
    state["rows"][1]["logisticsType"]="self"
    state["rows"][1]["sort"]=10
    assert run(rule.SORT_TOOL,**sort_args())["isError"]
    state["rows"][1]["sort"]=30
    def confirm_sort():
        a=sort_args()
        p=run(rule.SORT_TOOL,**a)["structuredContent"]
        assert p["scope"]=="logistics_rule_priorities" and not p["upstream_dispatched"]
        return {**a,"dry_run":False,"confirm":True,"intent_token":p["intent_token"]}
    state["readback"]=False
    assert run(rule.SORT_TOOL,**confirm_sort())["isError"]
    state["readback"]=True
    result=run(rule.SORT_TOOL,**confirm_sort())["structuredContent"]
    assert result["completion_verified"] and not result["refresh_orders"]
    assert [(r["logisticsMatchRuleId"],r["sort"]) for r in state["rows"]]==[("R2",10),("R",30)]
