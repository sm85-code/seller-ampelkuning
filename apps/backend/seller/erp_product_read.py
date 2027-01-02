"""ERP read-only product readiness. Reuse Seller's product engine, not its billing."""
from seller.erp_read_contract import ContractError, identity, slot_rows
from seller.models import SyncDataset
from seller.product_actions import (ProductTarget, PriceStock, TitleChange, build_edit_plans,
                                    current_snapshot, read_product_core)


def product_target(db, account_id, binding, item_id):
    matches=[]
    for tab in ("onsale", "offline"):
        rows=slot_rows(db.get(SyncDataset,(account_id,f"products:{binding.platform}:{tab}"),populate_existing=True))
        for row in rows:
            if row.get("shopId")==binding.easyboss_id and row.get("platformItemId")==item_id:
                if row.get("platform")!=binding.platform or row.get("status")!=("onsale" if tab=="onsale" else "forsale"):
                    raise ContractError("product_identity_mismatch")
                matches.append((tab,row))
    if len(matches)!=1:
        raise ContractError("product_identity_unavailable")
    tab,row=matches[0]
    internal=identity(row.get("itemId"))
    title=row.get("title") or row.get("itemTitle") or ""
    if not isinstance(title,str) or len(title)>512 or len(internal)>100 or len(binding.easyboss_id)>100:
        raise ContractError("invalid_product_target")
    return ProductTarget(account_id=account_id,platform=binding.platform,store_id=binding.easyboss_id,
                         product_id=internal,title=title,status=tab)


def read_capabilities(db, broker, cookies, account_id, binding, item_id):
    target=product_target(db,account_id,binding,item_id)
    row,pid,detail,_=read_product_core(broker,cookies,target,expected_native_id=item_id)
    snapshot=current_snapshot(broker,cookies,target,row,pid,detail)
    return {"contract":"seller-erp-product-capabilities-v1",
            "platform":binding.platform,"shop_id":binding.easyboss_id,
            "marketplace_shop_id":binding.marketplace_id,"item_id":pid,
            "title_verified":bool(detail.get("itemName") or detail.get("productName") or detail.get("title")),
            "variant_count":len(snapshot),"price_stock_verified":bool(snapshot),
            "writes_enabled":False}


def read_edit_plan(db,broker,cookies,account_id,binding,item_id,kind,value,model_id=None):
    """Read the actual batch contract, discard all write payloads and intents."""
    base=product_target(db,account_id,binding,item_id)
    if base.status!="onsale":
        raise ContractError("product_not_active")
    if kind=="title":
        if model_id is not None or not isinstance(value,str) or not 1<=len(value)<=255:
            raise ContractError("invalid_product_edit")
        target=TitleChange(**base.model_dump(),new_title=value)
    elif kind in ("price","stock"):
        if not isinstance(value,str) or not value.isascii() or not value.isdigit() or len(value)>13:
            raise ContractError("invalid_product_edit")
        n=int(value)
        if (kind=="price" and not 1<=n<=10**12) or (kind=="stock" and not 0<=n<=10**9):
            raise ContractError("invalid_product_edit")
        if model_id is not None and len(identity(model_id))>100:
            raise ContractError("invalid_product_edit")
        target=PriceStock(**base.model_dump(),platform_sku_id=model_id,**{kind:n})
    else:
        raise ContractError("invalid_product_edit")
    row,pid,detail,_=read_product_core(broker,cookies,target,expected_native_id=item_id)
    snapshot={} if kind=="title" else current_snapshot(broker,cookies,target,row,pid,detail)
    sku,plans=build_edit_plans(broker,cookies,target,pid,detail,snapshot)
    plan=plans[0]
    return {"contract":"seller-erp-product-edit-plan-v1","platform":binding.platform,
            "shop_id":binding.easyboss_id,"marketplace_shop_id":binding.marketplace_id,"item_id":pid,
            "kind":kind,"model_id":None if kind=="title" else sku,
            "before":plan["before"][sku],"after":plan["after"][sku],
            "writes_enabled":False,"applied":False}


def read_display_detail(db, broker, cookies, account_id, binding, item_id):
    """Read the same verified product detail used by the Seller workspace."""
    target=product_target(db,account_id,binding,item_id)
    _,pid,detail,_=read_product_core(broker,cookies,target,expected_native_id=item_id,fast_read=True)
    return {"contract":"seller-erp-product-display-v1","platform":binding.platform,
            "shop_id":binding.easyboss_id,"marketplace_shop_id":binding.marketplace_id,
            "item_id":pid,"detail":detail,"writes_enabled":False}
