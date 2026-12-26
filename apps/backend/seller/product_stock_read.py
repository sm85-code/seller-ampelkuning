"""Verify catalog SKU quantities using the native read-only stock batch builder.

The listing can be stale even after rsyncFullItem completes. Never copy the
listing stock into a verified snapshot when the independent batch is missing.
"""
from copy import deepcopy
from seller.easyboss import BrokerError
from seller.mcp_read import request_json
from seller.mcp_catalog import product_action_binding
from seller.product_actions import number, valid_id, object_rows

BATCH_SIZE=20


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
        try:
            response=request_json(broker,cookies,method,path,{'batchType':'stock','itemList':[{'shopId':s,'platformItemId':p} for s,p in targets]})
            if response.get('result')!='success':
                raise BrokerError('stock batch rejected')
            items=object_rows(response.get('itemList'))
            if len({identity(r) for r in items})!=len(items) or any(identity(r) not in targets for r in items):
                raise BrokerError('stock batch identity mismatch')
            index={identity(r):r.get('oldValue') for r in items}
        except BrokerError:
            verified.extend(unavailable(r) for r in batch)
            continue
        for row in batch:
            old=index.get(identity(row))
            try:
                if not isinstance(old,dict):
                    raise BrokerError('missing stock batch item')
                verified.append(reconcile(row,old,platform))
            except BrokerError:
                verified.append(unavailable(row))
    return verified
