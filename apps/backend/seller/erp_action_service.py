"""Narrow authenticated ERP action bridge. Uses existing Seller intents.

Separate deployment credential, pinned account and exact shop identities. The
existing Seller actor authorization, fresh preview and shared fence still apply.
No arbitrary account, upstream request, or generic execution method.
"""
from fastapi import HTTPException, Header
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from typing import Literal
from types import SimpleNamespace
from seller.auto_orders import native_conflict
from sqlalchemy.orm import Session
from seller.easyboss import BrokerError, Denied, RateLimited
from seller.erp_read_contract import account
from seller.models import User, VerifiedStoreDirectory, AutoOrderRule
from seller import auto_order_api
from seller.auto_orders import view as rule_view
from seller.store_visibility import is_hidden
from seller.order_actions import ArrangeOrder, LabelOrder, ERPLabelOrder, OrderTarget, execute
from seller.product_actions import PriceStock, TitleChange, ProductTarget, AttributeChange, PhotoUpload, digest, execute_product
from seller.erp_product_read import product_target
from seller.erp_provider_fence import managed, active_source, lease, automatic_owner
from seller.mcp_read import run_account


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: Literal["shopee", "tiktok", "lazada"] = "shopee"
    store_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    marketplace_shop_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")


class Automation(Target):
    platform: Literal["shopee", "tiktok", "lazada"] = Field(...)
    operation: Literal["read", "preview", "save"]
    enabled: bool = False
    confirm: bool = False
    start_hour: int = Field(0, ge=0, le=23)
    end_hour: int = Field(24, ge=1, le=24)
    courier: str = Field("", max_length=100)


class CatalogSync(Target):
    status: Literal["onsale", "offline"]


class ContextualSync(Target):
    kind: Literal["orders", "order_numbers", "products", "stores", "tracking"]
    operation: Literal["status", "queue"]
    order_numbers: list[str] = Field(default_factory=list, max_length=20)


class Order(Target):
    order_number: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")


class Label(Order):
    reprint: bool | None = None


class Arrange(Order):
    method: Literal["platform_default", "dropOff", "pickUp"]
    automatic: bool = False
    branch_id: str | None = Field(None, min_length=1, max_length=100)
    address_id: str | None = Field(None, min_length=1, max_length=100)
    pickup_time_id: str | None = Field(None, min_length=1, max_length=100)
    slug: str | None = Field(None, min_length=1, max_length=100)
    tracking_no: str | None = Field(None, min_length=1, max_length=100)


class Edit(Target):
    expected_before: str | None = Field(None, min_length=1, max_length=512)
    item_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    kind: Literal["price", "stock", "title"]
    value: str = Field(min_length=1, max_length=255)
    model_id: str | None = Field(None, pattern=r"^[A-Za-z0-9_-]{1,100}$")


class Editor(Target):
    item_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    include_categories: bool = False
    include_logistics: bool = False
    category_lookup_id: str | None = Field(None,pattern=r"^[0-9]{1,30}$")
    brand_query: str = Field("",max_length=100)


class AttributeEdit(Target):
    item_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    change: dict = Field(max_length=24)
    confirm: bool = False
    expected_preview: str | None = Field(None,pattern=r"^[0-9a-f]{64}$")


class Upload(Target):
    item_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    mime_type: Literal["image/jpeg","image/png"]
    image_base64: str = Field(min_length=12,max_length=4194304)
    confirm: Literal[True]


def install(app, engine, broker, scope):
    def access(db, body, authorization):
        try:
            scope.authenticate(authorization)
        except Denied:
            raise HTTPException(401,"action_service_unauthorized") from None
        binding=scope.binding(body.platform,body.store_id)
        if binding.marketplace_id!=body.marketplace_shop_id:
            raise Denied("action_scope_mismatch")
        a=account(db,scope)
        directory=db.get(VerifiedStoreDirectory,(scope.account_id,body.platform),populate_existing=True)
        if not directory or binding.easyboss_id not in directory.store_ids or not a.write_enabled:
            raise Denied("action_store_unavailable")
        actor=db.get(User,a.owner_id,populate_existing=True)
        if not actor or not actor.active or actor.role not in ("account_admin","super_admin"):
            raise Denied("action_actor_unavailable")
        if body.platform == "shopee" and managed(scope.account_id,binding.easyboss_id) is None:
            raise Denied("action_fence_not_configured")
        return binding,actor

    def fail(exc):
        if isinstance(exc,RateLimited):
            raise HTTPException(429,"upstream_rate_limited",headers={"Retry-After":str(exc.retry_after)}) from None
        raise HTTPException(409 if isinstance(exc,Denied) else 503,"action_not_verified") from None

    @app.post("/v1/catalog-sync")
    def catalog_sync(body:CatalogSync, authorization:str|None=Header(None)):
        # Account-wide marketplace read refresh only: use the same queue, eligibility,
        # actor permissions and audit as the Seller button. No listing mutation.
        from seller import sync_api
        with Session(engine) as db:
            try:
                try:
                    scope.authenticate(authorization)
                except Denied:
                    raise HTTPException(401,"action_service_unauthorized") from None
                binding=scope.binding(body.platform,body.store_id)
                if binding.marketplace_id!=body.marketplace_shop_id:
                    raise Denied("action_scope_mismatch")
                a=account(db,scope)
                directory=db.get(VerifiedStoreDirectory,(scope.account_id,body.platform),populate_existing=True)
                expected={b.easyboss_id for b in scope.shops if b.platform==body.platform}
                if not directory or not expected or set(directory.store_ids)!=expected:
                    raise Denied("catalog_sync_scope_mismatch")
                actor=db.get(User,a.owner_id,populate_existing=True)
                if not actor or not actor.active or actor.role not in ("account_admin","super_admin"):
                    raise Denied("action_actor_unavailable")
                if is_hidden(db,scope.account_id,binding.platform,binding.easyboss_id):
                    raise Denied("catalog_sync_store_hidden")
                dataset=f"products:{body.platform}:{body.status}"
                result=sync_api.queue(sync_api.RefreshInput(account_id=scope.account_id,dataset=dataset),actor,db)
                return {"contract":"seller-erp-catalog-sync-v1","shop_id":binding.easyboss_id,
                        "marketplace_shop_id":binding.marketplace_id,"dataset":dataset,"status":result["status"]}
            except BrokerError as exc:
                fail(exc)
            finally:
                db.rollback()

    @app.post("/v1/contextual-sync")
    def contextual(body:ContextualSync,authorization:str|None=Header(None)):
        from seller import contextual_sync as cs, sync_api, tracking_monitor
        from seller.auth import authorize
        with Session(engine) as db:
            try:
                binding,actor=access(db,body,authorization)
                a=sync_api.sync_access(db,actor,scope.account_id)
                if body.kind in ("orders","stores","tracking"):
                    for platform in sync_api.PLATFORMS:
                        directory=db.get(VerifiedStoreDirectory,(scope.account_id,platform))
                        expected={b.easyboss_id for b in scope.shops if b.platform==platform}
                        if not directory or set(directory.store_ids)!=expected:
                            raise Denied("contextual_sync_scope_mismatch")
                if body.kind != "order_numbers" and body.order_numbers:
                    raise Denied("contextual_sync_unexpected_numbers")
                result={"contract":"seller-erp-contextual-sync-v1","shop_id":binding.easyboss_id,
                        "marketplace_shop_id":binding.marketplace_id}
                aid=scope.account_id
                if body.kind=="stores":
                    keys=sync_api.store_keys(db,a,actor,"")
                    result["sync"]=sync_api.queue_store_sync(sync_api.StoreRefresh(account_id=aid),actor,db) if body.operation=="queue" else sync_api.store_sync_view(db,a,keys)
                elif body.kind=="tracking":
                    if body.operation=="queue":
                        tracking_monitor.refresh(tracking_monitor.Refresh(account_id=aid),actor,db)
                    result["sync"]=tracking_monitor.monitor(account_id=aid,platform="",status="",store_id="",courier="",keyword="",page=1,page_size=1,user=actor,db=db)["sync"]
                else:
                    domain="products" if body.kind=="products" else "orders"
                    authorize(db,actor,aid,domain)
                    if body.operation=="queue":
                        target=cs.Target(kind=body.kind,platform=None if body.kind=="orders" else binding.platform,
                            store_id=None if body.kind=="orders" else binding.easyboss_id,order_numbers=body.order_numbers)
                        items=cs.queue(db,actor,aid,[target])
                    else:
                        items=cs.status(db,aid,domain)
                    result["items"]=[item for item in items if
                        (body.kind=="orders" and (item["kind"]=="orders" or (item["kind"]=="order_numbers" and any(b.platform==item["platform"] and b.easyboss_id==item["store_id"] for b in scope.shops))))
                        or (body.kind==item["kind"] and item["platform"]==binding.platform and item["store_id"]==binding.easyboss_id)]
                return result
            except ValidationError:
                raise HTTPException(422,"Target Sinkronisasi Tidak Valid") from None
            except BrokerError as exc:
                fail(exc)
            finally:
                db.rollback()

    @app.post("/v1/automation-rule")
    def automation_rule(body:Automation,authorization:str|None=Header(None)):
        # Only the existing pinned account and exact marketplace identity are allowed.
        # Read and change the same Seller rule; no duplicate scheduler.
        with Session(engine) as db:
            try:
                binding,actor=access(db,body,authorization)
                auto_order_api.access(db,actor,scope.account_id)
                if is_hidden(db,scope.account_id,binding.platform,binding.easyboss_id):
                    raise Denied("automation_store_hidden")
                payload=auto_order_api.RuleInput(account_id=scope.account_id,store_id=binding.easyboss_id,
                    platform=binding.platform,enabled=body.enabled,confirm=body.confirm,
                    start_hour=body.start_hour,end_hour=body.end_hour,courier=body.courier)
                if body.operation=="read":
                    row=db.get(AutoOrderRule,(scope.account_id,binding.easyboss_id))
                    if row is not None and row.platform!=binding.platform:
                        raise Denied("automation_platform_mismatch")
                    result={**rule_view(row),"orders":auto_order_api.public_orders(db,row)} if row is not None else None
                elif body.operation=="preview":
                    result=auto_order_api.preview_rule(payload,broker,actor,db)
                else:
                    result=auto_order_api.save_rule(payload,broker,actor,db)
                return {"contract":"seller-erp-automation-v1","shop_id":binding.easyboss_id,
                        "marketplace_shop_id":binding.marketplace_id,"platform":binding.platform,"result":result}
            except BrokerError as exc:
                fail(exc)

    @app.post("/v1/source-readiness")
    def readiness(body:Target,authorization:str|None=Header(None)):
        from sqlalchemy import select
        from seller.models import OrderWriteIntent, ProductWriteIntent
        from seller.order_recovery import intent_state
        with Session(engine) as db:
            try:
                binding,_=access(db,body,authorization)
                unresolved=sum(intent_state(db,i)!="processed" for i in db.scalars(
                    select(OrderWriteIntent).where(OrderWriteIntent.account_id==scope.account_id,OrderWriteIntent.store_id==binding.easyboss_id)))
                unresolved+=sum(1 for _ in db.scalars(select(ProductWriteIntent).where(
                    ProductWriteIntent.account_id==scope.account_id,ProductWriteIntent.store_id==binding.easyboss_id,
                    ProductWriteIntent.status.in_(("pending","unknown")))))
                rules=run_account(db,broker,scope.account_id,"order_auto_pack_rules",{})
                conflict=not rules.get("complete") or any(
                    r.get("isEnabled") not in (False,0,"0") and (
                        r.get("isApplyAllShop") not in (False,0,"0") or not isinstance(r.get("shopIds"),list)
                        or binding.easyboss_id in map(str,r["shopIds"])) for r in rules.get("rows",[]))
                return {"contract":"seller-erp-source-readiness-v1","shop_id":binding.easyboss_id,
                        "marketplace_shop_id":binding.marketplace_id,"unresolved":unresolved,
                        "external_automation":bool(conflict)}
            except BrokerError as exc:
                fail(exc)

    @app.post("/v1/order-options")
    def options(body:Order,authorization:str|None=Header(None)):
        with Session(engine) as db:
            try:
                binding,actor=access(db,body,authorization)
                if active_source(scope.account_id,binding.easyboss_id)!="easyboss":
                    raise Denied("action_source_changed")
                identity={"platform":binding.platform,"store_id":binding.easyboss_id,"marketplace_shop_id":binding.marketplace_id,
                          "order_number":body.order_number}
                plan=run_account(db,broker,scope.account_id,"_erp_order_capabilities",identity)
                target=OrderTarget(account_id=scope.account_id,store_id=binding.easyboss_id,order_id=body.order_number)
                data=execute(db,broker,actor,"options",target,channel="erp")
                if (plan.get("order_number")!=body.order_number or plan.get("marketplace_shop_id")!=binding.marketplace_id
                        or data.get("package_id")!=plan.get("package_id") or data.get("platform")!=binding.platform):
                    raise Denied("action_order_identity_mismatch")
                return {"contract":"seller-erp-options-v1","shop_id":binding.easyboss_id,"marketplace_shop_id":binding.marketplace_id,
                        "order_number":body.order_number,"options":{key:data[key] for key in (
                            "supported_methods","default_method","pickup_slots","dropoff_slugs","dropoff_branch_ids") if key in data}}
            except BrokerError as exc:
                fail(exc)

    @app.post("/v1/execute-arrange")
    def arrange(body:Arrange,authorization:str|None=Header(None)):
        with Session(engine) as db:
            try:
                binding,actor=access(db,body,authorization)
                identity={"platform":binding.platform,"store_id":binding.easyboss_id,"marketplace_shop_id":binding.marketplace_id,
                          "order_number":body.order_number}
                # ERP is the sole automatic scheduler of its managed Shopee
                # shops. A fresh upstream rule check prevents a second external
                # EasyBoss auto-pack executor; the existing intent and shared
                # fence still authorize the confirmed marketplace mutation.
                if body.automatic:
                    if automatic_owner(scope.account_id,binding.easyboss_id)!="erp":
                        raise Denied("erp_automatic_executor_retired")
                    if (body.platform != "shopee" or body.method != "dropOff"
                            or body.address_id is not None or body.pickup_time_id is not None
                            or body.tracking_no is not None or active_source(scope.account_id,binding.easyboss_id)!="easyboss"):
                        raise Denied("erp_automatic_scope_invalid")
                    rule=SimpleNamespace(account_id=scope.account_id,store_id=binding.easyboss_id)
                    if native_conflict(db,broker,rule):
                        raise Denied("erp_external_automation_conflict")
                # Verify exact marketplace identity before allowing the existing
                # Seller action planner to resolve its package and intent.
                plan=run_account(db,broker,scope.account_id,"_erp_order_capabilities",identity)
                if plan.get("order_number")!=body.order_number or plan.get("marketplace_shop_id")!=binding.marketplace_id:
                    raise Denied("action_order_identity_mismatch")
                target=ArrangeOrder(account_id=scope.account_id,store_id=binding.easyboss_id,order_id=body.order_number,
                    method=body.method,branch_id=body.branch_id,address_id=body.address_id,pickup_time_id=body.pickup_time_id,slug=body.slug,tracking_no=body.tracking_no)
                dry=execute(db,broker,actor,"arrange",target,channel="erp")
                confirmed=target.model_copy(update={"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
                result=execute(db,broker,actor,"arrange",confirmed,channel="erp")
                if result.get("arranged") is not True or result.get("package_id")!=plan.get("package_id"):
                    raise BrokerError("action_arrange_not_verified")
                return {"contract":"seller-erp-arrange-v1","shop_id":binding.easyboss_id,"marketplace_shop_id":binding.marketplace_id,
                        "order_number":body.order_number,"arranged":True,"method":result["method"]}
            except BrokerError as exc:
                fail(exc)

    @app.post("/v1/product-editor")
    def product_editor(body:Editor,authorization:str|None=Header(None)):
        with Session(engine) as db:
            try:
                binding,actor=access(db,body,authorization)
                if active_source(scope.account_id,binding.easyboss_id)!="easyboss":
                    raise Denied("action_source_changed")
                base=product_target(db,scope.account_id,binding,body.item_id)
                target=base.model_copy(update={k:getattr(body,k) for k in ("include_categories","include_logistics","category_lookup_id","brand_query")})
                result=execute_product(db,broker,actor,target,channel="erp")
                if str(result.get("product",{}).get("platformItemId"))!=body.item_id:
                    raise Denied("action_product_identity_mismatch")
                return {"contract":"seller-erp-editor-v1","shop_id":binding.easyboss_id,"marketplace_shop_id":binding.marketplace_id,
                        "item_id":body.item_id,"product":result["product"],"detail":result["detail"]}
            except BrokerError as exc:
                fail(exc)

    @app.post("/v1/product-attribute")
    def product_attribute(body:AttributeEdit,authorization:str|None=Header(None)):
        with Session(engine) as db:
            try:
                binding,actor=access(db,body,authorization)
                if active_source(scope.account_id,binding.easyboss_id)!="easyboss":
                    raise Denied("action_source_changed")
                base=product_target(db,scope.account_id,binding,body.item_id)
                allowed=set(AttributeChange.model_fields)-set(ProductTarget.model_fields)-{"dry_run","confirm","intent_token"}
                if set(body.change)-allowed:
                    raise Denied("invalid_attribute_fields")
                try:
                    target=AttributeChange(**base.model_dump(),**body.change)
                except ValidationError:
                    raise Denied("invalid_attribute_values") from None
                dry=execute_product(db,broker,actor,target,True,channel="erp")
                changes=dry.get("changes") or []
                if (str(dry.get("product",{}).get("platformItemId"))!=body.item_id or len(changes)!=1
                        or changes[0].get("kind")!=target.attribute):
                    raise Denied("action_product_identity_mismatch")
                fingerprint=digest([binding.easyboss_id,body.item_id,body.change,changes])
                result={"contract":"seller-erp-attribute-v1","shop_id":binding.easyboss_id,"marketplace_shop_id":binding.marketplace_id,
                        "item_id":body.item_id,"changes":changes,"preview":fingerprint,"applied":False}
                if body.confirm:
                    if fingerprint!=body.expected_preview:
                        raise Denied("product_preview_changed")
                    confirmed=target.model_copy(update={"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
                    observed=execute_product(db,broker,actor,confirmed,True,channel="erp")
                    outcomes=observed.get("outcomes") or []
                    if len(outcomes)!=1 or outcomes[0].get("kind")!=target.attribute or outcomes[0].get("status") not in ("applied","unchanged"):
                        raise BrokerError("action_product_not_verified")
                    result["applied"]=True
                return result
            except BrokerError as exc:
                fail(exc)

    @app.post("/v1/product-photo")
    def product_photo(body:Upload,authorization:str|None=Header(None)):
        with Session(engine) as db:
            try:
                binding,actor=access(db,body,authorization)
                if active_source(scope.account_id,binding.easyboss_id)!="easyboss":
                    raise Denied("action_source_changed")
                base=product_target(db,scope.account_id,binding,body.item_id)
                target=PhotoUpload(**base.model_dump(),mime_type=body.mime_type,image_base64=body.image_base64,confirm=True)
                result=execute_product(db,broker,actor,target,True,channel="erp")
                if result.get("product_changed") is not False or not isinstance(result.get("image_url"),str):
                    raise BrokerError("photo_upload_not_verified")
                return {"contract":"seller-erp-photo-v1","shop_id":binding.easyboss_id,"marketplace_shop_id":binding.marketplace_id,
                        "item_id":body.item_id,"image_url":result["image_url"],"product_changed":False}
            except BrokerError as exc:
                fail(exc)

    @app.post("/v1/execute-product")
    def edit(body:Edit,authorization:str|None=Header(None)):
        with Session(engine) as db:
            try:
                binding,actor=access(db,body,authorization)
                base=product_target(db,scope.account_id,binding,body.item_id)
                if body.kind=="title":
                    if body.model_id is not None:
                        raise Denied("invalid_title_target")
                    target=TitleChange(**base.model_dump(),new_title=body.value)
                else:
                    if not body.value.isascii() or not body.value.isdigit() or len(body.value)>13 or not body.model_id:
                        raise Denied("invalid_numeric_target")
                    value=int(body.value)
                    if not (0<=value<=10**9 if body.kind=="stock" else 1<=value<=10**12):
                        raise Denied("invalid_numeric_value")
                    target=PriceStock(**base.model_dump(),platform_sku_id=body.model_id,**{body.kind:value})
                dry=execute_product(db,broker,actor,target,True,channel="erp")
                if str(dry.get("product",{}).get("platformItemId"))!=body.item_id:
                    raise Denied("action_product_identity_mismatch")
                if body.expected_before is not None:
                    from decimal import Decimal, InvalidOperation
                    changes=dry.get("changes") or []
                    if len(changes)!=1 or changes[0].get("kind")!=body.kind:
                        raise Denied("product_preview_changed")
                    before=(changes[0].get("before") or {}).get("title" if body.kind=="title" else body.model_id)
                    try:
                        same=(before==body.expected_before if body.kind=="title"
                              else Decimal(str(before))==Decimal(body.expected_before))
                    except InvalidOperation:
                        same=False
                    if not same:
                        raise Denied("product_preview_changed")
                confirmed=target.model_copy(update={"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
                result=execute_product(db,broker,actor,confirmed,True,channel="erp")
                outcomes=result.get("outcomes") or []
                if len(outcomes)!=1 or outcomes[0].get("kind")!=body.kind or outcomes[0].get("status") not in ("applied","unchanged"):
                    raise BrokerError("action_product_not_verified")
                return {"contract":"seller-erp-product-write-v1","shop_id":binding.easyboss_id,"marketplace_shop_id":binding.marketplace_id,
                        "item_id":body.item_id,"kind":body.kind,"model_id":body.model_id,"value":body.value,"verified":True}
            except BrokerError as exc:
                fail(exc)

    @app.post("/v1/execute-label")
    def label(body:Label,authorization:str|None=Header(None)):
        with Session(engine) as db:
            try:
                binding,actor=access(db,body,authorization)
                plan=run_account(db,broker,scope.account_id,"_erp_order_capabilities",{
                    "platform":binding.platform,"store_id":binding.easyboss_id,"marketplace_shop_id":binding.marketplace_id,
                    "order_number":body.order_number})
                if (plan.get("label_available") is not True or plan.get("order_number")!=body.order_number
                        or plan.get("marketplace_shop_id")!=binding.marketplace_id
                        or active_source(scope.account_id,binding.easyboss_id) != "easyboss"):
                    raise Denied("label_unavailable")
                with lease(scope.account_id,binding.easyboss_id,"shipping_label") as held:
                    target=LabelOrder(account_id=scope.account_id,store_id=binding.easyboss_id,
                        order_id=body.order_number,package_id=plan["package_id"])
                    if body.reprint is not None:
                        target=ERPLabelOrder(**target.model_dump(),reprint=body.reprint)
                    result=execute(db,broker,actor,"label",target,channel="erp")
                    if held is not None:
                        held["verified"]=True
                return {"contract":"seller-erp-label-v1","shop_id":binding.easyboss_id,"marketplace_shop_id":binding.marketplace_id,
                        "order_number":body.order_number,"package_id":plan["package_id"],"pdf_base64":result["pdf_base64"]}
            except BrokerError as exc:
                fail(exc)

    @app.post("/v1/execute-ready-ship")
    def ready_ship(body:Order,authorization:str|None=Header(None)):
        from seller.lazada_ready_ship import ReadyShipOrder, execute_ready_ship
        with Session(engine) as db:
            try:
                binding,actor=access(db,body,authorization)
                if binding.platform!="lazada":
                    raise Denied("ready_ship_lazada_only")
                plan=run_account(db,broker,scope.account_id,"_erp_order_capabilities",{
                    "platform":binding.platform,"store_id":binding.easyboss_id,
                    "marketplace_shop_id":binding.marketplace_id,"order_number":body.order_number})
                if (plan.get("order_number")!=body.order_number
                        or plan.get("marketplace_shop_id")!=binding.marketplace_id
                        or plan.get("lazada_manual_ready_ship_candidate") is not True):
                    raise Denied("ready_ship_not_verified")
                target=ReadyShipOrder(account_id=scope.account_id,store_id=binding.easyboss_id,
                    order_id=body.order_number,package_id=plan["package_id"])
                dry=execute_ready_ship(db,broker,actor,target)
                confirmed=target.model_copy(update={"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
                result=execute_ready_ship(db,broker,actor,confirmed)
                if result.get("ready_to_ship") is not True:
                    raise BrokerError("ready_ship_not_verified")
                return {"contract":"seller-erp-ready-ship-v1","shop_id":binding.easyboss_id,
                        "marketplace_shop_id":binding.marketplace_id,"order_number":body.order_number,
                        "ready_to_ship":True}
            except BrokerError as exc:
                fail(exc)
