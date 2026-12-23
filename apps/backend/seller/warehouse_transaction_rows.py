"""UI-visible transfer and manual in/out line-item projections."""
def enrich_transaction(key,raw,item,secrets):
    from seller.mcp_read import project,rows,string_ids
    if key=="warehouse_transfers":
        for side in ("outStorageWarehouse","inStorageWarehouse"):
            if side in raw:
                item[side]=string_ids(project(raw[side],("warehouseId","warehouseName"),secrets),("warehouseId",))
        if "allocateStorageOrderSkuList" not in raw:
            return
        lines=[]
        for sku in rows(raw,"allocateStorageOrderSkuList"):
            line=string_ids(project(sku,("allocateStorageOrderSkuId","goodsSkuId","goodsName","goodsSkuOuterId","goodsSkuSubName","totalAllocateStorageQuantity","totalInStorageQuantity","allocatePrice"),secrets),("allocateStorageOrderSkuId","goodsSkuId"))
            if "allocateStorageOrderSkuCellList" in sku:
                cells=[]
                for cell in rows(sku,"allocateStorageOrderSkuCellList"):
                    value=project(cell,("allocateQuantity","quantity","warehouseShelfCellId","warehouseShelfCellCode","cellType"),secrets)
                    if "storageInfo" in cell:
                        value["storageInfo"]=string_ids(project(cell["storageInfo"],("warehouseShelfCellId","warehouseShelfCellCode","cellType","stockNum"),secrets),("warehouseShelfCellId",))
                    cells.append(string_ids(value,("warehouseShelfCellId",)))
                line["cells"]=cells
            lines.append(line)
        item["lines"]=lines
    elif "goodsSkuList" in raw:
        lines=[]
        for sku in rows(raw,"goodsSkuList"):
            line=project(sku,("goodsName","goodsSkuOuterId","goodsSkuSubName","outInApplyOrderPurchasePrice"),secrets)
            if "outInWarehouseStorageList" in sku:
                line["cells"]=[project(cell,("warehouseShelfCellCode","cellType","availableStockNum","quantity","isDelete"),secrets) for cell in rows(sku,"outInWarehouseStorageList")]
            lines.append(line)
        item["lines"]=lines
