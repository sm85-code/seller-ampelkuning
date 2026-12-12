"""Scoped product projections and write previews. No verified mutation binding exists."""
from types import SimpleNamespace
from pydantic import Field
from sqlalchemy.exc import OperationalError
from seller.auth import audit
from seller.crypto import SecretError
from seller.easyboss import AccountContext, BrokerError, Denied, IdentityMismatch, SessionExpired
from seller.mcp_catalog import Products
from seller.mcp_oauth import expired
from seller.mcp_read import xhr
from seller.models import EasyBossAccount, Session, StaffScope, User
from seller.policy import may_read_account, may_write_account

HINT = "product_id harus field itemId dan store_id harus field shopId dari easyboss_list_products; cocokkan shopId dengan easyboss_list_stores dan halaman pencarian."
HELD = "Kontrak mutasi harga/stok/SKU/info produk belum terverifikasi; tidak ada perubahan dikirim ke EasyBoss."

class ProductDenied(Denied):
    """Only locally authored, safe, actionable messages."""

class ProductTarget(Products):
    account_id: str = Field(min_length=1, max_length=36, pattern=r"^[A-Za-z0-9_-]+$", description="String field id dari easyboss_list_accounts.")
    store_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$", description="String field shopId dari easyboss_list_stores dan easyboss_list_products.")
    product_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$", description="String field itemId dari easyboss_list_products, bukan platformItemId.")

class PriceStock(ProductTarget):
    price: int | None = Field(None, gt=0, le=10**12, description="Harga usulan dalam rupiah; tidak dikirim ke upstream.")
    stock: int | None = Field(None, ge=0, le=10**9, description="Stok usulan; tidak dikirim ke upstream.")
    dry_run: bool = True
    confirm: bool = False

def access(db, actor, target, write):
    u = db.get(User, actor, populate_existing=True)
    a = db.get(EasyBossAccount, target.account_id, populate_existing=True)
    if not u or not a or not a.upstream_id:
        raise ProductDenied("account_id tidak tersedia; gunakan id dari easyboss_list_accounts.")
    grants = []
    if u.role == "staff":
        s = db.get(StaffScope, (actor, a.id), populate_existing=True)
        if not s or (s.store_ids is not None and target.store_id not in s.store_ids):
            raise ProductDenied("store_id di luar izin staf; gunakan shopId toko yang diizinkan.")
        grants = [SimpleNamespace(user_id=actor, account_id=a.id, permission=p)
                  for p in s.menus.get("products", [])]
    if not may_read_account(u, a, grants):
        raise ProductDenied("Izin baca produk ditolak.")
    if write and not may_write_account(u, a, grants):
        raise ProductDenied("Izin tulis produk ditolak; periksa write_enabled dan grant products/write.")
    s = db.get(Session, a.id, populate_existing=True)
    if not s or (s.expires_at and expired(s)):
        raise SessionExpired("Sesi tidak tersedia")
    result = AccountContext(a.id, a.login_email, a.upstream_id), s.cookie_ciphertext
    db.rollback()
    return result

def execute_product(db, broker, user, target, write=False):
    actor = user.id
    aid = target.account_id if db.get(EasyBossAccount, target.account_id) else None
    operation = "product_price_stock" if write else "product_detail"
    outcome = "denied"
    try:
        access(db, actor, target, write)
        if write:
            if target.price is None and target.stock is None:
                raise ProductDenied("Isi price atau stock.")
            if not target.dry_run:
                if not target.confirm:
                    raise ProductDenied("confirm=true wajib untuk eksekusi.")
                raise ProductDenied(HELD)
        audit(db, actor, operation, "started", account=aid)
        db.commit()
        with broker._locked(target.account_id):
            context, ciphertext = access(db, actor, target, write)
            cookies = broker._box.open(ciphertext, purpose="cookie", account_id=target.account_id)
            broker._identity(context, cookies, "cookie")
            stores = xhr(broker, cookies, "stores", {"platform":target.platform})
            if not stores["complete"] or not any(s.get("shopId") is not None and str(s["shopId"]) == target.store_id for s in stores["stores"]):
                raise ProductDenied("store_id tidak ditemukan pada platform/akun ini; gunakan shopId dari easyboss_list_stores.")
            args = target.model_dump(include={"platform","status","keyword","page","page_size"})
            data = xhr(broker, cookies, "products_"+target.platform, args, [target.store_id])
            matches = [p for p in data["products"] if p.get("itemId") is not None and p.get("shopId") is not None and str(p["itemId"]) == target.product_id and str(p["shopId"]) == target.store_id]
            if len(matches) != 1:
                raise ProductDenied(HINT)
            if access(db, actor, target, write) != (context, ciphertext):
                raise ProductDenied("Sesi berubah; ulangi pembacaan.")
            result = {"product":matches[0], "detail_level":"list_projection", "sku_available":False,
                      "mutation_available":False, "limitation":HELD}
            if write:
                result.update(dry_run=True, applied=False, proposed={"price":target.price,"stock":target.stock})
            outcome = "ok"
            return result
    except (IdentityMismatch, SecretError):
        db.rollback()
        a = db.get(EasyBossAccount, aid, with_for_update=True)
        a.state = "quarantined"
        a.cookie_ciphertext = None
        s = db.get(Session, aid)
        if s:
            db.delete(s)
        raise ProductDenied("Identitas akun tidak cocok.") from None
    except Denied:
        raise
    except OperationalError:
        db.rollback()
        outcome = "failed"
        raise BrokerError("Database sedang sibuk") from None
    except BrokerError:
        outcome = "failed"
        raise
    finally:
        audit(db, actor, operation, outcome, account=aid)
        db.commit()
