from unittest.mock import Mock
from seller import erp_action_service as api
from seller import lazada_ready_ship
from seller.product_actions import ProductTarget
from test_erp_stage4_coverage import bridge, BODY, ORDER, EDIT
from test_erp_read_service import HEADER
from test_mcp import mcp_env
from test_foundation import db


def test_tiktok_and_lazada_exact_scope(bridge, monkeypatch):
    c, _, _ = bridge
    monkeypatch.setattr(api, 'managed', lambda *a: None)
    plan = Mock(return_value={'order_number':'O','marketplace_shop_id':'20','package_id':'P'})
    monkeypatch.setattr(api, 'run_account', plan)
    execute = Mock(side_effect=[{'intent_token':'T'},{'arranged':True,'package_id':'P','method':'dropOff'}])
    monkeypatch.setattr(api, 'execute', execute)
    body={'platform':'tiktok','store_id':'T','marketplace_shop_id':'20','order_number':'O','method':'dropOff'}
    assert c.post('/v1/execute-arrange',json={**body,'marketplace_shop_id':'99'},headers=HEADER).status_code==409
    assert c.post('/v1/execute-arrange',json=body,headers=HEADER).json()['arranged']
    assert execute.call_count==2
    assert plan.call_args.args[-1]['platform']=='tiktok'


def test_ready_ship_exact_manual_intent(bridge, monkeypatch):
    c, _, _ = bridge
    plan=Mock(return_value={'order_number':'O','marketplace_shop_id':'30','package_id':'P','lazada_manual_ready_ship_candidate':True})
    monkeypatch.setattr(api,'run_account',plan)
    dispatch=Mock(side_effect=[{'intent_token':'T'},{'ready_to_ship':True}])
    monkeypatch.setattr(lazada_ready_ship,'execute_ready_ship',dispatch)
    url='/v1/execute-ready-ship'
    assert c.post(url,json=ORDER,headers=HEADER).status_code==409
    target={'platform':'lazada','store_id':'L','marketplace_shop_id':'30','order_number':'O'}
    assert c.post(url,json=target,headers=HEADER).json()['ready_to_ship']
    assert dispatch.call_count==2 and dispatch.call_args.args[-1].confirm
    plan.return_value['lazada_manual_ready_ship_candidate']=False
    dispatch.reset_mock()
    assert c.post(url,json=target,headers=HEADER).status_code==409
    dispatch.assert_not_called()
    plan.return_value['lazada_manual_ready_ship_candidate']=True
    dispatch.side_effect=[{'intent_token':'T'},{'ready_to_ship':False}]
    assert c.post(url,json=target,headers=HEADER).status_code==503


def test_product_preview_recheck(bridge,monkeypatch):
    c,_,_=bridge
    monkeypatch.setattr(api,'product_target',lambda *a:ProductTarget(account_id='A',store_id='S',product_id='LOCAL',platform='shopee'))
    dry={'product':{'platformItemId':'I'},'intent_token':'T','changes':[{'kind':'price','before':{'0':100}}]}
    execute=Mock(return_value=dry)
    monkeypatch.setattr(api,'execute_product',execute)
    path='/v1/execute-product'
    assert c.post(path,json={**EDIT,'expected_before':'90'},headers=HEADER).status_code==409
    assert execute.call_count==1
    assert c.post(path,json={**EDIT,'expected_before':'invalid'},headers=HEADER).status_code==409
    dry['changes']=[]
    assert c.post(path,json={**EDIT,'expected_before':'100'},headers=HEADER).status_code==409
    dry['changes']=[{'kind':'price','before':{'0':100}}]
    execute.side_effect=[dry,{'outcomes':[{'kind':'price','status':'applied'}]}]
    assert c.post(path,json={**EDIT,'expected_before':'100.0'},headers=HEADER).json()['verified']
    dry['changes']=[{'kind':'title','before':{'title':'Old'}}]
    execute.side_effect=[dry,{'outcomes':[{'kind':'title','status':'applied'}]}]
    assert c.post(path,json={**EDIT,'kind':'title','model_id':None,'value':'New','expected_before':'Old'},headers=HEADER).json()['verified']


def test_label_rejects_source_change(bridge,monkeypatch):
    c,_,_=bridge
    monkeypatch.setattr(api,'run_account',Mock(return_value={'order_number':'O','marketplace_shop_id':'10','package_id':'P','label_available':True}))
    monkeypatch.setattr(api,'active_source',lambda *a:'shopee_open_api')
    execute=Mock()
    monkeypatch.setattr(api,'execute',execute)
    assert c.post('/v1/execute-label',json=ORDER,headers=HEADER).status_code==409
    execute.assert_not_called()


def test_label_holds_provider_lease(bridge,monkeypatch):
    from contextlib import contextmanager
    c,_,_=bridge
    state={'verified':False}
    @contextmanager
    def lease(*args):
        assert args==('A','S','shipping_label')
        yield state
    monkeypatch.setattr(api,'lease',lease)
    monkeypatch.setattr(api,'run_account',Mock(return_value={'order_number':'O','marketplace_shop_id':'10','package_id':'P','label_available':True}))
    monkeypatch.setattr(api,'active_source',lambda *a:'easyboss')
    monkeypatch.setattr(api,'execute',Mock(return_value={'pdf_base64':'synthetic'}))
    assert c.post('/v1/execute-label',json=ORDER,headers=HEADER).status_code==200
    assert state['verified'] is True
    assert c.post('/v1/execute-label',json={**ORDER,'reprint':False},headers=HEADER).status_code==200
    assert api.execute.call_args.args[4].reprint is False


def test_monitor_scope_projection_and_limits(monkeypatch):
    from fastapi.testclient import TestClient
    from seller import erp_read_service, erp_read_contract, tracking_monitor
    from test_erp_read_service import setup
    db,scope,_,_=setup()
    monkeypatch.setattr(erp_read_service,'Session',lambda _:db)
    db.__enter__.return_value=db
    row={'platform':'tiktok','shopId':'T','platformOrderSn':'O','opOrderPackageLogisticsTraceId':'trace','logisticsStatus':'inTransit','logisticsNo':'RESI','logisticsCompany':'Courier','status':'normal','gmtLastTrace':'2026-12-28 12:00:00','private':'SECRET'}
    data={'items':[row],'total':1,'datasets':[{'dataset':'tracking:normal','status':'success','synced_at':None,'stale':True}],'partial':True,'stale':True}
    mock=Mock(return_value=data)
    monkeypatch.setattr(tracking_monitor,'snapshot_view',mock)
    c=TestClient(erp_read_service.create_app(None,None,scope))
    path='/v1/tracking-monitor'
    assert c.get(path).status_code==401
    result=c.get(path,headers=HEADER)
    assert result.status_code==200 and result.json()['items'][0]['marketplace_shop_id']=='20'
    assert 'SECRET' not in result.text and result.json()['partial']
    data['total']=2
    assert c.get(path,headers=HEADER).status_code==503
    data['total']=1
    row['shopId']='foreign'
    assert c.get(path,headers=HEADER).status_code==403
    row['shopId']='T'
    monkeypatch.setattr(erp_read_contract,'MAX_EXPORT',1)
    assert c.get(path,headers=HEADER).status_code==503


def test_erp_label_validation_and_history(mcp_env, monkeypatch):
    from base64 import b64encode
    from io import BytesIO
    import pytest
    from pypdf import PdfWriter
    from sqlalchemy.orm import Session as DB
    from seller import erp_label, order_actions
    from seller.easyboss import Denied, BrokerError
    from seller.models import User
    def pdf(w=100,h=150, pages=1, crop=False, encrypted=False):
        out=BytesIO(); writer=PdfWriter()
        for _ in range(pages):
            page=writer.add_blank_page(width=w*72/25.4,height=h*72/25.4)
            if crop: page.cropbox.upper_right=(10,10)
        if encrypted: writer.encrypt('synthetic-only')
        writer.write(out)
        return b64encode(out.getvalue()).decode()
    for bad in ('bad',b64encode(b'no pdf').decode(),pdf(210,297),pdf(pages=2),pdf(crop=True),pdf(encrypted=True)):
        with pytest.raises(BrokerError): erp_label.validate_thermal(bad)
    erp_label.validate_thermal(pdf())
    target=order_actions.ERPLabelOrder(account_id='A',store_id='A',order_id='ORDER-A',reprint=False)
    fake=Mock();fake.scalar.return_value=None
    with pytest.raises(Denied):erp_label.ensure_printable(fake,target,{'gmtPrintWaybill':'2026-12-28 01:00:00'},'P')
    mcp_env.mode['stage2a']=True
    monkeypatch.setattr(order_actions,'pdf_label',lambda *a:{'pdf_base64':pdf()})
    with DB(mcp_env.db) as db:
        actor=db.get(User,'admin')
        result=order_actions.execute(db,mcp_env.broker,actor,'label',target,channel='erp')
        assert result['seller_printed_at']
        with pytest.raises(Denied):order_actions.execute(db,mcp_env.broker,actor,'label',target,channel='erp')
        assert order_actions.execute(db,mcp_env.broker,actor,'label',target.model_copy(update={'reprint':True}),channel='erp')['seller_printed_at']


def test_options_scoped_and_read_only(bridge,monkeypatch):
    c,_,_=bridge
    monkeypatch.setattr(api,'active_source',lambda *a:'easyboss')
    plan=Mock(return_value={'order_number':'O','marketplace_shop_id':'10','package_id':'P'})
    monkeypatch.setattr(api,'run_account',plan)
    result={'package_id':'P','platform':'shopee','supported_methods':['pickUp','dropOff'],'pickup_slots':[],'default_method':'dropOff','private':'secret'}
    execute=Mock(return_value=result)
    monkeypatch.setattr(api,'execute',execute)
    url='/v1/order-options'
    response=c.post(url,json=ORDER,headers=HEADER)
    assert response.status_code==200 and response.json()['options']['supported_methods']==['pickUp','dropOff']
    assert 'private' not in response.text
    assert execute.call_args.args[3]=='options'
    result['package_id']='wrong'
    assert c.post(url,json=ORDER,headers=HEADER).status_code==409
    monkeypatch.setattr(api,'active_source',lambda *a:'shopee_open_api')
    execute.reset_mock()
    assert c.post(url,json=ORDER,headers=HEADER).status_code==409
    execute.assert_not_called()


def test_advanced_product_editor_exact_identity(bridge,monkeypatch):
    c,_,_=bridge
    monkeypatch.setattr(api,'active_source',lambda *a:'easyboss')
    monkeypatch.setattr(api,'product_target',lambda *a:ProductTarget(account_id='A',store_id='S',product_id='LOCAL',platform='shopee'))
    target={k:v for k,v in EDIT.items() if k in ('store_id','marketplace_shop_id','item_id')}
    exe=Mock(return_value={'product':{'platformItemId':'I'},'detail':{'description':'abc'}})
    monkeypatch.setattr(api,'execute_product',exe)
    result=c.post('/v1/product-editor',json={**target,'include_categories':True},headers=HEADER)
    assert result.status_code==200 and result.json()['detail']['description']=='abc'
    assert exe.call_args.args[3].include_categories is True
    exe.return_value['product']['platformItemId']='foreign'
    assert c.post('/v1/product-editor',json=target,headers=HEADER).status_code==409
    monkeypatch.setattr(api,'active_source',lambda *a:'shopee_open_api')
    assert c.post('/v1/product-editor',json=target,headers=HEADER).status_code==409


def test_advanced_attribute_preview_and_confirmation(bridge,monkeypatch):
    c,_,_=bridge
    monkeypatch.setattr(api,'active_source',lambda *a:'easyboss')
    monkeypatch.setattr(api,'product_target',lambda *a:ProductTarget(account_id='A',store_id='S',product_id='LOCAL',platform='shopee'))
    target={k:v for k,v in EDIT.items() if k in ('store_id','marketplace_shop_id','item_id')}
    dry={'product':{'platformItemId':'I'},'intent_token':'T','changes':[{'kind':'notes','before':{'attribute':'A'},'after':{'attribute':'B'}}]}
    exe=Mock(return_value=dry)
    monkeypatch.setattr(api,'execute_product',exe)
    url='/v1/product-attribute'
    body={**target,'change':{'attribute':'notes','text':'B'}}
    assert c.post(url,json={**body,'change':{**body['change'],'account_id':'OTHER'}},headers=HEADER).status_code==409
    assert c.post(url,json={**body,'change':{'attribute':'wrong'}},headers=HEADER).status_code==409
    preview=c.post(url,json=body,headers=HEADER).json()
    assert not preview['applied'] and 'intent_token' not in preview
    assert c.post(url,json={**body,'confirm':True,'expected_preview':'0'*64},headers=HEADER).status_code==409
    dry['changes']=[]
    assert c.post(url,json=body,headers=HEADER).status_code==409
    dry['changes']=[{'kind':'notes','before':{'attribute':'A'},'after':{'attribute':'B'}}]
    exe.side_effect=[dry,{'outcomes':[{'kind':'notes','status':'unknown'}]}]
    assert c.post(url,json={**body,'confirm':True,'expected_preview':preview['preview']},headers=HEADER).status_code==503
    exe.side_effect=[dry,{'outcomes':[{'kind':'notes','status':'applied'}]}]
    assert c.post(url,json={**body,'confirm':True,'expected_preview':preview['preview']},headers=HEADER).json()['applied']
    assert exe.call_args.args[3].confirm
    monkeypatch.setattr(api,'active_source',lambda *a:'shopee_open_api')
    assert c.post(url,json=body,headers=HEADER).status_code==409


def test_product_photo_confirmation_and_scope(bridge,monkeypatch):
    c,_,_=bridge
    monkeypatch.setattr(api,'active_source',lambda *a:'easyboss')
    monkeypatch.setattr(api,'product_target',lambda *a:ProductTarget(account_id='A',store_id='S',product_id='LOCAL',platform='shopee'))
    target={k:v for k,v in EDIT.items() if k in ('store_id','marketplace_shop_id','item_id')}
    body={**target,'mime_type':'image/png','image_base64':'a'*12,'confirm':True}
    exe=Mock(return_value={'image_url':'https://example.invalid/photo.png','product_changed':False})
    monkeypatch.setattr(api,'execute_product',exe)
    url='/v1/product-photo'
    assert c.post(url,json={**body,'confirm':False},headers=HEADER).status_code==422
    exe.assert_not_called()
    assert c.post(url,json=body,headers=HEADER).json()['product_changed'] is False
    exe.return_value['product_changed']=True
    assert c.post(url,json=body,headers=HEADER).status_code==503
    monkeypatch.setattr(api,'active_source',lambda *a:'shopee_open_api')
    assert c.post(url,json=body,headers=HEADER).status_code==409
