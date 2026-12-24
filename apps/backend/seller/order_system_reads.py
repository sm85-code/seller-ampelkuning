"""Bounded read-only bindings observed in authenticated official EasyBoss UI."""
from seller.easyboss import BrokerError

# path, response key, mode, allowlisted scalar fields, identity, description
CONFIG_READS = {
    "system_tax_settings": ("/api/logistics/tax_setting/getShopTaxSetting","settingGroupList","tax",
        (),None,"Grup pengaturan pajak toko dan opsi negara/jenis pajak; tanpa nomor pajak atau data pribadi"),
    "order_process_settings": ("/api/order/op_setting/getOpSetting","opSetting","settings",
        ("useOldOpVersion","notMatchAuditRuleActionNextStep","isOpenPackageWaitAudit","isShowPurchaseTab",
         "isForceUseStorage","isPushStockOutPackageItemToThirdWarehouse","isUnpaidAutoUseStorage",
         "isOpenNewSearchPanel","orderTipLastDeliveryLeftHours","isOrderTipBuyerRefund","isOrderTipBuyerCancel",
         "isAutoMarkWaybillAfterSuccessPrint","autoProcessWaitCollectionType","isIgnoreShipFailError",
         "isOpenSystemDistributeWarehouseRule","isPostThirdWarehouseAfterLogisticsNo",
         "orderPackageUseStorageRule","isAutoCreateWarehouseReturnOrder"),None,"Pengaturan proses pesanan dan inventaris"),
    "order_tiktok_settings": ("/api/order/op_setting/getOpSettingTiktok","opSettingTiktok","settings",
        ("localShopShipType","showLastDeliveryType"),None,"Pengaturan pesanan TikTok"),
    "order_auto_pack_rules": ("/api/order/package_auto_arrange_rule/searchRuleList","opOrderPackageAutoArrangeRuleList","rules",
        ("opOrderPackageAutoArrangeRuleId","ruleName","isApplyAllShop","isEnabled","sort","gmtCreate","gmtModified"),
        "opOrderPackageAutoArrangeRuleId","Daftar aturan auto pack (baca saja)"),
    "order_logistics_rules": ("/api/order/logistics_match_rule/searchLogisticsMatchRuleList","logisticsMatchRuleList","rules",
        ("logisticsMatchRuleId","ruleName","isEnabled","sort","logisticsType","actionStep","distributionLogistics"),
        "logisticsMatchRuleId","Daftar aturan logistik aktif"),
    "order_logistics_rule_counts": ("/api/order/logistics_match_rule/getLogisticsMatchRuleTabAndCountMap",
        "logisticsMatchRuleTabAndCountMap","counts",("enable","disable","all"),None,"Jumlah aturan logistik"),
    "order_warehouse_rules": ("/api/order/package_warehouse_rule/searchOpOrderPackageWarehouseRuleList",
        "opOrderPackageWarehouseRuleList","rules",("opOrderPackageWarehouseRuleId","ruleName","isEnabled","sort","warehouseId","warehouseType","warehouseName"),
        "opOrderPackageWarehouseRuleId","Daftar aturan alokasi gudang"),
    "order_marking_rules": ("/api/order/package_marking_rule/searchOpOrderPackageMarkingRuleList",
        "opOrderPackageMarkingRuleList","rules",("opOrderPackageMarkingRuleId","ruleName","isEnabled","sort"),
        "opOrderPackageMarkingRuleId","Daftar aturan penandaan pesanan"),
    "order_gift_rules": ("/api/order/package_gift_rule/searchOpOrderPackageGiftRuleList",
        "opOrderPackageGiftRuleList","rules",("opOrderPackageGiftRuleId","ruleName","isEnabled","sort"),
        "opOrderPackageGiftRuleId","Daftar aturan hadiah"),
    "order_commission_settings": ("/api/order/op_setting/getCommissionSettingList","shopList","commission",
        ("shopId","platform","platformShopName","shopNick","siteName"),"shopId","Konfigurasi komisi toko Lazada, TikTok atau Tokopedia Shop"),
    "system_exchange_rates": ("/api/common/exchange_rate/getAccountExchangeRateList","accountExchangeRateList","list",
        ("exchangeRateAccountSettingId","fromCurrency","toCurrency","exchangeRule","exchangeRate"),
        "exchangeRateAccountSettingId","Daftar kurs yang disetel pada EasyBoss"),
    "system_currency_codes": ("/api/common/exchange_rate/getCurrencyCodes","currencyCodes","codes",(),None,"Kode mata uang EasyBoss"),
    "system_roles": ("/api/auth/account/getRoleList","roleList","page",
        ("rbacRoleId","roleName","roleDesc","memberCount","gmtCreate","gmtModified"),"rbacRoleId","Daftar peran akun EasyBoss"),
    "system_members": ("/api/auth/account/getSubAccountList","subAccountList","page",
        ("subAppAccountId","fullName","status","gmtLastLogin","gmtCreate","gmtModified"),"subAppAccountId","Daftar anggota akun, tanpa kontak, IP atau kredensial"),
}
EMPTY_LIVE = {"order_logistics_rules","order_warehouse_rules","order_marking_rules","order_gift_rules","system_exchange_rates"}

def config_payload(key,args):
    if key=="order_logistics_rules":
        return {"isEnabled":"1"}
    if key=="order_commission_settings":
        return {"platform":args.platform}
    if CONFIG_READS[key][2]=="page":
        return {"pageSize":20,"page":args.page,**({"fullName":""} if key=="system_members" else {})}
    return None

def output_config(key,result,args,secrets):
    from seller.mcp_read import project,rows,string_ids,safe_value,page_info
    path,group,mode,fields,identity,_=CONFIG_READS[key]
    if mode=="tax":
        groups=[]
        for raw in rows(result,group):
            entry=project(raw,("key","name"),secrets)
            settings=raw.get("shopSettingMap")
            if set(entry)!={"key","name"} or any(not isinstance(v,str) or not v for v in entry.values()):
                raise BrokerError("Skema grup pajak berubah")
            if not isinstance(settings,(dict,list)) or len(settings)>1000:
                raise BrokerError("Skema daftar pengaturan pajak berubah")
            groups.append({**entry,"setting_entry_count":len(settings)})
        options={}
        for field in ("countryOptions","taxTypeOptions"):
            values=[project(raw,("value","label"),secrets) for raw in rows(result,field)]
            if any(set(v)!={"value","label"} or any(not isinstance(x,str) or not x for x in v.values()) for v in values):
                raise BrokerError("Skema opsi pajak berubah")
            options[field]=values
        return {"operation":key,"groups":groups,**options,"tax_identifiers_omitted":True}
    if mode=="settings":
        data=project(result.get(group),fields,secrets)
        if set(data)!=set(fields) or any(type(v) not in (str,int,bool) for v in data.values()):
            raise BrokerError("Skema konfigurasi pesanan berubah")
        return {"operation":key,"settings":data}
    if mode=="counts":
        data=project(result.get(group),fields,secrets)
        if set(data)!=set(fields) or any(type(v) is not int or v<0 for v in data.values()):
            raise BrokerError("Skema jumlah aturan berubah")
        return {"operation":key,"counts":data}
    if mode=="codes":
        codes=rows(result,group)
        if any(not isinstance(c,str) or not c or safe_value(c,secrets,16)!=c for c in codes):
            raise BrokerError("Skema mata uang berubah")
        return {"operation":key,"codes":codes,"total":len(codes)}
    data=[]
    for raw in rows(result,group):
        row=string_ids(project(raw,fields,secrets),tuple(f for f in fields if f.endswith("Id")))
        if not isinstance(row.get(identity),str) or not row[identity]:
            raise BrokerError("Identitas konfigurasi berubah")
        if mode=="commission":
            if row.get("platform")!=args.platform or "commissionSetting" not in raw:
                raise BrokerError("Identitas komisi berubah")
            setting=raw["commissionSetting"]
            row["commissionSetting"]=None if setting is None else project(setting,("type","commissionRate"),secrets)
        elif key=="order_auto_pack_rules":
            if "ruleContent" in raw:
                row["ruleContent"]=project(raw["ruleContent"],("autoSelectPickUpTime","profitLimit","profitRatioSwitch",
                    "profitRatioType","profitRatio","skipHasFlagSwitch","skipHasNoteSwitch","skipHasFlagType",
                    "isApplyAllDistributor","isExcludeRunDateEffect","isOpenNoAutoPresaleHour","isOpenNoAutoByGoodsSkuIds",
                    "autoType","autoSelfType","autoSelfHours","noAutoPresaleHour"),secrets)
            if "shopIds" in raw:
                ids=rows(raw,"shopIds")
                if any(type(x) not in (int,str) or safe_value(x,secrets) is None for x in ids):
                    raise BrokerError("Skema toko aturan berubah")
                row["shopIds"]=[str(x) for x in ids]
        data.append(row)
    if mode in ("list","commission"):
        return {"operation":key,"rows":data,"total":len(data),"complete":True}
    total=result.get("total")
    if type(total) is not int or total<0 or len(data)>total:
        raise BrokerError("Skema daftar konfigurasi berubah")
    if mode=="page":
        if len(data)!=min(20,max(0,total-(args.page-1)*20)):
            raise BrokerError("Skema pagination konfigurasi berubah")
        return {"operation":key,"rows":data,"total":total,**page_info(total,args)}
    return {"operation":key,"rows":data,"total":total,"complete":len(data)==total,
            "filter":"enabled" if key=="order_logistics_rules" else "default_ui"}
