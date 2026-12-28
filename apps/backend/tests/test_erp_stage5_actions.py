from unittest.mock import Mock
from seller import erp_action_service as api
from seller import lazada_ready_ship
from seller.product_actions import ProductTarget
from test_erp_stage4_coverage import bridge, BODY, ORDER, EDIT
from test_erp_read_service import HEADER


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
