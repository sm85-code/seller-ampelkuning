"""Client of ERP's single durable provider fence, separate from read service.

No policy is inferred from a shop name, and no network error triggers fallback.
The configured account/store binding is deployment-owned. Uncertain dispatches
leave the shared lease unresolved, including process crash or release failure.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import httpx

from seller.easyboss import Denied, BrokerError

ENV = "SELLER_ERP_FENCE_CONFIG_FILE"
ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def config():
    path = os.getenv(ENV)
    if not path:
        return None
    try:
        with Path(path).open(encoding="utf-8") as stream:
            raw = stream.read(65537)
        data = json.loads(raw)
        if (len(raw) > 65536 or set(data) != {"origin", "credential", "account_id", "stores"}
                or not ID.fullmatch(data["account_id"]) or not re.fullmatch(r"[0-9a-f]{64}", data["credential"])
                or not isinstance(data["stores"], list) or not data["stores"]
                or any(not ID.fullmatch(s) for s in data["stores"])
                or len(data["stores"]) != len(set(data["stores"]))):
            raise ValueError()
        url = urlsplit(data["origin"])
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or url.query or url.fragment or url.path.rstrip("/") != "/api/marketplace-erp/marketplace-unified/internal-fence"):
            raise ValueError()
        return data
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise Denied("Konfigurasi Pengunci ERP Tidak Valid") from None


def managed(account_id, store_id):
    c = config()
    return c if c and c["account_id"] == account_id and str(store_id) in c["stores"] else None


def automatic_owner(account_id, store_id):
    cfg=managed(account_id,store_id)
    if cfg is None:
        return "seller"
    value=call(cfg,"status",{"account_id":account_id,"store_id":str(store_id),"operation":"status"})
    if value.get("state")!="active" or value.get("source")!="easyboss":
        raise Denied("Sumber EasyBoss Tidak Aktif")
    owner=value.get("automatic_order_owner","erp")
    if owner not in ("erp","seller"):
        raise Denied("Kepemilikan Proses Otomatis Belum Terverifikasi")
    return owner


def active_source(account_id, store_id):
    cfg = managed(account_id, store_id)
    if cfg is None:
        return "easyboss"
    body = {"account_id":account_id,"store_id":str(store_id),"operation":"status"}
    value=call(cfg,"status",body)
    if value.get("state")!="active" or value.get("source") not in ("easyboss","shopee_open_api"):
        raise Denied("Sumber Operasional Tidak Aktif")
    return value["source"]


def call(cfg, path, body):
    try:
        with httpx.Client(timeout=12, follow_redirects=False, trust_env=False) as client:
            result = client.post(cfg["origin"].rstrip("/") + "/" + path, json=body,
                                 headers={"Authorization": "Bearer " + cfg["credential"], "Accept": "application/json"})
            if result.status_code in (401, 403, 409):
                raise Denied("Pengunci ERP Menolak Tindakan")
            if result.status_code != 200 or "application/json" not in result.headers.get("content-type", ""):
                raise BrokerError("Pengunci ERP Tidak Tersedia")
            value = result.json()
            if not isinstance(value, dict):
                raise ValueError()
            return value
    except (httpx.HTTPError, ValueError):
        raise BrokerError("Pengunci ERP Tidak Tersedia") from None


@contextmanager
def lease(account_id, store_id, operation):
    cfg = managed(account_id, store_id)
    if cfg is None:
        yield None
        return
    body = {"account_id": account_id, "store_id": str(store_id), "operation": operation}
    result = call(cfg, "acquire", body)
    lease_id = result.get("lease_id")
    if result.get("source") != "easyboss" or not isinstance(lease_id, str) or not re.fullmatch(r"[0-9a-f-]{36}", lease_id):
        raise BrokerError("Respons Pengunci ERP Tidak Valid")
    state = {"verified": False}
    try:
        yield state
    finally:
        outcome = "released" if state["verified"] else "unknown"
        result = call(cfg, "finish", {**body, "lease_id": lease_id, "outcome": outcome})
        if result.get("outcome") != outcome:
            raise BrokerError("Hasil Pengunci ERP Belum Terverifikasi")


def fenced_call(account_id, store_id, operation, authorize, execute, verified):
    if managed(account_id, store_id) is None:
        return execute()
    # Do not allow a caller without existing Seller permission to acquire a lease.
    authorize()
    with lease(account_id, store_id, operation) as state:
        result = execute()
        if state is not None:
            state["verified"] = verified(result) is True
        return result
