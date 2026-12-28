"""Verify catalog SKU quantities using the native read-only stock batch builder.

The listing can be stale even after rsyncFullItem completes. Never copy the
listing stock into a verified snapshot when the independent batch is missing.
"""
from copy import deepcopy
from time import sleep
from seller.easyboss import BrokerError, RateLimited, SessionExpired
from seller.mcp_read import request_json
from seller.mcp_catalog import product_action_binding
from seller.product_actions import number, valid_id, object_rows, pause

BATCH_SIZE=20
VERIFIED_STOCK_SOURCES=('EasyBoss stock batch','EasyBoss product detail')


def unavailable(row):
    row=deepcopy(row)
    row.update(stock=None,minSkuStock=None,maxSkuStock=None,stock_source='unverified')
    for sku in row.get('skus') or []:
        sku['stock']=None
    return row


def identity(row):
    return str(row.get('shopId')),str(row.get('platformItemId'))


def reconcile(row, old, platform):
    row=deepcopy(row)
    count=number(row.get('skuCount'))
    values=object_rows(old.get('skuList' if platform=='tiktok' else 'skus'))
    # Shopee represents non-variant products with skuCount=0 and a single
    # native model ID 0. Require this exact shape, not an empty response.
    if platform=='shopee' and count==0 and row.get('skus') in (None,[]):
        if len(values)!=1 or str(values[0].get('skuId'))!='0':
            raise BrokerError('ambiguous non-variant stock')
        stock=number(values[0].get('stock'))
        row.update(stock=stock,minSkuStock=stock,maxSkuStock=stock,stock_source='EasyBoss stock batch')
        return row
    skus=object_rows(row.get('skus'))
    if count!=len(skus):
        raise BrokerError('incomplete listing SKU identities')
    if platform=='shopee':
        variants=[s for s in values if s.get('isItem') not in (1,'1')]
        values=variants or values
    if len(values)!=len(skus):
        raise BrokerError('incomplete stock batch')
    seen=set()
    for v in values:
        sid=str(v.get('skuId'))
        matches=[i for i,s in enumerate(skus) if valid_id(s.get('platformSkuId')) and valid_id(s.get('itemSkuId')) and sid in (str(s['platformSkuId']),str(s['itemSkuId']))]
        if not matches and len(skus)==1 and platform=='shopee' and sid==str(row['platformItemId']) and v.get('isItem') in (1,'1'):
            matches=[0]
        if len(matches)!=1 or matches[0] in seen:
            raise BrokerError('ambiguous stock batch SKU')
        seen.add(matches[0])
        skus[matches[0]]['stock']=number(v.get('stock'))
    quantities=[s['stock'] for s in skus]
    row.update(stock=sum(quantities),minSkuStock=min(quantities),maxSkuStock=max(quantities),stock_source='EasyBoss stock batch')
    return row


def lazada_detail_stock(broker,cookies,row):
    """Fallback for an identified batch item with null or omitted stock; require exact shop/item/SKU identities."""
    sid,pid=identity(row)
    method,path=product_action_binding('lazada','detail')
    pause('lazada')
    response=request_json(broker,cookies,method,path,{'shopId':sid,'platformItemId':pid})
    detail=response.get('itemDetail')
    if (response.get('result')!='success' or not isinstance(detail,dict)
            or str(detail.get('shopId'))!=sid or str(detail.get('platformItemId'))!=pid
            or not isinstance(detail.get('skuMap'),dict)):
        raise BrokerError('unverified product detail')
    models=object_rows(list(detail['skuMap'].values()))
    skus=object_rows(row.get('skus'))
    expected=[str(s.get('platformSkuId')) for s in skus]
    actual=[str(s.get('platformSkuId')) for s in models]
    if (not all(valid_id(s.get('platformSkuId')) for s in skus+models)
            or len(set(expected))!=len(expected) or len(actual)!=len(set(actual))
            or set(actual)!=set(expected)):
        raise BrokerError('unverified detail SKU identities')
    verified=reconcile(row,{'skus':[{'skuId':s['platformSkuId'],'stock':s.get('stock')} for s in models]},'lazada')
    verified['stock_source']='EasyBoss product detail'
    return verified


def verify_stocks(broker,cookies,platform,rows):
    """Only the exact previously verified listing page; failures are explicit."""
    verified=[]
    method,path=product_action_binding(platform,'build')
    for offset in range(0,len(rows),BATCH_SIZE):
        batch=rows[offset:offset+BATCH_SIZE]
        targets=[identity(r) for r in batch]
        if len(set(targets))!=len(targets) or any(not valid_id(r.get('shopId')) or not valid_id(r.get('platformItemId')) for r in batch):
            verified.extend(unavailable(r) for r in batch)
            continue
        fields={'batchType':'stock','itemList':[{'shopId':s,'platformItemId':p} for s,p in targets]}
        try:
            try:
                response=request_json(broker,cookies,method,path,fields)
            except (RateLimited, SessionExpired):
                raise
            except BrokerError:
                # Read-only, exact same batch: retry transient transport once.
                sleep(1)
                response=request_json(broker,cookies,method,path,fields)
            if response.get('result')!='success':
                raise BrokerError('stock batch rejected')
            items=object_rows(response.get('itemList'))
            if len({identity(r) for r in items})!=len(items) or any(identity(r) not in targets for r in items):
                raise BrokerError('stock batch identity mismatch')
            index={identity(r):r for r in items}
        except (RateLimited, SessionExpired):
            raise
        except BrokerError:
            verified.extend(unavailable(r) for r in batch)
            continue
        for row in batch:
            item=index.get(identity(row),{})
            old=item.get('oldValue')
            try:
                if platform=='lazada' and item and old is None:
                    verified.append(lazada_detail_stock(broker,cookies,row))
                    continue
                if not isinstance(old,dict):
                    raise BrokerError('missing stock batch item')
                verified.append(reconcile(row,old,platform))
            except (RateLimited, SessionExpired):
                raise
            except BrokerError:
                verified.append(unavailable(row))
    return verified
