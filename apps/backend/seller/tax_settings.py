"""Guarded OTHER-group tax settings from the native TaxSettingIndex form.

Identifiers stay inside the transport; never return tax numbers in tools or
persist them in audit details or confirmation payloads. The save endpoint
receives the complete list, so fail closed on unrecognized groups or entries.
"""
import re
from seller.easyboss import BrokerError, Denied
from seller.mcp_read import request_json, safe_value
from seller.price_move_actions import digest
from seller.product_lifecycle import shop

READ = "easyboss_native_tax_setting_detail"
TOOL = "easyboss_native_update_tax_setting"
ACTION = "tax_setting_update"
ROOT = "/api/logistics/tax_setting/"
KEYS = {"shopId", "country", "taxType", "taxNumber"}


def configuration(broker, cookies):
    raw = request_json(broker, cookies, "GET", ROOT+"getShopTaxSetting", None)
    if raw.get("result") not in ("success", True) or raw.get("errors"):
        raise BrokerError("Pengaturan pajak belum terverifikasi")
    groups, choices = raw.get("settingGroupList"), raw.get("countryOptions")
    if (not isinstance(groups, list) or len(groups) != 1 or
        not isinstance(groups[0], dict) or groups[0].get("key") != "OTHER" or
        not isinstance(choices, list) or not 1 <= len(choices) <= 1000):
        raise BrokerError("Hanya grup pajak OTHER yang telah diverifikasi; grup lain tidak diubah")
    countries = set()
    for choice in choices:
        if (not isinstance(choice, dict) or not isinstance(choice.get("value"), str) or
            not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", choice["value"]) or choice["value"] in countries):
            raise BrokerError("Opsi negara pajak berubah")
        countries.add(choice["value"])
    mapping = groups[0].get("shopSettingMap")
    if mapping == []:
        mapping = {}
    if not isinstance(mapping, dict) or len(mapping) > 1000:
        raise BrokerError("Daftar pajak tidak lengkap")
    secrets = [c["value"] for c in cookies]
    result = {}
    for key, row in mapping.items():
        if (not isinstance(key, str) or not isinstance(row, dict) or set(row) != KEYS or
            type(row["shopId"]) not in (str, int) or str(row["shopId"]) != key or
            not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", key) or
            not isinstance(row["country"], str) or row["country"] not in countries or
            row["taxType"] != "OTHER" or not isinstance(row["taxNumber"], str) or
            not row["taxNumber"].strip() or safe_value(row["taxNumber"], secrets, 100) != row["taxNumber"]):
            raise BrokerError("Skema detail pajak berubah; penyimpanan seluruh daftar tidak aman")
        result[key] = {**row, "shopId": key}
    return result, countries


def public_detail(rows, store_id):
    row = rows.get(store_id)
    return {"store_id": store_id, "group": "OTHER", "configured": row is not None,
            "country": row["country"] if row else None, "tax_type": row["taxType"] if row else None,
            "tax_identifiers_omitted": True}


def detail(broker, cookies, args):
    shop(broker, cookies, args)
    rows, _ = configuration(broker, cookies)
    return public_detail(rows, args.store_id)


def plan(broker, cookies, args):
    if not args.acknowledge_tax_setting:
        raise Denied("Persetujuan dampak pengaturan pajak wajib")
    shop(broker, cookies, args)
    rows, countries = configuration(broker, cookies)
    number = args.tax_number.get_secret_value()
    if (args.country not in countries or not number.strip() or number != number.strip() or
        any(ord(c) < 32 or ord(c) == 127 for c in number) or
        safe_value(number, [c["value"] for c in cookies], 100) != number):
        raise Denied("Negara atau format nomor pajak tidak valid")
    old = public_detail(rows, args.store_id)
    before = digest(rows)
    updated = {"shopId": args.store_id, "country": args.country, "taxType": "OTHER", "taxNumber": number}
    if rows.get(args.store_id) == updated or (args.store_id not in rows and len(rows) >= 1000):
        raise Denied("Tidak ada perubahan atau batas konfigurasi tercapai")
    rows[args.store_id] = updated
    fields = {"shopTaxSettingList": [rows[k] for k in sorted(rows)]}
    return ROOT+"saveShopTaxSetting", fields, {"before": old, "country": args.country,
        "other_settings_preserved": len(rows)-1, "tax_identifiers_omitted": True,
        "_private_snapshot": before}


def verify(broker, cookies, fields, args):
    actual, _ = configuration(broker, cookies)
    expected = {r["shopId"]: r for r in fields["shopTaxSettingList"]}
    if actual != expected:
        raise BrokerError("Readback konfigurasi pajak berbeda; jangan ulangi sebelum memeriksa native")
    return {"completion_verified": True, "setting": public_detail(actual, args.store_id)}
