"""Validate A6 without cropping, and require explicit ERP reprint consent."""
from base64 import b64decode
from io import BytesIO
from math import isfinite

from pypdf import PdfReader
from sqlalchemy import select
from seller.easyboss import Denied, BrokerError
from seller.models import OrderLabelPrint
from seller.order_label_history import native_stamp


def ensure_printable(db, target, row, package_id):
    if target.reprint:
        return
    m = OrderLabelPrint
    if native_stamp(row.get("gmtPrintWaybill")) or db.scalar(select(m.id).where(
            m.account_id == target.account_id, m.store_id == target.store_id,
            m.order_id == target.order_id, m.package_id == package_id).limit(1)):
        raise Denied("Resi sudah dicetak; konfirmasi cetak ulang")


def validate_thermal(encoded):
    try:
        pdf = b64decode(encoded, validate=True)
        if len(pdf) > 5_000_000 or not pdf.startswith(b"%PDF-"):
            raise ValueError()
        reader = PdfReader(BytesIO(pdf), strict=True)
        if reader.is_encrypted or len(reader.pages) != 1:
            raise ValueError()
        page = reader.pages[0]
        if page.rotation not in (0, 90, 180, 270) or page.user_unit != 1 or tuple(page.cropbox) != tuple(page.mediabox):
            raise ValueError()
        w, h = sorted((float(page.mediabox.width)*25.4/72, float(page.mediabox.height)*25.4/72))
        if not all(isfinite(n) for n in (w,h)) or not any(abs(w-a)<=1 and abs(h-b)<=1 for a,b in ((100,150),(105,148))):
            raise ValueError()
    except Exception:
        raise BrokerError("Dokumen bukan resi A6 satu paket terverifikasi") from None
