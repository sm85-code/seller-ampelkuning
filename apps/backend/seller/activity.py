"""Role-scoped dashboard history; never return raw requests or write tokens."""
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, or_, and_, func, case, literal, union_all
from sqlalchemy.orm import Session as DB
from seller.auth import current, db_dep, clean_detail, fail
from seller.store_directory import visible_history
from seller.service import allowed as service_allowed, user_allowed
from seller.models import AuditLog, User, EasyBossAccount, StaffScope, OrderWriteIntent, ProductWriteIntent

router = APIRouter(prefix="/api/activity")
WIB = timezone(timedelta(hours=7))
OPERATIONS = {
    "order_arrange": ("Proses & atur pengiriman pesanan", "tulis"),
    "order_ready_ship": ("Konfirmasi Siap Kirim Lazada", "tulis"),
    "order_ready_ship_dry_run": ("Pratinjau Siap Kirim Lazada", "pratinjau"),
    "order_arrange_reconciled": ("Verifikasi pengiriman yang sudah diproses", "tulis"),
    "order_arrange_retry_released": ("Lepas pengunci pengiriman setelah verifikasi", "tulis"),
    "product_notes": ("Ubah deskripsi produk", "tulis"),
    "product_weight": ("Ubah berat produk", "tulis"),
    "product_dims": ("Ubah dimensi produk", "tulis"),
    "product_parent_sku": ("Ubah SKU induk", "tulis"),
    "product_cod": ("Ubah COD produk", "tulis"),
    "product_preorder": ("Ubah preorder produk", "tulis"),
    "easyboss_product_update_attribute": ("Ubah atribut produk", "tulis"),
    "product_sku_code": ("Ubah kode SKU varian", "tulis"),
    "product_logistics": ("Ubah layanan logistik produk", "tulis"),
    "product_category": ("Ubah kategori, atribut atau merek produk", "tulis"),
    "product_gallery": ("Ubah foto galeri produk", "tulis"),
    "product_sku_image": ("Ubah foto varian Shopee", "tulis"),
    "product_photo_upload": ("Unggah foto ke marketplace", "tulis"),
    "product_brand": ("Ubah merek produk", "tulis"),
    "product_title": ("Ubah nama produk", "tulis"),
    "easyboss_product_update_title": ("Ubah nama produk", "tulis"),
    "product_price": ("Ubah harga produk", "tulis"),
    "product_stock": ("Ubah stok produk", "tulis"),
    "product_price_stock": ("Ubah harga atau stok produk", "tulis"),
    "easyboss_native_delete_supplier": ("Hapus pemasok", "tulis"),
    "easyboss_native_shopee_shop_health": ("Lihat kesehatan toko Shopee", "baca"),
    "easyboss_native_shopee_shop_health_sync_status": ("Status sinkronisasi kesehatan toko Shopee", "baca"),
    "easyboss_native_warehouse_transaction_detail": ("Detail transaksi gudang", "baca"),
    "easyboss_native_delete_transfer": ("Hapus transfer gudang", "tulis"),
    "easyboss_native_transfer_stock_out": ("Proses stok keluar transfer", "tulis"),
    "easyboss_native_delete_stock_in": ("Hapus pengajuan stok masuk", "tulis"),
    "easyboss_native_execute_stock_in": ("Proses stok masuk", "tulis"),
    "easyboss_native_delete_stock_out": ("Hapus pengajuan stok keluar", "tulis"),
    "easyboss_native_execute_stock_out": ("Proses stok keluar", "tulis"),
    "easyboss_native_packaging_log": ("Log kemasan EasyBoss", "baca"),
    "easyboss_native_batch_log": ("Log batch EasyBoss", "baca"),
    "easyboss_native_stocktake_detail": ("Detail stock opname EasyBoss", "baca"),
    "easyboss_native_adjust_batch_stock": ("Penyesuaian stok batch", "tulis"),
    "easyboss_native_start_stocktake": ("Mulai stock opname", "tulis"),
    "easyboss_native_delete_stocktake": ("Hapus stock opname", "tulis"),
    "easyboss_native_add_packaging": ("Tambah kemasan EasyBoss", "tulis"),
    "easyboss_native_edit_packaging": ("Edit kemasan EasyBoss", "tulis"),
    "easyboss_native_set_packaging_stock": ("Tetapkan stok kemasan EasyBoss", "tulis"),
    "easyboss_native_delete_packaging": ("Hapus kemasan EasyBoss", "tulis"),
    "easyboss_native_collect_item_detail": ("Detail item Collect Box", "baca"),
    "easyboss_native_delete_collect_item": ("Hapus item Collect Box", "tulis"),
    "easyboss_native_claim_collect_item": ("Klaim item Collect Box", "tulis"),
    "easyboss_native_sync_orders": ("Sinkron pesanan asli EasyBoss", "tulis"),
    "easyboss_native_sync_products": ("Sinkron produk asli EasyBoss", "tulis"),
    "easyboss_native_reactivate_tracking": ("Aktifkan ulang pelacakan EasyBoss", "tulis"),
    "easyboss_native_retry_tracking": ("Mencari ulang pelacakan EasyBoss", "tulis"),
    "easyboss_native_order_sync_status": ("Status sinkron pesanan EasyBoss", "baca"),
    "easyboss_native_product_sync_status": ("Status sinkron produk EasyBoss", "baca"),
    "easyboss_order_arrange_shipment": ("Proses pengiriman pesanan", "tulis"),
    "easyboss_product_update_price_stock": ("Ubah harga atau stok produk", "tulis"),
    "order_arrange_dry_run": ("Pratinjau pengiriman pesanan", "pratinjau"),
    "order_options": ("Lihat opsi pengiriman", "baca"),
    "order_label": ("Ambil resi", "baca"),
    "product_detail": ("Lihat detail produk", "baca"),
    "staff_create": ("Buat akun staf", "staf"),
    "staff_update": ("Ubah akses staf", "staf"),
    "staff_delete": ("Hapus akun staf", "staf"),
    "staff_reset": ("Reset password staf", "staf"),
    "staff_change_password": ("Ubah password staf", "staf"),
    "admin_user_update": ("Ubah status pengguna", "staf"),
    "account_request": ("Ajukan akun EasyBoss", "akun"),
    "account_update": ("Ubah akun EasyBoss", "akun"),
    "request_approve": ("Setujui permintaan akun", "akun"),
    "request_reject": ("Tolak permintaan akun", "akun"),
    "sync_enqueue": ("Antrekan sinkronisasi Seller", "akun"),
    "sync_tracking_monitor": ("Antrekan sinkronisasi pelacakan", "akun"),
    "dashboard_tracking_detail": ("Lihat jalur logistik", "baca"),
    "service_config_update": ("Ubah konfigurasi trial", "akun"),
    "service_plan_update": ("Ubah paket layanan", "akun"),
    "billing_config_update": ("Ubah petunjuk pembayaran", "akun"),
    "billing_rate_update": ("Ubah tarif paket", "akun"),
    "billing_invoice_create": ("Buat tagihan pelanggan", "akun"),
    "billing_payment_update": ("Verifikasi pembayaran manual", "akun"),
    "billing_service_apply": ("Terapkan tagihan ke layanan", "akun"),
    "customer_service_update": ("Ubah layanan pelanggan", "akun"),
    "dashboard_login": ("Masuk ke dashboard", "akses"),
    "mcp_consent": ("Izinkan ChatGPT (OAuth)", "akses"),
    "dashboard_overview": ("Lihat beranda", "baca"),
    "dashboard_stores": ("Lihat toko", "baca"),
    "dashboard_orders": ("Lihat pesanan", "baca"),
    "dashboard_order_detail": ("Lihat detail pesanan", "baca"),
    "dashboard_reports": ("Lihat laporan", "baca"),
    "dashboard_status": ("Periksa koneksi EasyBoss", "baca"),
}
for platform in ("shopee", "tiktok", "lazada"):
    OPERATIONS["dashboard_products_" + platform] = ("Lihat produk " + platform.title(), "baca")
for suffix in ("sources", "quota", "month"):
    OPERATIONS["dashboard_collect_box_" + suffix] = ("Lihat Collect Box", "baca")
for name, label in {
    "list_accounts": "Lihat akun EasyBoss", "account_status": "Periksa koneksi EasyBoss",
    "catalog_search": "Cari katalog", "catalog_get": "Lihat katalog",
    "sync_orders": "Sinkronkan pesanan ke Seller", "sync_products": "Sinkronkan produk ke Seller",
    "sync_stores": "Sinkronkan toko ke Seller", "sync_tracking": "Sinkronkan pelacakan ke Seller",
    "search_product_catalog": "Cari katalog produk", "capability_inventory": "Lihat inventaris kemampuan",
    "sync_status": "Lihat status sinkronisasi", "list_tracking": "Lihat pelacakan", "get_tracking": "Lihat jalur logistik",
    "list_stores": "Lihat toko", "list_orders": "Lihat pesanan",
    "get_order_detail": "Lihat detail pesanan", "list_products": "Lihat produk",
    "get_product_detail": "Lihat detail produk", "product_get_detail": "Lihat detail produk",
    "list_collect_box": "Lihat Collect Box", "list_collect_box_items": "Daftar item Collect Box", "get_reports": "Lihat laporan", "native_realtime_orders": "Ringkasan transaksi realtime",
    "native_hourly_sales": "Tren penjualan per jam", "native_platform_ranking": "Peringkat platform",
    "native_list_warehouses": "Daftar gudang internal", "native_list_warehouse_shelves": "Referensi rak",
    "native_list_warehouse_providers": "Daftar penyedia gudang", "native_list_warehouse_goods": "Daftar SKU gudang",
    "native_warehouse_goods_counts": "Jumlah barang gudang",
    "readonly_xhr_query": "Baca data EasyBoss", "order_get_shipping_options": "Lihat opsi pengiriman",
    "order_get_shipping_label": "Ambil resi",
}.items():
    OPERATIONS["easyboss_" + name] = (label, "baca")
# Catalog descriptions are the verified Indonesian names of read-only native tools.
from seller.mcp_catalog import CATALOG
for key,binding in CATALOG.items():
    OPERATIONS.setdefault("easyboss_native_"+key,(binding.description.split(";")[0],"baca"))
OPERATIONS.update({
    "easyboss_native_list_drafts": ("Daftar draf produk", "baca"),
    "easyboss_native_draft_counts": ("Jumlah draf produk", "baca"),
    "easyboss_native_product_report": ("Laporan produk", "baca"),
    "easyboss_native_sales_distribution": ("Distribusi penjualan", "baca"),
    "easyboss_native_product_sales": ("Laporan penjualan produk", "baca"),
    "easyboss_native_store_report": ("Laporan penjualan toko", "baca"),
    "easyboss_native_order_work_statistics": ("Statistik pekerjaan pesanan", "baca"),
    "easyboss_native_outbound_business_options": ("Jenis transaksi barang keluar", "baca"),
    "dashboard_shopee_active": ("Lihat antrean pesanan Shopee", "baca"),
})
OUTCOMES = {"ok":"Berhasil","failed":"Gagal","denied":"Ditolak","pending":"Menunggu",
            "approved":"Disetujui","rejected":"Ditolak","started":"Dimulai","unknown":"Belum pasti",
            "applied":"Diterapkan","not_applied":"Tidak diterapkan"}
CHANNELS = {"dashboard":"Dashboard","mcp":"ChatGPT","system":"Sistem"}
Category = Literal["tulis","pratinjau","baca","staf","akun","akses","lainnya"]


def utc(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def account_ids(user):
    return select(EasyBossAccount.id).where(EasyBossAccount.owner_id == user.id)


def private_channel():
    # Explicit MCP and legacy MCP operations are privileged regardless of account.
    return or_(func.lower(AuditLog.channel).in_(("mcp", "chatgpt", "super_admin")),
               func.lower(AuditLog.operation).like("easyboss\\_%", escape="\\"),
               func.lower(AuditLog.operation).like("mcp\\_%", escape="\\"))


def scoped(user):
    if user.role == "super_admin":
        return literal(True)
    actors = select(User.id).where(User.role.in_(("account_admin", "staff")), User.id == user.id)
    if user.role == "account_admin":
        actors = select(User.id).where(or_(
            and_(User.id == user.id, User.role == "account_admin"),
            and_(User.staff_owner_id == user.id, User.role == "staff")))
    scope = and_(AuditLog.actor_id.in_(actors), ~func.coalesce(private_channel(), False))
    if user.role == "account_admin":
        scope = and_(scope, or_(AuditLog.account_id.is_(None), AuditLog.account_id.in_(account_ids(user))))
    return scope


def labels(operation):
    if operation in OPERATIONS:
        return OPERATIONS[operation]
    if operation.startswith("dashboard_"):
        return ("Baca data dashboard", "baca")
    return ("Aksi lainnya", "lainnya")


def category_expression():
    return case(
        *[(AuditLog.operation.in_([key for key, value in OPERATIONS.items() if value[1] == group]), group)
          for group in ("tulis", "pratinjau", "baca", "staf", "akun", "akses")],
        (AuditLog.operation.like("dashboard\\_%", escape="\\"), "baca"), else_="lainnya")


def channel_value(row):
    if row.channel is None and row.operation.startswith(("easyboss_", "mcp_")):
        return "mcp"
    return row.channel


def account_view(account):
    return {"id": account.id, "label": account.alias} if account else None


def view(db, row):
    actor = db.get(User, row.actor_id) if row.actor_id else None
    account = db.get(EasyBossAccount, row.account_id) if row.account_id else None
    operation_label, category = labels(row.operation)
    channel = channel_value(row)
    return {"id":row.id, "created_at":utc(row.created_at),
            "actor":{"id":actor.id,"name":actor.full_name,"email":actor.email,"role":actor.role} if actor else None,
            "account":account_view(account), "channel":channel,"channel_label":CHANNELS.get(channel,"Tidak diketahui"),
            "operation":row.operation,"operation_label":operation_label,"category":category,
            "outcome":row.outcome,"outcome_label":OUTCOMES.get(row.outcome,row.outcome),
            "store_id":row.store_id,"target_id":row.target_id,"order_id":row.order_id,"detail":clean_detail(row.detail)}


@router.get("")
def activity(actor_id: str | None = None, account_id: str | None = None,
             channel: Literal["dashboard","mcp","system"] | None = None,
             category: Category | None = None, outcome: str | None = None,
             operation: str | None = None, date_from: date | None = None, date_to: date | None = None,
             include_reads: bool = False, page: int = Query(1,ge=1), page_size: int = Query(25,ge=1,le=100),
             user: User = Depends(current), db: DB = Depends(db_dep)):
    if not user_allowed(db,user,"activity"):
        fail(403,"Modul riwayat tidak aktif.")
    scope = and_(scoped(user),visible_history(db,AuditLog.account_id,AuditLog.store_id))
    if user.role == "staff":
        permitted = []
        for grant in db.scalars(select(StaffScope).where(StaffScope.user_id == user.id)):
            account = db.get(EasyBossAccount,grant.account_id)
            if not service_allowed(db,user,account.owner_id,"activity"):
                continue
            condition = AuditLog.account_id == grant.account_id
            if grant.store_ids is not None:
                condition = and_(condition,or_(AuditLog.store_id.is_(None),AuditLog.store_id.in_(grant.store_ids)))
            permitted.append(condition)
        scope = and_(scope,or_(AuditLog.account_id.is_(None),*permitted))
    q = select(AuditLog).where(scope)
    actor_query = select(User).where(User.id.in_(select(AuditLog.actor_id).where(scope)))
    accounts_query = select(EasyBossAccount).where(EasyBossAccount.id.in_(select(AuditLog.account_id).where(scope)))
    if user.role == "account_admin":
        accounts_query = accounts_query.where(EasyBossAccount.owner_id == user.id)
    if actor_id is not None:
        q = q.where(AuditLog.actor_id == actor_id)
    if account_id is not None:
        q = q.where(AuditLog.account_id == account_id,
                    AuditLog.account_id.in_(accounts_query.with_only_columns(EasyBossAccount.id)))
    if channel is not None:
        condition = AuditLog.channel == channel
        if channel == "mcp":
            condition = or_(condition, and_(AuditLog.channel.is_(None), or_(
                AuditLog.operation.like("easyboss\\_%", escape="\\"),
                AuditLog.operation.like("mcp\\_%", escape="\\"))))
        q = q.where(condition)
    expr = category_expression()
    if not include_reads:
        q = q.where(expr != "baca")
    if category is not None:
        q = q.where(expr == category)
    if outcome is not None:
        q = q.where(AuditLog.outcome == outcome)
    if operation is not None:
        q = q.where(AuditLog.operation == operation)
    if date_from is not None:
        q = q.where(AuditLog.created_at >= datetime.combine(date_from,time.min,WIB).astimezone(timezone.utc))
    if date_to is not None:
        q = q.where(AuditLog.created_at < (datetime.combine(date_to,time.min,WIB)+timedelta(days=1)).astimezone(timezone.utc))
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.order_by(AuditLog.created_at.desc(),AuditLog.id.desc()).offset((page-1)*page_size).limit(page_size))
    return {"items":[view(db,row) for row in rows],"total":total,"page":page,"page_size":page_size,
            "actors":[{"id":u.id,"name":u.full_name} for u in db.scalars(actor_query.order_by(User.full_name,User.id))],
            "accounts":[account_view(a) for a in db.scalars(accounts_query.order_by(EasyBossAccount.alias,EasyBossAccount.id))]}


def intent_scope(model, target, user):
    if user.role == "super_admin":
        return literal(True)
    # An intent does not store its actor. Require the exact originating audit;
    # unlinked legacy intents and ambiguous origins must fail closed.
    origin = select(AuditLog.id).where(
        AuditLog.account_id == model.account_id, AuditLog.store_id == model.store_id,
        AuditLog.target_id == target, AuditLog.outcome == "started",
        AuditLog.created_at == model.created_at,
        AuditLog.operation == ("order_arrange" if model is OrderWriteIntent else literal("product_") + model.kind))
    visible = scoped(user)
    accounts = account_ids(user) if user.role == "account_admin" else select(StaffScope.account_id).where(StaffScope.user_id == user.id)
    return and_(model.account_id.in_(accounts), origin.where(visible).exists(),
                ~origin.where(~func.coalesce(visible, False)).exists())


@router.get("/changes")
def changes(page: int = Query(1,ge=1), page_size: int = Query(25,ge=1,le=100),
            user: User = Depends(current), db: DB = Depends(db_dep)):
    if not user_allowed(db,user,"activity"):
        fail(403,"Modul riwayat tidak aktif.")
    o, p = OrderWriteIntent, ProductWriteIntent
    # Page on a single SQL union; fetch only selected intent rows.
    orders = select(literal("pesanan").label("type"),o.account_id,o.store_id,o.order_id.label("target"),
                    literal("arrange").label("kind"),literal("").label("key"),o.created_at).where(intent_scope(o,o.order_id,user))
    products = select(literal("produk").label("type"),p.account_id,p.store_id,p.product_id.label("target"),
                      p.kind,p.value_hash.label("key"),p.created_at).where(intent_scope(p,p.product_id,user))
    union = union_all(orders,products).subquery()
    query = select(union).where(visible_history(db,union.c.account_id,union.c.store_id))
    if user.role == "staff":
        # Filter store grants before pagination; JSON membership differs across SQLite and Postgres.
        conditions = []
        for grant in db.scalars(select(StaffScope).where(StaffScope.user_id == user.id)):
            if not service_allowed(db,user,db.get(EasyBossAccount,grant.account_id).owner_id,"activity"):
                continue
            condition = union.c.account_id == grant.account_id
            if grant.store_ids is not None:
                condition = and_(condition,union.c.store_id.in_(grant.store_ids))
            conditions.append(condition)
        query = query.where(or_(literal(False), *conditions))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = []
    for row in db.execute(query.order_by(union.c.created_at.desc(),union.c.account_id,union.c.store_id,
                          union.c.target,union.c.kind,union.c.key).offset((page-1)*page_size).limit(page_size)):
        status, before, after = "unknown", None, None
        if row.type == "pesanan":
            from seller.order_recovery import intent_state
            intent=db.get(o,(row.account_id,row.store_id,row.target))
            if intent and intent_state(db,intent)=="processed":
                status="ok"
        if row.type == "produk":
            intent = db.get(p,(row.account_id,row.store_id,row.target,row.kind,row.key))
            status,before,after = intent.status,intent.before_value,intent.after_value
        items.append({"type":row.type,"account":account_view(db.get(EasyBossAccount,row.account_id)),
                      "store_id":row.store_id,"target":row.target,"kind":row.kind,"status":status,
                      "status_label":OUTCOMES[status],"before":clean_detail(before),"after":clean_detail(after),
                      "created_at":utc(row.created_at)})
    return {"items":items,"total":total,"page":page,"page_size":page_size}
