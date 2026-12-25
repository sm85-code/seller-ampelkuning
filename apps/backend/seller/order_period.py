"""Seller-only date-filtered order reads using the verified native order form.
Dates refer to the order date in WIB, not shipping or settlement dates.
"""
from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo
from seller.easyboss import BrokerError, Denied
from seller.mcp_catalog import resolve, payload
from seller.mcp_read import request_json, output
from seller.operational_orders import ACTIVE_TABS, collect_shopee_active, active_page

Period = Literal["all", "today", "last7", "last30", "month", "custom"]
WIB = ZoneInfo("Asia/Jakarta")


def period_range(period, date_from, date_to, *, today=None):
    if period in ("all", "custom"):
        if period == "all" and date_from is None and date_to is None:
            return None
        start, end = date_from, date_to
    else:
        if date_from is not None or date_to is not None:
            raise Denied("Gunakan Rentang Kustom untuk menentukan tanggal.")
        end = today or datetime.now(WIB).date()
        start = {
            "today": end,
            "last7": end - timedelta(days=6),
            "last30": end - timedelta(days=29),
            "month": end.replace(day=1),
        }[period]
    if start is None or end is None or start > end or end == date.max:
        raise Denied("Isi Dari Tanggal dan Sampai Tanggal dengan rentang yang valid.")
    return start, end


def native_bounds(start, end):
    # Native EasyBoss wall-clock order timestamps are UTC+8. The UI uses WIB.
    return datetime.combine(start, time(1)), datetime.combine(end, time(1)) + timedelta(days=1)


def native_page(broker, cookies, query, start, end, shop_ids, order_number=""):
    binding, args = resolve("orders", query)
    bounds = native_bounds(start, end) if start is not None else None
    fields = {
        **payload("orders", args, ()),
        **({"gmtOrderStartFrom": bounds[0].isoformat(" ", timespec="seconds"),
            "gmtOrderStartTo": (bounds[1] - timedelta(seconds=1)).isoformat(" ", timespec="seconds")} if bounds else {}),
        **({"platformOrderSns": order_number, "platformOrderSnsRp": "eq"} if order_number else {}),
        **({"shopIds": shop_ids} if shop_ids is not None else {}),
    }
    raw = request_json(broker, cookies, binding.method, binding.path, fields)
    if raw.get("result") not in (True, "success"):
        raise BrokerError("Filter tanggal pesanan ditolak EasyBoss")
    result = output("orders", raw, args, [c["value"] for c in cookies])
    total = result["total"]
    if type(total) is not int or total < 0 or len(result["orders"]) != min(args.page_size, max(0, total - (args.page - 1) * args.page_size)):
        raise BrokerError("Pagination pesanan terfilter belum terverifikasi")
    for row in result["orders"]:
        if bounds:
            try:
                stamp = datetime.strptime(row.get("gmtOrderStart"), "%Y-%m-%d %H:%M:%S")
            except (TypeError, ValueError):
                raise BrokerError("Tanggal pesanan belum terverifikasi") from None
            if not bounds[0] <= stamp < bounds[1]:
                raise BrokerError("Data pesanan di luar filter tanggal")
        if (args.platform and row.get("platform") != args.platform) or (shop_ids is not None and str(row["shopId"]) not in shop_ids) or (order_number and row.get("platformOrderSn") != order_number):
            raise BrokerError("Data pesanan di luar filter tanggal, marketplace atau toko")
    return result


def read_period(broker, cookies, arguments):
    query = arguments["query"]
    start, end = arguments["range"]
    shop_ids = arguments["shop_ids"]

    def page(q):
        return native_page(broker, cookies, q, start, end, shop_ids)

    if query["platform"] == "shopee" and query["tab"] in ACTIVE_TABS:
        result = active_page(collect_shopee_active(page), query["tab"], query["page"], query["page_size"])
    else:
        result = page(query)
    return {**result, "source": "period_live", "date_from": start.isoformat(), "date_to": end.isoformat(), "scoped_total": shop_ids is not None}
