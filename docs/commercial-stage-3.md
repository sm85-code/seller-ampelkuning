# Tahap 3 — Pesanan dan logistik
- Melanjutkan main dff178cf, menggunakan sinkronisasi PR #26/#27 dan kontrak pengiriman lama yang sudah diperiksa.
- Kebijakan default Seller: drop-off Shopee/TikTok; Lazada provider platform; pickup harus dipilih eksplisit. Tidak ada fallback pickup otomatis, auto-cancel, ERP, atau perubahan marketplace dalam pengujian.
- Tombol Lacak Pengiriman hanya untuk kartu dalam perjalanan (shipping/partially_shipping); tidak muncul pada belum dikirim, selesai, retur, batal, menunggu penerimaan atau delivered. Sheet memakai endpoint Lihat Jalur terverifikasi; tidak mengubah CSS/layout pokok mobile, tidak melakukan re-query upstream mutatif.
- Pertahankan pembatasan toko/akun, dry run, intent identik, konfirmasi nyata, deduplikasi, label dan audit.
