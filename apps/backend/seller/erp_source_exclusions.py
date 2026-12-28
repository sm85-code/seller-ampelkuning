"""Deployment-scoped stop list for Stage 4 cutover rehearsal.

No account is affected unless a trusted deployment explicitly supplies a file.
This is not a distributed lease: drain all writers before changing the file.
Do not activate it in production until ERP and legacy writers are fenced.
"""
import json
import os
import re
from pathlib import Path

from seller.easyboss import BrokerError, Denied

ENV = "SELLER_ERP_OPERATIONAL_EXCLUSIONS_FILE"
ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def excluded(account_id):
    path = os.getenv(ENV)
    if not path:
        return frozenset()
    try:
        with Path(path).open(encoding="utf-8") as stream:
            raw = stream.read(65537)
        data = json.loads(raw)
        if len(raw) > 65536 or not isinstance(data, dict):
            raise ValueError()
        for aid, ids in data.items():
            if not isinstance(aid, str) or not ID.fullmatch(aid) or not isinstance(ids, list):
                raise ValueError()
            if any(not isinstance(sid, str) or not ID.fullmatch(sid) for sid in ids):
                raise ValueError()
            if len(ids) != len(set(ids)):
                raise ValueError()
        return frozenset(data.get(account_id, []))
    except (OSError, ValueError, TypeError):
        raise Denied("Konfigurasi Isolasi Sumber Tidak Valid") from None


def require_store(account_id, store_id):
    if str(store_id) in excluded(account_id):
        raise Denied("Toko Menggunakan Shopee Open API")


def require_account_order_pull(account_id):
    if excluded(account_id):
        # The verified range endpoint accepts no store selector.
        raise Denied("Sinkronisasi Pesanan Seluruh Akun Tidak Aman untuk Sumber Campuran")


def allowed_shopee_ids(db, account_id):
    from seller.models import VerifiedStoreDirectory
    directory = db.get(VerifiedStoreDirectory, (account_id, "shopee"), populate_existing=True)
    if directory is None or not isinstance(directory.store_ids, list):
        raise BrokerError("Daftar Toko Shopee Belum Terverifikasi")
    ids = set(directory.store_ids)
    stopped = excluded(account_id)
    if not stopped <= ids:
        raise BrokerError("Pemetaan Isolasi Toko Belum Terverifikasi")
    return sorted(ids - stopped)


def scoped_order_page(broker, cookies, query, ids, *, key="orders"):
    """Use the existing native order form shopIds field, reject ignored filters."""
    from seller.mcp_catalog import resolve, payload
    from seller.mcp_read import request_json, output, page_info
    binding, args = resolve(key, query)
    if args.platform != "shopee":
        raise Denied("Isolasi Hanya untuk Shopee")
    if not ids:
        return {"orders": [], "total": 0, **page_info(0, args)}
    result = request_json(broker, cookies, binding.method, binding.path,
                          {**payload(key, args), "shopIds": ids})
    if result.get("result") not in (True, "success"):
        raise BrokerError("Filter Toko Pesanan Ditolak")
    data = output(key, result, args, [c["value"] for c in cookies])
    total = data["total"]
    if (type(total) is not int or total < 0
            or len(data["orders"]) != min(args.page_size, max(0, total - (args.page - 1) * args.page_size))
            or any(r.get("platform") != "shopee" or str(r.get("shopId")) not in ids for r in data["orders"])):
        raise BrokerError("Cakupan Pesanan Toko Belum Terverifikasi")
    return data
