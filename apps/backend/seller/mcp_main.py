"""Separate MCP-only ingress. Legacy stateless Streamable HTTP, JSON responses."""
from contextlib import asynccontextmanager
import json
import os
from fastapi import FastAPI, Request, Depends, HTTPException
from fastapi.responses import JSONResponse, Response
from fastapi.encoders import jsonable_encoder
from starlette.concurrency import run_in_threadpool
from pydantic import Field, ValidationError
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session as DB
from seller.auth import configure, db_dep, audit
from seller.models import EasyBossAccount
from seller.easyboss import BrokerError, Denied
from seller.mcp_oauth import router, principal, ISSUER, SCOPE, INTEGRATION_SCOPE, bounded_body, error
from seller.mcp_catalog import ShopCategoryPage, CommissionSettings, Args, Empty, Stores, Orders, OrderDetail, Products, Reports, CollectBoxItems, RealTimeDay, WarehouseGoods, DetailedReport, DetailedProductSales, DraftList, DraftCounts, CATALOG, metadata, resolve
from seller.mcp_read import run_account, list_accounts, account_status
from seller.order_system_reads import CONFIG_READS
from seller.product_marketing_reads import PRODUCT_READS
from seller.remaining_reads import REMAINING_READS
from seller.mcp_catalog import OtherMarketplacePage, ShopGroups, OfflineShop
from seller.warehouse_catalog_extra import LISTS as EXTRA_LISTS, READS as EXTRA_READS
from seller.warehouse_operations import LISTS as WAREHOUSE_LISTS, COUNTS as WAREHOUSE_COUNTS, DESCRIPTIONS as WAREHOUSE_DESCRIPTIONS
from seller.mcp_catalog import Platform, Tracking, TrackingDetail
from seller.sync_engine import eligible, enqueue, status_view
from seller.models import SyncDataset
from sqlalchemy import select
from typing import Literal
from seller.shipping_contract import ShippingInputError, ShippingResultError
from seller.price_move_actions import IMPORT_TOOL,PO_IMPORT_TOOL,MAX_BASE64
from seller.native_actions import ACTIONS as NATIVE_ACTIONS, STATUS_TOOLS as NATIVE_STATUS, execute_native
from seller.order_actions import OrderTarget, ArrangeOrder, OrderNotFound, execute
from seller.product_actions import ProductTarget, PriceStock, TitleChange, AttributeChange, ProductDenied, execute_product

class Account(Args):
    account_id: str = Field(min_length=1,max_length=36)

class AccountStores(Stores,Account): pass
class AccountOrders(Orders,Account): pass
class AccountOrderDetail(OrderDetail,Account): pass
class AccountProducts(Products,Account): pass
class ProductCatalogSearch(AccountProducts):
    store_id: str = Field("",max_length=100)
    native_status: str = Field("",max_length=100)
    search_by: Literal["all","title","sku","id"] = "all"

class AccountProductDetail(AccountProducts):
    item_id: str = Field(min_length=1,max_length=100,pattern=r"^[A-Za-z0-9_-]+$")
class AccountReports(Reports,Account): pass
class AccountRealTimeDay(RealTimeDay,Account): pass
class AccountDetailedReport(DetailedReport,Account): pass
class AccountDraftList(DraftList,Account): pass
class AccountDraftCounts(DraftCounts,Account): pass
class AccountDetailedProductSales(DetailedProductSales,Account): pass
class AccountWarehouseGoods(WarehouseGoods,Account): pass
from seller.mcp_catalog import PurchaseOrdersPage, WarehouseGoodsModes, WarehouseStocktakesPage
class AccountPurchaseOrdersPage(PurchaseOrdersPage,Account): pass
class AccountWarehouseGoodsModes(WarehouseGoodsModes,Account): pass
class AccountWarehouseStocktakesPage(WarehouseStocktakesPage,Account): pass
from seller.mcp_catalog import CancellationPage, ShopeeVoucherPage, TikTokDiscountPage, TikTokVoucherPage
class AccountCancellationPage(CancellationPage,Account): pass
class AccountShopeeVoucherPage(ShopeeVoucherPage,Account): pass
class AccountTikTokDiscountPage(TikTokDiscountPage,Account): pass
class AccountTikTokVoucherPage(TikTokVoucherPage,Account): pass
PRODUCT_ACCOUNT_PAGE_ARGS={"vouchers_shopee":AccountShopeeVoucherPage,"discounts_tiktok":AccountTikTokDiscountPage,"vouchers_tiktok":AccountTikTokVoucherPage}
class AccountShopCategoryPage(ShopCategoryPage,Account): pass
class AccountOtherMarketplacePage(OtherMarketplacePage,Account): pass
class AccountShopGroups(ShopGroups,Account): pass
class AccountOfflineShop(OfflineShop,Account): pass
from seller.mcp_catalog import WarehouseReport
class AccountWarehouseReport(WarehouseReport,Account): pass
REMAINING_ACCOUNT_ARGS={"warehouse_report":AccountWarehouseReport,"empty":Account,"page":AccountWarehouseGoods,"other_page":AccountOtherMarketplacePage,"groups":AccountShopGroups,"offline":AccountOfflineShop,"shop_page":AccountShopCategoryPage}
class AccountCommissionSettings(CommissionSettings,Account): pass
class AccountCollectBoxItems(CollectBoxItems,Account): pass
class AccountTracking(Tracking,Account): pass
class AccountTrackingDetail(TrackingDetail,Account): pass
class SyncTracking(Account):
    status: Literal["normal","pause","all"] = "all"
class SyncOrders(Account):
    platform: Platform = "shopee"
class SyncProducts(Account):
    platform: Platform = "shopee"
    status: Literal["onsale","offline","all"] = "all"


class Search(Args):
    query: str = Field("",max_length=100)
    offset: int = Field(0,ge=0,le=1000)
    limit: int = Field(20,ge=1,le=50)

class Get(Args):
    endpoint_id: str = Field(min_length=1,max_length=100)

class Query(Account,Get):
    arguments: dict = Field(default_factory=dict)

ORDER_ACTIONS = {"easyboss_order_get_shipping_options": "options",
                 "easyboss_order_arrange_shipment": "arrange",
                 "easyboss_order_get_shipping_label": "label"}
WRITE_TOOL = "easyboss_order_arrange_shipment"
PRODUCT_DETAIL = "easyboss_product_get_detail"
PRODUCT_WRITE = "easyboss_product_update_price_stock"
PRODUCT_TITLE = "easyboss_product_update_title"
PRODUCT_ATTRIBUTE = "easyboss_product_update_attribute"
WRITE_TOOLS = {WRITE_TOOL, PRODUCT_WRITE, PRODUCT_TITLE, PRODUCT_ATTRIBUTE} | set(NATIVE_ACTIONS)
SYNC_ORDERS = "easyboss_sync_orders"
SYNC_PRODUCTS = "easyboss_sync_products"
SYNC_STORES = "easyboss_sync_stores"
SYNC_TRACKING = "easyboss_sync_tracking"
SYNC_TOOLS = {SYNC_ORDERS, SYNC_PRODUCTS, SYNC_STORES, SYNC_TRACKING}


TOOLS = {
    "easyboss_native_calculate_shopee_price_template": (NATIVE_STATUS["easyboss_native_calculate_shopee_price_template"],"Kalkulasi template harga native Shopee IDR; biaya dan laba tetap eksplisit, tanpa penyimpanan."),
    "easyboss_native_create_shopee_price_template": (NATIVE_ACTIONS["easyboss_native_create_shopee_price_template"][1],"Buat template harga Shopee IDR laba tetap; validasi kalkulator, dry run dan persetujuan identik. Tidak mengubah produk."),
    "easyboss_native_update_shopee_price_template": (NATIVE_ACTIONS["easyboss_native_update_shopee_price_template"][1],"Ganti satu template harga Shopee IDR laba tetap yang terverifikasi; semua nilai eksplisit. Tolak template kompleks. Tidak mengubah produk."),
    "easyboss_native_shopee_voucher_limits": (NATIVE_STATUS["easyboss_native_shopee_voucher_limits"],"Batas nominal dan jumlah voucher Shopee IDR satu toko."),
    "easyboss_native_shopee_voucher_analysis": (NATIVE_STATUS["easyboss_native_shopee_voucher_analysis"],"Analisis voucher Shopee satu toko Indonesia: indikator, tren harian, dan pesanan rows/CSV per halaman, maksimal 31 hari kalender native. Tidak menampilkan kode voucher atau data pribadi pembeli; nilai hilang bukan nol."),
    "easyboss_native_shopee_voucher_detail": (NATIVE_STATUS["easyboss_native_shopee_voucher_detail"],"Detail voucher satu toko Shopee, tanpa kode privat."),
    "easyboss_native_create_shopee_percentage_voucher": (NATIVE_ACTIONS["easyboss_native_create_shopee_percentage_voucher"][1],"Buat voucher toko Shopee Indonesia berupa persentase, batas maksimum diskon wajib, kuota dan minimum belanja eksplisit, limit/ambang akun terverifikasi. Dry run dan konfirmasi; tanpa auto-extension."),
    "easyboss_native_create_shopee_voucher": (NATIVE_ACTIONS["easyboss_native_create_shopee_voucher"][1],"Buat voucher toko Shopee diskon nominal IDR, periode mendatang, anggaran maksimal eksplisit, tanpa auto-extension. Dry run dan konfirmasi."),
    "easyboss_native_edit_shopee_voucher": (NATIVE_ACTIONS["easyboss_native_edit_shopee_voucher"][1],"Ubah nama dan/atau waktu berakhir voucher toko Shopee mendatang yang memakai form standar. Kode, minimum, jenis reward, kuota, dan budget dipertahankan; Auto Continue harus sudah nonaktif. Dry run, konfirmasi, readback."),
    "easyboss_native_change_shopee_voucher": (NATIVE_ACTIONS["easyboss_native_change_shopee_voucher"][1],"Hentikan voucher aktif atau hapus voucher mendatang pada satu toko terverifikasi. Dry run dan konfirmasi."),
    "easyboss_native_shelf_inventory": (NATIVE_STATUS["easyboss_native_shelf_inventory"],"Inventaris aktual dan stok terkunci satu slot gudang."),
    "easyboss_native_shelf_move_task": (NATIVE_STATUS["easyboss_native_shelf_move_task"],"Status task pindah stok antar slot native."),
    "easyboss_native_move_shelf_stock": (NATIVE_ACTIONS["easyboss_native_move_shelf_stock"][1],"Pindahkan SKU stok tidak terkunci ke slot bertipe sama dalam gudang yang sama; konfirmasi wajib."),
    "easyboss_native_create_retail_order_multi": (NATIVE_ACTIONS["easyboss_native_create_retail_order_multi"][1],"Buat pesanan retail nyata beberapa SKU dengan stok/harga tier terverifikasi; tanpa auto-ship/finish."),
    "easyboss_native_aftersales_list": (NATIVE_STATUS["easyboss_native_aftersales_list"],"Daftar purnajual native Shopee/TikTok/Lazada per tab, tanpa identitas pembeli."),
    "easyboss_native_return_receipt_records": (NATIVE_STATUS["easyboss_native_return_receipt_records"],"Riwayat penerimaan satu retur gudang yang terverifikasi."),
    "easyboss_native_update_return_note": (NATIVE_ACTIONS["easyboss_native_update_return_note"][1],"Ubah catatan internal retur gudang setelah persetujuan, tanpa refund."),
    "easyboss_native_update_return_tracking": (NATIVE_ACTIONS["easyboss_native_update_return_tracking"][1],"Ubah kurir dan resi retur yang belum selesai, tanpa mengirim pesanan/refund."),
    "easyboss_native_marketing_campaigns": (NATIVE_STATUS["easyboss_native_marketing_campaigns"],"Daftar diskon, add-on, bundle, Top Picks Shopee atau voucher Lazada pada satu toko ID."),
    "easyboss_native_shopee_discount_detail": (NATIVE_STATUS["easyboss_native_shopee_discount_detail"],"Detail diskon dan pilihan SKU pada toko Indonesia terverifikasi."),
    "easyboss_native_shopee_flash_sale_detail": (NATIVE_STATUS["easyboss_native_shopee_flash_sale_detail"],"Detail flash sale Shopee reguler, bukan Hot Sale berbayar."),
    "easyboss_native_shopee_ad_campaign_detail": (NATIVE_STATUS["easyboss_native_shopee_ad_campaign_detail"],"Detail iklan dan statistik harian IDR dengan periode 31 hari. Tidak mengubah iklan."),
    "easyboss_native_shopee_top_picks_detail": (NATIVE_STATUS["easyboss_native_shopee_top_picks_detail"],"Detail Top Picks Shopee dan snapshot pilihan produk."),
    "easyboss_native_create_shopee_top_picks": (NATIVE_ACTIONS["easyboss_native_create_shopee_top_picks"][1],"Buat Top Picks manual nonaktif dengan 4–8 ID produk platform pada halaman terverifikasi. Dry run wajib."),
    "easyboss_native_edit_shopee_top_picks": (NATIVE_ACTIONS["easyboss_native_edit_shopee_top_picks"][1],"Edit Top Picks manual nonaktif dengan snapshot detail; tanpa aktivasi."),
    "easyboss_native_change_marketing_campaign": (NATIVE_ACTIONS["easyboss_native_change_marketing_campaign"][1],"Hentikan kampanye aktif atau hapus kampanye mendatang/nonaktif sesuai jenis. Dry run dan konfirmasi; tanpa aktivasi otomatis."),
    "easyboss_native_other_draft_options": (NATIVE_STATUS["easyboss_native_other_draft_options"],"Kategori, atribut, variasi, merek dan gudang native TikTok/Lazada ID."),
    "easyboss_native_create_other_product_draft": (NATIVE_ACTIONS["easyboss_native_create_other_product_draft"][1],"Buat draft TikTok IDR satu SKU atau variasi kustom yang didukung kategori; Lazada satu SKU atau variasi kategori dengan atribut wajib. Tidak publish otomatis. Dry run/konfirmasi."),
    "easyboss_native_product_draft_detail": (NATIVE_STATUS["easyboss_native_product_draft_detail"],"Detail terbatas satu draft unpublished Shopee/TikTok/Lazada ID, termasuk snapshot dan SKU tanpa payload mentah."),
    "easyboss_native_edit_shopee_product_draft": (NATIVE_ACTIONS["easyboss_native_edit_shopee_product_draft"][1],"Sunting judul/deskripsi satu draft Shopee Indonesia yang belum terbit; pertahankan SKU/atribut, dry run, konfirmasi dan readback."),
    "easyboss_native_edit_other_product_draft": (NATIVE_ACTIONS["easyboss_native_edit_other_product_draft"][1],"Sunting judul/deskripsi dan harga/stok hingga 50 SKU yang sudah ada pada draft variasi IDR TikTok/Lazada belum terbit. SKU unik dan snapshot wajib untuk perubahan SKU, tanpa harga khusus atau perubahan kombinasi; konfirmasi dan readback seluruh struktur."),
    "easyboss_native_publish_other_product_draft": (NATIVE_ACTIONS["easyboss_native_publish_other_product_draft"][1],"Publikasi awal satu draft TikTok/Lazada, periksa toko, kuota, duplikat dan peringatan harga. Dry run/konfirmasi."),
    "easyboss_native_shopee_draft_editor_options": (NATIVE_STATUS["easyboss_native_shopee_draft_editor_options"],"Baca atribut, merek, variasi dan logistik kategori Shopee ID. Sertakan attribute_values valid untuk memeriksa aturan sertifikasi; null berarti belum diperiksa. Tidak membuat draft."),
    "easyboss_native_create_shopee_product_draft": (NATIVE_ACTIONS["easyboss_native_create_shopee_product_draft"][1],"Buat satu draft Shopee IDR, satu atau dua dimensi varian maksimal 50 SKU, pilihan atribut dan logistik terverifikasi, foto CDN Shopee. Tidak publish. Dry run dan konfirmasi."),
    "easyboss_native_publish_product_drafts_batch": (NATIVE_ACTIONS["easyboss_native_publish_product_drafts_batch"][1],"Kirim publikasi awal 2–10 draft terverifikasi Shopee/TikTok/Lazada pada satu toko dan halaman. Judul dan ID cocok, kuota total mencukupi, pengaturan langsung, tanpa duplikat/peringatan harga atau perubahan setting akun. Dry run dan konfirmasi eksplisit. Accepted berarti tugas dikirim, bukan publikasi selesai."),
    "easyboss_native_publish_shopee_product_draft": (NATIVE_ACTIONS["easyboss_native_publish_shopee_product_draft"][1],"Kirim publikasi awal satu draft Shopee yang terverifikasi dan judul cocok; kuota tersedia, konfigurasi immediate standar, tanpa mengubah konfigurasi akun atau melewati peringatan harga. Dry run dan konfirmasi publikasi."),
    "easyboss_native_copy_product_cross_platform": (NATIVE_ACTIONS["easyboss_native_copy_product_cross_platform"][1],"Salin satu produk dari toko domestik Indonesia aktif ke satu toko platform berbeda sebagai draft. Lewati duplikat; tidak memakai claim setting, tidak publish. Dry run dan konfirmasi identik; periksa task dan draft setelah pengiriman."),
    "easyboss_native_copy_products_cross_platform_batch": (NATIVE_ACTIONS["easyboss_native_copy_products_cross_platform_batch"][1],"Salin 2–20 produk terpilih dari satu halaman toko domestik aktif ke satu toko platform berbeda sebagai draft; lewati duplikat, tanpa claim setting atau publikasi otomatis. Dry run dan konfirmasi identik, persetujuan massal eksplisit. Accepted hanya berarti tugas dikirim; periksa task dan draft."),
    "easyboss_native_product_copy_tasks": (NATIVE_STATUS["easyboss_native_product_copy_tasks"],"Baca daftar tugas penyalinan produk per platform sumber; tidak menutup tugas atau mengubah produk."),
    "easyboss_native_copy_shopee_draft": (NATIVE_ACTIONS["easyboss_native_copy_shopee_draft"][1],"Salin satu draft Shopee unpublished antar dua toko domestik aktif dalam akun yang sama. Tidak mempublikasikan produk; persetujuan, dry run dan konfirmasi identik wajib."),
    "easyboss_native_sku_sales_ranking": (NATIVE_STATUS["easyboss_native_sku_sales_ranking"],"Ranking SKU native per marketplace dan toko terverifikasi, kemarin/7/30 hari atau khusus days=0 maksimal 31 hari dalam 180 hari, urut jumlah terjual/nilai penjualan/pesanan dibayar, pagination 20 dan CSV. Tidak menggabungkan SKU antar toko atau menganggap nilai hilang nol."),
    "easyboss_native_finance_detail": (NATIVE_STATUS["easyboss_native_finance_detail"],"Detail profit atau settlement per pesanan dari searchOrderList native: IDR, WIB, maksimal 32 hari, marketplace/toko, basis start/settlement, satu halaman rows/CSV. Nilai finansial asli; nilai hilang tidak dianggap nol."),
    "easyboss_native_export_orders": (NATIVE_STATUS["easyboss_native_export_orders"],"Baca/ekspor satu halaman paket pesanan berdasarkan tanggal WIB maksimal 32 hari, marketplace, toko opsional dan tab status; rows atau CSV, tanpa data pribadi pembeli. Ikuti next_page hingga complete."),
    "easyboss_native_logistics_rule_list": (NATIVE_STATUS["easyboss_native_logistics_rule_list"],"Daftar aturan logistik pesanan dengan filter Semua/Aktif/Nonaktif dan nama; data tanpa kondisi penerima pribadi."),
    "easyboss_native_logistics_rule_detail": (NATIVE_STATUS["easyboss_native_logistics_rule_detail"],"Detail dan fingerprint satu aturan native, nama field kondisi (nilai kondisi privat tidak ditampilkan)."),
    "easyboss_native_sort_logistics_rules": (NATIVE_ACTIONS["easyboss_native_sort_logistics_rules"][1],"Urutkan prioritas semua 2–20 aturan logistik internal memakai snapshot daftar tanpa filter dan nilai prioritas yang sudah ada. Dry run, konfirmasi, dan readback; tidak refresh pesanan atau mengirim."),
    "easyboss_native_change_logistics_rule": (NATIVE_ACTIONS["easyboss_native_change_logistics_rule"][1],"Aktifkan/nonaktifkan satu aturan logistik internal atau hapus aturan nonaktif; detail dan fingerprint cocok, konfirmasi eksplisit, readback. Tidak refresh pesanan, tidak melakukan shipment, tidak mengubah aturan gudang pihak ketiga."),
    "easyboss_native_purchase_order_detail": (NATIVE_STATUS["easyboss_native_purchase_order_detail"],"Detail PO dan baris SKU dari halaman/status native akun, tanpa kontak supplier atau data pribadi."),
    "easyboss_native_edit_purchase_draft": (NATIVE_ACTIONS["easyboss_native_edit_purchase_draft"][1],"Edit jumlah/harga SKU yang sudah ada pada draft PO IDR tanpa pembayaran/pengiriman, catatan opsional, tanpa submit/approve. Supplier, gudang, tanggal, biaya dan SKU lain dipertahankan. Dry run dan konfirmasi."),
    "easyboss_native_create_purchase_draft_multi": (NATIVE_ACTIONS["easyboss_native_create_purchase_draft_multi"][1],"Buat satu draft PO 2–10 SKU tunggal berbeda, IDR, supplier dan gudang terverifikasi. Tanpa submit/approve otomatis. Dry run dan konfirmasi identik."),
    "easyboss_native_receive_purchase_order_multi": (NATIVE_ACTIONS["easyboss_native_receive_purchase_order_multi"][1],"Terima 2–10 SKU berbeda dalam satu PO hasSend ke slot terverifikasi, maksimal sisa masing-masing, tanpa stock opname aktif atau nomor boks. Dry run dan konfirmasi identik."),
    "easyboss_native_create_purchase_draft": (NATIVE_ACTIONS["easyboss_native_create_purchase_draft"][1],"Buat draft PO satu SKU tunggal aktif, supplier dan gudang terverifikasi, IDR, nominal eksplisit. Tidak submit/approve otomatis. Dry run dan konfirmasi identik."),
    "easyboss_native_review_purchase_order": (NATIVE_ACTIONS["easyboss_native_review_purchase_order"][1],"Submit draft/auditFail, approve atau reject PO waitAudit (alasan wajib), atau hapus draft/auditFail yang belum dibayar/dikirim/diterima. Satu PO, dry run dan konfirmasi identik. Reject/delete memakai readback."),
    "easyboss_native_purchase_cancel_reasons": (NATIVE_STATUS["easyboss_native_purchase_cancel_reasons"],"Baca pilihan alasan pembatalan PO native, tanpa perubahan."),
    "easyboss_native_cancel_purchase_order": (NATIVE_ACTIONS["easyboss_native_cancel_purchase_order"][1],"Batalkan satu PO hasSend yang belum dibayar/dikirim/diterima/diretur dan tanpa perubahan aktif, dengan alasan native, persetujuan eksplisit dan readback. Bukan pesanan pelanggan."),
    "easyboss_native_update_purchase_note": (NATIVE_ACTIONS["easyboss_native_update_purchase_note"][1],"Sunting catatan internal satu PO terverifikasi, dry run, konfirmasi dan readback; tidak mengubah pembayaran, stok atau pengiriman."),
    "easyboss_native_receive_purchase_order": (NATIVE_ACTIONS["easyboss_native_receive_purchase_order"][1],"Terima sebagian atau seluruh sisa satu SKU PO hasSend ke satu slot baik, tanpa stock opname aktif. Tidak mencetak label. Dry run dan konfirmasi identik."),
    "easyboss_native_change_auto_pack_rule": (NATIVE_ACTIONS["easyboss_native_change_auto_pack_rule"][1],"Nonaktifkan satu aturan auto pack aktif, atau hapus satu aturan yang sudah nonaktif; tidak mengaktifkan automation atau mengubah metode pengiriman. Dry run dan konfirmasi identik."),
    "easyboss_native_delete_price_template": (NATIVE_ACTIONS["easyboss_native_delete_price_template"][1],"Hapus satu template harga Shopee terverifikasi; persetujuan dampak wajib. Dry run dan konfirmasi identik."),
    "easyboss_native_toggle_shopee_boost": (NATIVE_ACTIONS["easyboss_native_toggle_shopee_boost"][1],"Aktif/nonaktif boost Shopee tingkat akun; pertahankan pengaturan range dan pilihan produk tetap. Bukan iklan berbayar. Dry run dan konfirmasi identik."),
    "easyboss_native_lifecycle_products": (NATIVE_STATUS["easyboss_native_lifecycle_products"],"Daftar produk satu toko domestik aktif dengan status native onsale/forsale. 20 per halaman, termasuk kelayakan aksi siklus produk."),
    "easyboss_native_change_product_lifecycle": (NATIVE_ACTIONS["easyboss_native_change_product_lifecycle"][1],"List ulang, delist, atau hapus satu produk Shopee/TikTok/Lazada dari daftar native. Hapus hanya forsale dan acknowledge_delete wajib; tolak produk promosi/global. Dry run dan konfirmasi identik."),
    "easyboss_native_change_products_lifecycle_batch": (NATIVE_ACTIONS["easyboss_native_change_products_lifecycle_batch"][1],"List ulang atau delist 2–20 produk Shopee/TikTok/Lazada pada satu toko dan halaman/status native yang sama. Tolak seluruh batch jika ID duplikat/tidak ditemukan atau ada produk promosi/global. Persetujuan aksi massal, dry run dan konfirmasi identik; respons harus mengakui seluruh ID. Tidak menghapus produk."),
    "easyboss_native_create_shelf_slot": (NATIVE_ACTIONS["easyboss_native_create_shelf_slot"][1],"Tambah satu slot pada rak terverifikasi; kode unik, tanpa stock opname aktif. Dry run dan konfirmasi identik."),
    "easyboss_native_rename_shelf_slot": (NATIVE_ACTIONS["easyboss_native_rename_shelf_slot"][1],"Ubah kode slot kosong tanpa memindahkan rak atau tipe. Dry run dan konfirmasi identik."),
    "easyboss_native_delete_shelf_slot": (NATIVE_ACTIONS["easyboss_native_delete_shelf_slot"][1],"Hapus satu slot tanpa stok atau barang; konfirmasi dampak wajib. Dry run dan konfirmasi identik."),
    "easyboss_native_recycle_shelf_slot": (NATIVE_ACTIONS["easyboss_native_recycle_shelf_slot"][1],"Daur ulang satu slot stock_empty tanpa stok/barang; konfirmasi dampak wajib. Dry run dan konfirmasi identik."),
    "easyboss_native_stocktake_items": (NATIVE_STATUS["easyboss_native_stocktake_items"],"Daftar SKU dan slot tugas stock opname terverifikasi, jumlah sistem dan hasil hitung, baca saja."),
    "easyboss_native_save_stocktake_count": (NATIVE_ACTIONS["easyboss_native_save_stocktake_count"][1],"Simpan satu hasil hitung fisik SKU/slot pada tugas taking, jumlah dan catatan eksplisit. Dry run dan konfirmasi; tidak submit atau menyelesaikan stock opname. Verifikasi baca ulang."),
    "easyboss_native_create_stocktake": (NATIVE_ACTIONS["easyboss_native_create_stocktake"][1],"Buat tugas stock opname seluruh gudang untuk inventaris berstok dan berlokasi; tidak memulai tugas, persetujuan cakupan wajib. Dry run dan konfirmasi identik."),
    "easyboss_native_submit_stocktake": (NATIVE_ACTIONS["easyboss_native_submit_stocktake"][1],"Ajukan stock opname yang seluruh barisnya sudah dihitung; tidak mengisi nilai kosong atau melewati stok terkunci. Dry run dan konfirmasi identik."),
    "easyboss_native_complete_stocktake": (NATIVE_ACTIONS["easyboss_native_complete_stocktake"][1],"Selesaikan stock opname menunggu konfirmasi yang seluruh barisnya dihitung; persetujuan dampak penyesuaian stok wajib. Dry run dan konfirmasi identik."),

    "easyboss_native_tiktok_promotion_detail": (NATIVE_STATUS["easyboss_native_tiktok_promotion_detail"],"Detail promosi TikTok satu toko akun, dengan status dan hash snapshot; baca saja."),
    "easyboss_native_tiktok_promotion_items": (NATIVE_STATUS["easyboss_native_tiktok_promotion_items"],"Daftar produk dan SKU dalam satu promosi TikTok terverifikasi; baca saja, 20 per halaman."),
    "easyboss_native_stop_tiktok_promotion": (NATIVE_ACTIONS["easyboss_native_stop_tiktok_promotion"][1],"Hentikan satu promosi TikTok aktif/mendatang setelah persetujuan eksplisit dan verifikasi toko; tanpa pembatalan pesanan. Dry run dan konfirmasi."),
    "easyboss_native_set_shopee_shop_boost": (NATIVE_ACTIONS["easyboss_native_set_shopee_shop_boost"][1],"Ubah toggle boost satu toko Shopee ketika boost akun nonaktif dan daftar toko siap. Tidak mengubah produk tetap atau belanja iklan. Dry run dan konfirmasi."),
    "easyboss_native_promotion_extension_settings": (NATIVE_STATUS["easyboss_native_promotion_extension_settings"],"Baca pengaturan Auto Continue Promotion dan hash konfigurasi; tujuh kombinasi Shopee/TikTok/Lazada."),
    "easyboss_native_update_promotion_extension": (NATIVE_ACTIONS["easyboss_native_update_promotion_extension"][1],"Ubah Auto Continue Promotion pada jenis promosi dan toko aktif terpilih. Memerlukan hash konfigurasi terbaru, dry run dan konfirmasi identik. enabled=false mempertahankan pilihan toko (shop_ids kosong). Tidak menyetel nominal diskon."),
    "easyboss_native_price_warning_calculate": (NATIVE_STATUS["easyboss_native_price_warning_calculate"],"Kalkulator Price Warning native tanpa penyimpanan; konfigurasi eksplisit. Field yang tidak dikembalikan ditandai missing."),
    "easyboss_native_price_warning_initialize": (NATIVE_ACTIONS["easyboss_native_price_warning_initialize"][1],"Baca atau inisialisasi konfigurasi Price Warning. GET dapat mengubah akun; acknowledge_initialization, dry run dan konfirmasi identik wajib. Mengembalikan hash konfigurasi."),
    "easyboss_native_price_warning_update": (NATIVE_ACTIONS["easyboss_native_price_warning_update"][1],"Ubah konfigurasi Price Warning dengan hash dari initialize; konfigurasi lengkap dan konfirmasi identik wajib. Tidak mengubah harga produk."),
    "easyboss_native_move_goods_options": (NATIVE_STATUS["easyboss_native_move_goods_options"],"Pilihan ERP/jenis impor dari form resmi dan batas XLSX; tidak mengunggah data."),
    PO_IMPORT_TOOL: (NATIVE_ACTIONS[PO_IMPORT_TOOL][1],"Impor PO dari template XLSX resmi EasyBoss ke satu gudang internal terverifikasi. Maks 1000 baris/256 KiB. Dry run memeriksa struktur dan hash file, bukan unggah. PO nyata hanya dengan konfirmasi identik."),
    IMPORT_TOOL: (NATIVE_ACTIONS[IMPORT_TOOL][1],"Impor XLSX dari ERP tertentu ke EasyBoss; dapat membuat barang, pemetaan, rak atau stok nyata. Maks 256 KiB. Dry run memvalidasi struktur lokal dan SHA-256; tidak mengunggah. Konfirmasi identik dan file yang sama wajib."),
    "easyboss_native_shelf_list": (NATIVE_STATUS["easyboss_native_shelf_list"],"Daftar rak beserta slot dalam satu gudang terverifikasi."),
    "easyboss_native_retail_goods": (NATIVE_STATUS["easyboss_native_retail_goods"],"Daftar SKU retail terdaftar atau kandidat belum terdaftar; 20 per halaman."),
    "easyboss_native_set_retail_prices_batch": (NATIVE_ACTIONS["easyboss_native_set_retail_prices_batch"][1],"Simpan harga bertingkat untuk 2–10 SKU retail unik, cari kode SKU persis dan verifikasi ulang setiap harga. Hapus hanya dengan persetujuan per SKU. Dry run dan konfirmasi."),
    "easyboss_native_reconfigure_empty_shelf": (NATIVE_ACTIONS["easyboss_native_reconfigure_empty_shelf"][1],"Ubah nama/prefiks/pemisah/dimensi satu rak kosong dengan grid lengkap, termasuk pengurangan dimensi, tanpa mengubah tipe slot. Konfirmasi dampak dan baca ulang seluruh grid wajib."),
    "easyboss_native_add_shelf": (NATIVE_ACTIONS["easyboss_native_add_shelf"][1],"Tambah satu rak gudang terverifikasi, maksimal 100x100 slot; cell_type 1 baik, 2 rusak. Dry run dan konfirmasi identik wajib."),
    "easyboss_native_expand_shelf": (NATIVE_ACTIONS["easyboss_native_expand_shelf"][1],"Perluas rak kosong dengan grid lengkap tanpa mengubah nama, prefiks, konektor, tipe atau mengurangi ukuran; dry run dan konfirmasi wajib."),
    "easyboss_native_rename_shelf": (NATIVE_ACTIONS["easyboss_native_rename_shelf"][1],"Ubah nama satu rak; tidak mengubah slot atau stok. Dry run dan konfirmasi."),
    "easyboss_native_delete_shelf": (NATIVE_ACTIONS["easyboss_native_delete_shelf"][1],"Hapus satu rak tanpa stok atau slot terpakai; acknowledge_delete wajib. Dry run dan konfirmasi."),
    "easyboss_native_set_retail_prices": (NATIVE_ACTIONS["easyboss_native_set_retail_prices"][1],"Tambah/ubah rentang harga retail satu SKU terverifikasi. registered=false untuk kandidat baru; max_quantity kosong hanya pada rentang terakhir. tiers kosong menghapus harga, wajib acknowledge_clear. Dry run dan konfirmasi."),
    **{f"easyboss_native_{key}":(AccountCancellationPage if key=="cancel_requests" else REMAINING_ACCOUNT_ARGS[spec.arg_kind],spec.description+"; baca saja.") for key,spec in REMAINING_READS.items()},
    **{f"easyboss_native_{key}":(PRODUCT_ACCOUNT_PAGE_ARGS.get(key,AccountShopCategoryPage if spec.shop_filter=="shopId" else AccountWarehouseGoods if spec.mode=="page" else Account),spec.description+"; baca saja.") for key,spec in PRODUCT_READS.items()},
    **{f"easyboss_native_{key}":(AccountWarehouseGoods if spec[2]=="page" else AccountCommissionSettings if spec[2]=="commission" else Account,spec[-1]+"; baca saja.") for key,spec in CONFIG_READS.items()},
    **{f"easyboss_native_{key}":(AccountPurchaseOrdersPage if key=="purchase_orders" else AccountWarehouseGoods,spec[-1]+"; 20 per halaman, baca saja.") for key,spec in EXTRA_LISTS.items()},
    **{f"easyboss_native_{key}":(Account,spec[-1]+"; baca saja.") for key,spec in EXTRA_READS.items()},
    "easyboss_native_order_work_statistics": (NATIVE_STATUS["easyboss_native_order_work_statistics"],"Statistik kerja pesanan tujuh hari sebelumnya, gudang dan toko akun terverifikasi."),
    "easyboss_native_outbound_business_options": (NATIVE_STATUS["easyboss_native_outbound_business_options"],"Grup jenis transaksi keluar-masuk barang; baca saja, tanpa perubahan stok."),
    "easyboss_native_warehouse_slots": (NATIVE_STATUS["easyboss_native_warehouse_slots"],"Daftar slot rak pada satu gudang akun terverifikasi."),
    "easyboss_native_warehouse_slot_counts": (NATIVE_STATUS["easyboss_native_warehouse_slot_counts"],"Jumlah slot per status pada satu gudang akun terverifikasi."),
    "easyboss_native_warehouse_transaction_detail": (NATIVE_STATUS["easyboss_native_warehouse_transaction_detail"],"Rincian barang/lokasi transfer atau pengajuan stok masuk/keluar dari daftar native."),
    "easyboss_native_create_supplier": (NATIVE_ACTIONS["easyboss_native_create_supplier"][1],"Tambah pemasok Other minimal (nama saja) dengan default UI payBeforeDelivery/bank; tanpa kontak/rekening. Nama unik, dry run dan konfirmasi."),
    "easyboss_native_rename_supplier": (NATIVE_ACTIONS["easyboss_native_rename_supplier"][1],"Ubah nama pemasok Other yang belum dipakai dan tanpa detail tambahan; tolak metadata tidak terverifikasi. Dry run dan konfirmasi."),
    "easyboss_native_delete_supplier": (NATIVE_ACTIONS["easyboss_native_delete_supplier"][1],"Hapus satu pemasok terverifikasi tanpa barang atau riwayat pembelian. Dry run dan konfirmasi identik sekali pakai."),
    "easyboss_native_sku_match_list": (NATIVE_STATUS["easyboss_native_sku_match_list"],"Daftar pencocokan SKU native untuk toko Shopee, TikTok atau Lazada aktif."),
    "easyboss_native_match_sku": (NATIVE_ACTIONS["easyboss_native_match_sku"][1],"Cocokkan satu SKU marketplace dengan SKU gudang nyata setelah dry run dan konfirmasi. Tidak membuat aturan sinkronisasi stok."),
    "easyboss_native_unmatch_sku": (NATIVE_ACTIONS["easyboss_native_unmatch_sku"][1],"Lepas satu hubungan SKU yang sudah terverifikasi setelah dry run dan konfirmasi."),
    "easyboss_native_scan_package": (NATIVE_STATUS["easyboss_native_scan_package"],"Cari paket native melalui scan dan bandingkan hitungan SKU fisik. Tidak mengirim pesanan."),
    "easyboss_native_return_detail": (NATIVE_STATUS["easyboss_native_return_detail"],"Rincian retur gudang native termasuk sisa kuantitas barang."),
    "easyboss_native_receive_return": (NATIVE_ACTIONS["easyboss_native_receive_return"][1],"Terima satu barang retur nyata ke lokasi gudang baik setelah dry run dan konfirmasi. Tidak membatalkan pesanan atau mengembalikan uang."),
    "easyboss_native_offline_order_options": (NATIVE_STATUS["easyboss_native_offline_order_options"],"Toko manual atau retail aktif, gudang internal, mata uang IDR dan wilayah Indonesia."),
    "easyboss_native_create_manual_order": (NATIVE_ACTIONS["easyboss_native_create_manual_order"][1],"Buat pesanan manual satu SKU nyata, nomor unik, penerima dan pembayaran diberikan pengguna, tanpa auto-ship. Dry run/konfirmasi."),
    "easyboss_native_create_retail_order": (NATIVE_ACTIONS["easyboss_native_create_retail_order"][1],"Buat pesanan retail satu SKU terdaftar dengan harga sesuai tingkat dan pembayaran cukup. Tanpa auto-ship atau auto-finish. Dry run/konfirmasi."),
    "easyboss_native_stock_movement_types": (NATIVE_STATUS["easyboss_native_stock_movement_types"],"Jenis pengajuan masuk/keluar yang tersedia di akun native."),
    "easyboss_native_create_stock_in_draft": (NATIVE_ACTIONS["easyboss_native_create_stock_in_draft"][1],"Buat pengajuan draft stok masuk satu SKU/lokasi; tidak mengeksekusi."),
    "easyboss_native_create_stock_out_draft": (NATIVE_ACTIONS["easyboss_native_create_stock_out_draft"][1],"Buat pengajuan draft stok keluar satu SKU/lokasi dengan stok cukup; tidak mengeksekusi."),
    "easyboss_native_create_transfer_draft": (NATIVE_ACTIONS["easyboss_native_create_transfer_draft"][1],"Buat draft transfer satu SKU antar gudang; tidak mengeluarkan stok."),
    "easyboss_native_receive_transfer": (NATIVE_ACTIONS["easyboss_native_receive_transfer"][1],"Terima sisa kuantitas transfer pada lokasi barang baik. Perubahan stok nyata memerlukan konfirmasi."),
    "easyboss_native_delete_transfer": (NATIVE_ACTIONS["easyboss_native_delete_transfer"][1],"Hapus transfer menunggu stok keluar, satu record, dry run dan konfirmasi."),
    "easyboss_native_transfer_stock_out": (NATIVE_ACTIONS["easyboss_native_transfer_stock_out"][1],"Proses stok keluar transfer menunggu, mengubah stok nyata bila dikonfirmasi. Dry run dan konfirmasi identik."),
    "easyboss_native_delete_stock_in": (NATIVE_ACTIONS["easyboss_native_delete_stock_in"][1],"Hapus pengajuan stok masuk yang menunggu. Dry run dan konfirmasi."),
    "easyboss_native_execute_stock_in": (NATIVE_ACTIONS["easyboss_native_execute_stock_in"][1],"Proses pengajuan stok masuk yang menunggu, mengubah stok. Dry run dan konfirmasi."),
    "easyboss_native_delete_stock_out": (NATIVE_ACTIONS["easyboss_native_delete_stock_out"][1],"Hapus pengajuan stok keluar yang menunggu. Dry run dan konfirmasi."),
    "easyboss_native_execute_stock_out": (NATIVE_ACTIONS["easyboss_native_execute_stock_out"][1],"Proses pengajuan stok keluar yang menunggu, mengubah stok. Dry run dan konfirmasi."),
    "easyboss_native_packaging_log": (NATIVE_STATUS["easyboss_native_packaging_log"],"Log stok satu kemasan terverifikasi, 20 per halaman."),
    "easyboss_native_batch_log": (NATIVE_STATUS["easyboss_native_batch_log"],"Log perubahan stok satu batch terverifikasi, 20 per halaman."),
    "easyboss_native_stocktake_detail": (NATIVE_STATUS["easyboss_native_stocktake_detail"],"Detail stock opname menunggu dari akun terverifikasi."),
    "easyboss_native_adjust_batch_stock": (NATIVE_ACTIONS["easyboss_native_adjust_batch_stock"][1],"Tetapkan stok tersedia satu batch tidak terkunci/tidak rusak; dry run dan konfirmasi sekali pakai."),
    "easyboss_native_start_stocktake": (NATIVE_ACTIONS["easyboss_native_start_stocktake"][1],"Mulai stock opname menunggu. MENGUNCI stok terkait; acknowledge_stock_lock=true wajib, dry run dan konfirmasi."),
    "easyboss_native_delete_stocktake": (NATIVE_ACTIONS["easyboss_native_delete_stocktake"][1],"Hapus satu stock opname menunggu, dry run dan konfirmasi."),
    "easyboss_native_add_packaging": (NATIVE_ACTIONS["easyboss_native_add_packaging"][1],"Tambah satu bahan kemasan EasyBoss native. Nilai harga/ukuran/berat bilangan bulat; dry run dan konfirmasi identik sekali pakai."),
    "easyboss_native_edit_packaging": (NATIVE_ACTIONS["easyboss_native_edit_packaging"][1],"Edit satu bahan kemasan pada halaman terverifikasi, seluruh field wajib. Dry run dan konfirmasi identik."),
    "easyboss_native_set_packaging_stock": (NATIVE_ACTIONS["easyboss_native_set_packaging_stock"][1],"Tetapkan jumlah stok kemasan dengan mode fixed, bukan selisih. Dry run dan konfirmasi identik."),
    "easyboss_native_delete_packaging": (NATIVE_ACTIONS["easyboss_native_delete_packaging"][1],"Hapus satu kemasan; PERINGATAN: referensi kemasan pada produk ikut dihapus. Wajib acknowledge_product_reference_removal=true, dry run dan konfirmasi identik."),
    **{f"easyboss_native_{key}":(AccountWarehouseStocktakesPage if key=="warehouse_stocktakes" else AccountWarehouseGoods,WAREHOUSE_DESCRIPTIONS[key]+"; daftar native, 20 per halaman, baca saja. Proyeksi field UI resmi.") for key in WAREHOUSE_LISTS},
    **{f"easyboss_native_{key}":(Account,WAREHOUSE_DESCRIPTIONS[key]+"; baca saja.") for key in WAREHOUSE_COUNTS},
    "easyboss_native_collect_item_detail": (NATIVE_STATUS["easyboss_native_collect_item_detail"],"Detail editor Collect Box untuk item terverifikasi pada page/tab akun. Skema UI resmi; belum ada populated live item."),
    "easyboss_native_delete_collect_item": (NATIVE_ACTIONS["easyboss_native_delete_collect_item"][1],"Hapus satu item Collect Box (irreversible), bukan hapus produk marketplace. Dry run, konfirmasi satu kali dan target identik wajib."),
    "easyboss_native_claim_collect_item": (NATIVE_ACTIONS["easyboss_native_claim_collect_item"][1],"Klaim satu item Collect Box ke satu toko aktif terverifikasi, bukan publish. Dry run dan konfirmasi identik sekali pakai; periksa draf setelahnya."),
    "easyboss_native_sync_orders": (NATIVE_ACTIONS["easyboss_native_sync_orders"][1], "Native EasyBoss sync orders for the ENTIRE account by 1/3/7/15/30 days or custom modification time range (days=0; start_modified/end_modified WIB, max 30 days). Dry run and identical one-time confirmation required; check native order sync status. No order cancellation or shipping."),
    "easyboss_native_sync_order_numbers": (NATIVE_ACTIONS["easyboss_native_sync_order_numbers"][1], "Sinkron native 1–20 nomor pesanan unik dalam satu toko domestik ID terverifikasi; nomor boleh belum ada di Seller. Dry run dan konfirmasi sekali pakai; cek status native. Tidak membatalkan atau mengirim pesanan."),
    "easyboss_native_sync_products": (NATIVE_ACTIONS["easyboss_native_sync_products"][1], "Native EasyBoss full product sync for one verified active store. Dry run and identical one-time confirmation; check native product sync status."),
    "easyboss_native_reactivate_tracking": (NATIVE_ACTIONS["easyboss_native_reactivate_tracking"][1], "Activate Again native untuk satu trace terhenti (pause) dan order/store persis. Dry run, konfirmasi identik sekali pakai. Tidak menghentikan pelacakan."),
    "easyboss_native_retry_tracking": (NATIVE_ACTIONS["easyboss_native_retry_tracking"][1], "Native EasyBoss Search Again for one exact normal trace, order and store. Dry run and identical one-time confirmation. Read tracking again to verify."),
    "easyboss_native_order_sync_status": (NATIVE_STATUS["easyboss_native_order_sync_status"], "Read native EasyBoss order sync progress for entire account; not Seller snapshot status."),
    "easyboss_native_product_sync_status": (NATIVE_STATUS["easyboss_native_product_sync_status"], "Read native EasyBoss product sync queue/status for one store."),
    SYNC_STORES: (SyncOrders,"Antrekan refresh daftar toko dari EasyBoss ke Seller. Tidak mengubah toko atau otorisasi marketplace."),
    SYNC_TRACKING: (SyncTracking,"Antrekan refresh pelacakan normal/terhenti dari EasyBoss ke Seller; tidak memulai, menghentikan atau mengubah tracking upstream."),
    "easyboss_ui_information": (Empty,"Informasi dan tautan UI yang telah diaudit, termasuk status fitur akun; tidak membuka situs atau melakukan aksi."),
    "easyboss_capability_inventory": (Empty,"Inventaris domain EasyBoss, batas kontrak yang terverifikasi dan fungsi yang ditahan. Tidak membuka endpoint baru."),
    SYNC_ORDERS: (SyncOrders, "Antrekan refresh data pesanan dari EasyBoss ke database Seller (tidak mengubah pesanan marketplace)."),
    SYNC_PRODUCTS: (SyncProducts, "Antrekan refresh produk dari EasyBoss ke database Seller. Tidak mengubah produk, harga atau stok marketplace."),
    "easyboss_sync_status": (Account, "Status sinkronisasi lokal Seller, waktu terakhir, antrean dan jumlah data."),
    "easyboss_list_tracking": (AccountTracking, "Daftar pelacakan logistik EasyBoss normal atau terhenti; pagination, format rows/CSV. CSV tanpa teks riwayat atau identitas penerima."),
    "easyboss_get_tracking": (AccountTrackingDetail, "Riwayat Lihat Jalur untuk nomor pesanan dan toko persis dalam akun."),
    PRODUCT_DETAIL: (ProductTarget, "Detail produk dan semua SKU. product_id=itemId, store_id=shopId; judul opsional untuk pencarian langsung."),
    PRODUCT_ATTRIBUTE: (AttributeChange, "Edit deskripsi, berat kg, dimensi cm, SKU induk, kode SKU varian, foto galeri, struktur varian kustom Shopee (nama/urutan tanpa tambah/hapus SKU), kategori/atribut, merek, layanan logistik, COD atau preorder sesuai kontrak marketplace. Dry run lalu konfirmasi dengan intent identik. Lazada berat/dimensi berlaku seluruh varian dengan all_variants=true."),
    PRODUCT_TITLE: (TitleChange, "Edit nama produk Shopee/TikTok/Lazada. Dry run wajib; simpan dengan token dan konfirmasi identik. Hasil ditentukan dari pembacaan ulang detail dan batch."),
    PRODUCT_WRITE: (PriceStock, "Ubah harga/stok satu SKU. Dry run default; eksekusi nyata memerlukan confirm=true dan intent_token dengan parameter identik. Hasil tidak pasti direkonsiliasi tanpa retry."),
    "easyboss_order_get_shipping_options": (OrderTarget, "Pratinjau kurir dan metode yang terverifikasi untuk satu pesanan. order_id = platformOrderSn (bukan opOrderPackageId), store_id = shopId, keduanya string dari easyboss_list_orders."),
    WRITE_TOOL: (ArrangeOrder, "Proses satu pesanan Shopee/TikTok/Lazada. Bawaan Seller drop-off kecuali Lazada; pickup hanya jika dipilih eksplisit. Pilih metode dan parameter dari opsi; dry run default menghasilkan intent_token. Eksekusi memerlukan token yang sama, confirm=true dan dry_run=false. Jangan ulangi jika hasil tidak pasti."),
    "easyboss_order_get_shipping_label": (OrderTarget, "Ambil PDF resmi resi pesanan yang memenuhi syarat, tanpa mengubah status."),
    "easyboss_list_accounts":(Empty,"Daftar akun aktif, tanpa kredensial"),
    "easyboss_account_status":(Account,"Verifikasi kesehatan sesi satu akun"),
    "easyboss_catalog_search":(Search,"Cari binding read-only yang diizinkan dari 351 XHR teramati"),
    "easyboss_catalog_get":(Get,"Detail binding dan schema input read-only"),
    "easyboss_list_stores":(AccountStores,"Daftar toko per akun dan platform"),
    "easyboss_list_orders":(AccountOrders,"Daftar pesanan per akun; pagination terbatas"),
    "easyboss_get_order_detail":(AccountOrderDetail,"Cari satu nomor pesanan persis; proyeksi tanpa data pembeli"),
    "easyboss_search_product_catalog":(ProductCatalogSearch,"Cari nama, SKU, varian atau ID dari snapshot lengkap Seller; filter toko sebelum pagination. Periksa stale dan synced_at; detail dan aksi tulis tetap live."),
    "easyboss_list_products":(AccountProducts,"Daftar produk dari toko pada akun yang dipilih"),
    "easyboss_get_product_detail":(AccountProductDetail,"Cari ID produk persis dalam halaman hasil pencarian; hanya proyeksi field yang tersedia, bukan detail lengkap."),
    "easyboss_list_collect_box":(Account,"Daftar sumber Collect Box; gunakan easyboss_list_collect_box_items untuk daftar item."),
    "easyboss_list_collect_box_items":(AccountCollectBoxItems,"Daftar item native Collect Box, tab all/noClaimed/claimed/collectFail, 20 per halaman; baca saja."),
    "easyboss_native_realtime_orders":(AccountRealTimeDay,"Native Real-Time Data ringkasan pesanan hari ini/kemarin, termasuk pesanan marketing. Baca saja."),
    "easyboss_native_hourly_sales":(Account,"Native tren penjualan per jam hari ini; rincian SKU belum terverifikasi. Baca saja."),
    "easyboss_native_platform_ranking":(Account,"Native peringkat platform dan tren penjualan harian; termasuk pesanan marketing. Baca saja."),
    "easyboss_native_list_warehouses":(Account,"Daftar gudang internal EasyBoss; tanpa alamat dan kontak. Baca saja."),
    "easyboss_native_list_warehouse_shelves":(Account,"Referensi rak native, bukan daftar slot. Baca saja."),
    "easyboss_native_list_warehouse_providers":(Account,"Direktori penyedia gudang pihak ketiga, bukan otorisasi. Tidak mengeluarkan kredensial."),
    "easyboss_native_list_warehouse_goods":(AccountWarehouseGoodsModes,"Daftar SKU gudang native, semua/tunggal/kombinasi/varian, 20 per halaman. Baca saja."),
    "easyboss_native_warehouse_goods_counts":(Account,"Jumlah barang gudang native per mode single/multi/bundle/all. Baca saja."),
    "easyboss_native_list_drafts":(AccountDraftList,"Daftar draf dan publikasi produk native Shopee/TikTok/Lazada, lima status, baca saja."),
    "easyboss_native_draft_counts":(AccountDraftCounts,"Jumlah draf/publikasi produk per status dan platform, baca saja."),
    "easyboss_native_product_report":(AccountDetailedReport,"Laporan produk native kemarin/7/30 hari atau khusus days=0, toko marketplace terverifikasi, rows atau CSV."),
    "easyboss_native_sales_distribution":(AccountDetailedReport,"Distribusi penjualan produk native kemarin/7/30 hari atau khusus days=0, filter marketplace/toko, rows atau CSV."),
    "easyboss_native_product_sales":(AccountDetailedProductSales,"Laporan penjualan per produk native kemarin/7/30 hari atau khusus days=0, filter marketplace/toko, pagination 20, rows atau CSV."),
    "easyboss_native_store_report":(AccountDetailedReport,"Laporan transaksi toko marketplace terverifikasi, kemarin/7/30 hari atau khusus days=0, rows atau CSV."),
    "easyboss_get_reports":(AccountReports,"Ringkasan laporan profit atau settlement"),
    "easyboss_readonly_xhr_query":(Query,"Jalankan binding katalog yang persis diizinkan; tidak menerima URL, header, atau body mentah"),
}
ROUTES={**{f"easyboss_native_{key}":key for key in REMAINING_READS | PRODUCT_READS | CONFIG_READS | EXTRA_LISTS | EXTRA_READS | WAREHOUSE_LISTS | WAREHOUSE_COUNTS},"easyboss_list_stores":"stores","easyboss_list_orders":"orders","easyboss_get_order_detail":"order_detail",
        "easyboss_list_tracking":"tracking","easyboss_get_reports":"reports","easyboss_account_status":"status","easyboss_list_collect_box":"collect_box_sources","easyboss_list_collect_box_items":"collect_box_items",
        "easyboss_native_realtime_orders":"realtime_order_summary","easyboss_native_hourly_sales":"realtime_hourly_sales",
        "easyboss_native_platform_ranking":"realtime_platform_ranking",
        "easyboss_native_list_warehouses":"warehouse_list","easyboss_native_list_warehouse_shelves":"warehouse_shelf_lookup",
        "easyboss_native_list_warehouse_providers":"warehouse_provider_list","easyboss_native_list_warehouse_goods":"warehouse_goods_single",
        "easyboss_native_warehouse_goods_counts":"warehouse_goods_counts",
        "easyboss_native_product_report":"report_product_status","easyboss_native_sales_distribution":"report_sales_distribution",
        "easyboss_native_product_sales":"report_product_sales","easyboss_native_store_report":"report_store_sales"}
VERSIONS=("2025-11-25","2025-06-18","2025-03-26")

# Integration is a distinct opt-in OAuth grant. Existing EasyBoss read/write
# clients keep their complete account and tool access. The ERP grant reuses
# only existing, verified marketplace tools; no generic XHR or admin tools.
INTEGRATION_TOOLS = frozenset({
    "easyboss_list_accounts", "easyboss_account_status", "easyboss_list_stores",
    "easyboss_list_orders", "easyboss_get_order_detail", "easyboss_list_products",
    "easyboss_get_product_detail", "easyboss_search_product_catalog",
    "easyboss_list_tracking", "easyboss_get_tracking", "easyboss_get_reports",
    "easyboss_native_finance_detail", "easyboss_native_export_orders",
    "easyboss_sync_status", "easyboss_native_order_sync_status",
    "easyboss_native_product_sync_status", "easyboss_native_sync_orders",
    "easyboss_native_sync_order_numbers", "easyboss_native_sync_products",
    PRODUCT_DETAIL, PRODUCT_WRITE, PRODUCT_TITLE, PRODUCT_ATTRIBUTE,
    *ORDER_ACTIONS, *SYNC_TOOLS,
})


def tool_allowed(name, scope):
    if scope == INTEGRATION_SCOPE:
        return name in INTEGRATION_TOOLS
    return name not in WRITE_TOOLS | SYNC_TOOLS or scope == SCOPE


def integration_account(db):
    account_id = os.getenv("SELLER_ERP_MCP_ACCOUNT_ID", "").strip()
    account = db.get(EasyBossAccount, account_id)
    if not account_id or not account or account.state != "active" or not account.read_enabled:
        raise Denied("Akun integrasi tidak tersedia")
    return account


def directory(scope):
    return [{"name":name,"description":desc,"inputSchema":schema.model_json_schema(),
             "annotations":{"readOnlyHint":name not in WRITE_TOOLS | SYNC_TOOLS,"destructiveHint":name in WRITE_TOOLS,"idempotentHint":name not in WRITE_TOOLS | SYNC_TOOLS,"openWorldHint":True},
             "securitySchemes":[{"type":"oauth2","scopes":[scope]}],
             "_meta":{"securitySchemes":[{"type":"oauth2","scopes":[scope]}]}}
            for name,(schema,desc) in TOOLS.items() if tool_allowed(name, scope)]

def invoke(db,broker,user,name,arguments,scope):
    account_id=None
    outcome="denied"
    operation=name if name in TOOLS else "mcp_unknown_tool"
    try:
        if not user.active or user.role!="super_admin" or name not in TOOLS or not tool_allowed(name, scope):
            raise Denied("Tool tidak diizinkan")
        args=TOOLS[name][0].model_validate(arguments)
        scoped_account = None
        if scope == INTEGRATION_SCOPE:
            scoped_account = integration_account(db)
            if name != "easyboss_list_accounts" and args.account_id != scoped_account.id:
                raise Denied("Akun di luar integrasi")
        if name in NATIVE_ACTIONS or name in NATIVE_STATUS:
            account_id=args.account_id if db.get(EasyBossAccount,args.account_id) else None
            value=execute_native(db,broker,user,name,args)
        elif name in SYNC_TOOLS or name=="easyboss_sync_status":
            account = db.get(EasyBossAccount,args.account_id)
            if not account or account.state!="active" or not account.read_enabled:
                raise Denied("Akun tidak tersedia")
            account_id=account.id
            if name=="easyboss_sync_status":
                value={"datasets":[status_view(x) for x in db.scalars(select(SyncDataset).where(SyncDataset.account_id==account.id))]}
            else:
                if name==SYNC_ORDERS:
                    keys=[f"orders:{args.platform}",f"orders:{args.platform}:waitProcess"]
                elif name==SYNC_STORES:
                    keys=[f"stores:{args.platform}"]
                elif name==SYNC_TRACKING:
                    keys=[f"tracking:{v}" for v in (("normal","pause") if args.status=="all" else (args.status,))]
                else:
                    keys=[f"products:{args.platform}:{v}" for v in (("onsale","offline") if args.status=="all" else (args.status,))]
                if not all(eligible(db,account_id,k) for k in keys):
                    raise Denied("Layanan sinkronisasi tidak aktif")
                value={"datasets":[status_view(enqueue(db,account_id,k)) for k in keys],
                       "source":"EasyBoss","destination":"Seller","marketplace_modified":False}
        elif name=="easyboss_search_product_catalog":
            from seller.product_catalog import search_snapshot
            account=db.get(EasyBossAccount,args.account_id)
            if not account or account.state!="active" or not account.read_enabled:
                raise Denied("Akun tidak tersedia")
            account_id=account.id
            try:
                value=search_snapshot(db,account_id,None,args.platform,args.status,args.store_id,
                                      args.keyword,args.search_by,args.page,args.page_size,args.native_status)
            except HTTPException as exc:
                raise ProductDenied(str(exc.detail)) from None
        elif name=="easyboss_ui_information":
            from seller.ui_information import ui_information
            value=ui_information()
        elif name=="easyboss_capability_inventory":
            from seller.capability_inventory import inventory
            value=inventory()
        elif name=="easyboss_get_tracking":
            account_id=args.account_id if db.get(EasyBossAccount,args.account_id) else None
            value=run_account(db,broker,args.account_id,"tracking_detail",args.model_dump(exclude={"account_id"}))
        elif name in ORDER_ACTIONS:
            value=execute(db,broker,user,ORDER_ACTIONS[name],args,channel="mcp")
        elif name in (PRODUCT_DETAIL, PRODUCT_WRITE, PRODUCT_TITLE, PRODUCT_ATTRIBUTE):
            value=execute_product(db,broker,user,args,write=name in (PRODUCT_WRITE,PRODUCT_TITLE,PRODUCT_ATTRIBUTE),channel="mcp")
        elif name=="easyboss_list_accounts":
            value={"accounts": [account_status(db, scoped_account)] if scoped_account else list_accounts(db)}
        elif name=="easyboss_catalog_search":
            query=args.query.casefold()
            matches=[metadata(k) for k,b in CATALOG.items() if query in (k+" "+b.path+" "+b.domain+" "+b.description).casefold()]
            value={"observed":351,"runtime_bindings":len(CATALOG),"matches":matches[args.offset:args.offset+args.limit],
                   "total":len(matches),"held_capabilities":["collect_box_populated_live_detail_validation","collect_box_scrape","collect_box_edit_other_mutations"]}
        elif name=="easyboss_catalog_get":
            if args.endpoint_id not in CATALOG:
                raise Denied("Endpoint tidak diizinkan")
            value=metadata(args.endpoint_id)
        else:
            account_id=args.account_id if db.get(EasyBossAccount,args.account_id) else None
            if name=="easyboss_readonly_xhr_query":
                key,params=args.endpoint_id,args.arguments
                if key=="_automation_orders":
                    raise Denied("Endpoint internal")
            else:
                key="products_"+args.platform if name in ("easyboss_list_products","easyboss_get_product_detail") else "drafts_"+args.platform if name=="easyboss_native_list_drafts" else "draft_counts_"+args.platform if name=="easyboss_native_draft_counts" else ROUTES[name]
                params=args.model_dump(exclude={"account_id","item_id"})
            if key!="status" or name!="easyboss_account_status":
                resolve(key,params)
            value=run_account(db,broker,args.account_id,key,params)
            if key!="stores":
                from seller.store_directory import filter_response
                value=filter_response(db,args.account_id,params.get("platform"),value)
            if name=="easyboss_get_product_detail":
                matches=[p for p in value["products"] if args.item_id in (str(p.get("itemId","")),str(p.get("platformItemId","")))]
                if len(matches)>1:
                    raise Denied("ID produk ambigu")
                value={"product":matches[0] if matches else None,"found":bool(matches),"searched_page":args.page,
                       "total":value["total"],"detail_level":"list_projection","complete":False}
        db.refresh(user)
        if not user.active or user.role!="super_admin":
            raise Denied("Akses telah dicabut")
        outcome="ok"
        value=jsonable_encoder(value)
        result={"content":[{"type":"text","text":json.dumps(value,ensure_ascii=False,allow_nan=False)}],"structuredContent":value}
        if name in (PRODUCT_WRITE,PRODUCT_TITLE,PRODUCT_ATTRIBUTE) and not args.dry_run and any(o["status"] not in ("applied","unchanged") for o in value["outcomes"]):
            result["isError"]=True
            outcome="failed"
        return result
    except ShippingResultError as e:
        outcome="failed"
        return {"isError":True,"content":[{"type":"text","text":str(e)}]}
    except (OrderNotFound, ShippingInputError, ProductDenied) as e:
        return {"isError":True,"content":[{"type":"text","text":str(e)}]}
    except ValidationError as e:
        # Field names only; never echo caller-supplied values.
        fields=", ".join(sorted({".".join(map(str,x["loc"])) or "argumen" for x in e.errors()}))
        hint="Gunakan ID string itemId, shopId, platformSkuId atau itemSkuId dari easyboss_list_products/detail." if name in (PRODUCT_DETAIL,PRODUCT_WRITE,PRODUCT_TITLE,PRODUCT_ATTRIBUTE) else "Semua ID harus berupa string persis seperti pada easyboss_list_orders."
        return {"isError":True,"content":[{"type":"text","text":"Argumen tidak valid ("+fields+"). "+hint}]}
    except Denied:
        return {"isError":True,"content":[{"type":"text","text":"Tool, akun, atau parameter tidak diizinkan."}]}
    except BrokerError:
        outcome="failed"
        return {"isError":True,"content":[{"type":"text","text":"Hasil EasyBoss tidak terverifikasi. Periksa status sebelum mengulang."}]}
    except OperationalError:
        # Database lock wait or timeout: fail fast instead of queueing behind another call.
        db.rollback()
        outcome="failed"
        return {"isError":True,"content":[{"type":"text","text":"Akun sedang sibuk; coba lagi sebentar lagi."}]}
    finally:
        audit(db,user.id,operation,outcome,account=account_id,channel="mcp")
        db.commit()

@asynccontextmanager
async def lifespan(app):
    if os.getenv("DATABASE_URL") or os.getenv("SECRET_ENCRYPTION_KEY"):
        configure(app)
    yield

app=FastAPI(title="EasyBoss MCP",docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
app.include_router(router)

@app.middleware("http")
async def boundary(request,call_next):
    host=request.headers.getlist("host")
    origin=request.headers.getlist("origin")
    path=request.url.path
    if host!=["easyboss-mcp.ampelkuning.com"] or len(origin)>1 or (request.url.query and path!="/oauth/authorize"):
        return error("access_denied",403)
    allowed=ISSUER if path=="/oauth/authorize" else "https://chatgpt.com"
    if origin and origin[0]!=allowed:
        return error("access_denied",403)
    if request.method=="OPTIONS" and origin and path!="/oauth/authorize":
        res=Response(status_code=204)
        res.headers["Access-Control-Allow-Methods"]="GET, POST, DELETE, OPTIONS"
        res.headers["Access-Control-Allow-Headers"]="Authorization, Content-Type, Accept, MCP-Protocol-Version, MCP-Session-Id"
    else:
        res=await call_next(request)
    if origin and path!="/oauth/authorize":
        res.headers["Access-Control-Allow-Origin"]=origin[0]
        res.headers["Access-Control-Expose-Headers"]="WWW-Authenticate, MCP-Protocol-Version"
        res.headers["Vary"]="Origin"
    res.headers["Cache-Control"]="no-store"
    res.headers["Referrer-Policy"]="same-origin" if path=="/oauth/authorize" else "no-referrer"
    res.headers["Content-Security-Policy"]="default-src 'none'; form-action 'self' https://chatgpt.com; frame-ancestors 'none'; base-uri 'none'"
    res.headers["X-Content-Type-Options"]="nosniff"
    return res

@app.api_route("/mcp",methods=["POST","GET","DELETE"])
async def mcp(request:Request,db:DB=Depends(db_dep)):
    # Blocking DB work stays off the event loop so /health and other requests always answer.
    user=await run_in_threadpool(principal,request,db)
    if request.method!="POST":
        # Stateless HTTP has no session or server-initiated stream.
        return Response(status_code=405,headers={"Allow":"POST"})
    if request.headers.get("content-type","").split(";")[0]!="application/json":
        return Response(status_code=415)
    version=request.headers.get("mcp-protocol-version","2025-03-26")
    if version not in VERSIONS:
        return Response(status_code=400)
    try:
        raw=await bounded_body(request,MAX_BASE64+8192 if request.state.mcp_scope==SCOPE else 16384)
        p=json.loads(raw)
        if len(raw)>16384 and (not isinstance(p,dict) or p.get("method")!="tools/call" or not isinstance(p.get("params"),dict) or p["params"].get("name") not in (IMPORT_TOOL,PO_IMPORT_TOOL)):
            raise HTTPException(413,"Permintaan terlalu besar")
    except (ValueError,UnicodeError):
        return JSONResponse({"jsonrpc":"2.0","id":None,"error":{"code":-32700,"message":"Parse error"}},400)
    if not isinstance(p,dict) or p.get("jsonrpc")!="2.0" or not isinstance(p.get("method"),str):
        return JSONResponse({"jsonrpc":"2.0","id":None,"error":{"code":-32600,"message":"Invalid request"}},400)
    method=p["method"]
    if "id" not in p:
        return Response(status_code=202)
    rid=p["id"]
    if type(rid) not in (int,str):
        return JSONResponse({"jsonrpc":"2.0","id":None,"error":{"code":-32600,"message":"Invalid request"}},400)
    params=p.get("params",{})
    def rpc_error(code,msg):
        return JSONResponse({"jsonrpc":"2.0","id":rid,"error":{"code":code,"message":msg}})
    if not isinstance(params,dict):
        return rpc_error(-32602,"Invalid params")
    if method=="initialize":
        proposed=params.get("protocolVersion")
        result={"protocolVersion":proposed if proposed in VERSIONS else VERSIONS[0],
                "capabilities":{"tools":{"listChanged":False}},
                "serverInfo":{"name":"EasyBoss MCP","version":"0.1.0"},
                "instructions":"Pilih account_id dan store_id secara eksplisit untuk aksi pesanan. Tulis hanya jika diizinkan Super Admin, dry_run=false, confirm=true, dan intent_token dari dry run dengan parameter identik. Kontrak yang belum terbukti ditolak."}
    elif method=="ping":
        result={}
    elif method=="tools/list":
        result={"tools":directory(request.state.mcp_scope)}
    elif method=="tools/call":
        name=params.get("name")
        if not isinstance(name,str):
            name=""
        result=await run_in_threadpool(invoke,db,request.app.state.broker,user,name,params.get("arguments",{}),request.state.mcp_scope)
    else:
        return rpc_error(-32601,"Method not found")
    return JSONResponse({"jsonrpc":"2.0","id":rid,"result":result})

@app.get("/health")
async def health():
    return {"status":"ok"}
