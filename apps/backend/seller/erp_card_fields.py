"""Bounded ERP display-only attributes; no buyer data or arbitrary media origins."""
import re
from urllib.parse import urlsplit, parse_qsl
from seller.mcp_read import safe_value

SHOPEE = {"cf.shopee.co.id"}
TIKTOK = {"p16-oec-va.ibyteimg.com", "p16-oec-sg.ibyteimg.com", "p19-oec-sg.ibyteimg.com"}
LAZADA = {"id-live.slatic.net", "filebroker-cdn.lazada.co.id", "sg-test-11.slatic.net",
          "id-test-11.slatic.net", "sg-live-01.slatic.net"}
IMAGE_HOSTS = {"shopee":SHOPEE,"tiktok":TIKTOK,"lazada":LAZADA}
TIKTOK_QUERY = {"dr","from","idc","ps","shcp","shp","t"}


def photo(value, platform, secrets=()):
    """Only observed product CDNs and known non-authentication image query fields."""
    value=safe_value(value,secrets,2048)
    if not isinstance(value,str) or any(c.isspace() or ord(c)<32 for c in value):
        return None
    try:
        u=urlsplit(value)
        if (u.scheme!="https" or u.netloc not in IMAGE_HOSTS.get(platform,set())
                or not u.path.startswith("/") or u.path=="/" or u.fragment
                or any(c in u.path for c in ("\\","..","%","@"))):
            return None
        if platform=="shopee" and not u.path.startswith("/file/"):
            return None
        if u.query:
            if platform!="tiktok":
                return None
            pairs=parse_qsl(u.query,strict_parsing=True,max_num_fields=7)
            if (len(pairs)!=len(TIKTOK_QUERY) or {k for k,v in pairs}!=TIKTOK_QUERY
                    or not all(re.fullmatch(r"[a-zA-Z0-9_.-]{1,20}",v) for k,v in pairs)):
                return None
        return value
    except ValueError:
        return None


def card_lines(row, platform):
    # Already projected by Seller's display_data.enrich_order. Validate shape
    # again at the cross-application boundary; missing fields stay unknown.
    from seller.erp_read_contract import identity, qty, amount, ContractError
    values=row.get("items")
    if not isinstance(values,list) or not 1<=len(values)<=100:
        return None
    lines=[]; seen=set()
    try:
        for v in values:
            if not isinstance(v,dict):
                return None
            line=identity(v.get("opOrderItemId"))
            if line in seen:
                return None
            seen.add(line)
            count=qty(v.get("quantity"))
            if count==0 or (v.get("itemQuantity") is not None and qty(v["itemQuantity"])!=count):
                return None
            title=safe_value(v.get("title"),())
            if not isinstance(title,str) or not title.strip():
                return None
            lines.append({"line_id":line,"item_id":identity(v.get("platformItemId")),
                          "model_id":identity(v["platformSkuId"]) if v.get("platformSkuId") not in (None,"") else None,
                          "title":title,"variant":safe_value(v.get("skuSubName"),()),
                          "sku":safe_value(v.get("platformOuterSkuId"),()),"quantity":count,
                          "discounted_unit_price":amount(v.get("discountedPrice")),
                          "image_url":photo(v.get("picUrl"),platform)})
        if row.get("itemQuantity") is not None and sum(x["quantity"] for x in lines)!=qty(row["itemQuantity"]):
            return None
    except ContractError:
        return None
    return lines
