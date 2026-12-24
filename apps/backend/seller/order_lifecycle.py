"""Marketplace booking evidence must not be overridden by stale EasyBoss workflow."""
def shopee_booked(item):
    tracking=item.get("logisticsNo")
    return (item.get("platform")=="shopee"
            and item.get("platformOrderStatus")=="PROCESSED"
            and item.get("platformPackageStatus")=="LOGISTICS_REQUEST_CREATED"
            and isinstance(tracking,str) and bool(tracking.strip()))

def raw_shopee_booked(row,info):
    return shopee_booked({**info,"platformPackageStatus":row.get("platformPackageStatus"),
                          "logisticsNo":row.get("logisticsNo")})
