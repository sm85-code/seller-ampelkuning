# Bukti Tahap 3 — PWA, Staf & Akses, Riwayat Aksi

Dasar: `67bcff487b983776d510f1d45ab595225632f301`. PR #8, cabang `feature/stage-3-dashboard-staff`, tanpa merge/deploy.

## Perubahan
- Migrasi aditif 0007: konteks audit, indeks, dan waktu login terakhir; downgrade hanya membuang perubahan 0007.
- Riwayat aksi dengan filter, cakupan per peran, asal Dashboard/ChatGPT/Sistem dan tab perubahan tercatat.
- Beranda lintas platform, kegagalan parsial, angka agregat tidak bocor kepada staf terbatas toko.
- Grant per akun (bentuk lama tetap diterima), validasi read/write, perubahan password staf dan pencabutan sesi lain.
- UI Bahasa Indonesia, format WIB/Rupiah, navigasi, akun, persetujuan, preset staf, konfirmasi, pesan ramah, PWA shell dan pintasan.

## Endpoint baru (contoh sintetis)
- GET /api/dashboard/overview?account_id=A: account.connection, platforms (shopee/tiktok/lazada), totals, write_mode, scope_filtered, generated_at. Jika agregat tidak dapat diverifikasi, nilainya null.
- GET /api/activity?channel=mcp&category=tulis&page=1&page_size=25: items, total, page, page_size, actors, accounts. Contoh item: {"channel":"mcp","channel_label":"ChatGPT","operation":"product_price","operation_label":"Ubah harga produk","target_id":"P1","detail":{"before":100,"after":135},"created_at":"2026-12-12T11:00:00Z"}. Query juga menerima actor_id, account_id, outcome, operation, date_from, date_to, include_reads.
- GET /api/activity/changes?page=1&page_size=25: items, total, page, page_size. Contoh item: {"type":"produk","target":"P1","kind":"price","status":"applied","before":{"SKU":100},"after":{"SKU":135}}.
- POST /api/auth/change-password: current_password dan new_password (minimal 12 karakter); respons sukses tanpa password. Khusus staf; sesi lain dicabut.
- POST /api/staff dan PATCH /api/staff/{id}: menerima grant baru per_account. Contoh pembuatan: {"full_name":"Staf Uji","email":"staff@example.invalid","password":"synthetic-example","per_account":[{"easyboss_account_id":"A","store_ids":["S1"],"permissions":{"orders":["read","write"]}}]}. PATCH menerima per_account di dalam grants. Bentuk lama tetap kompatibel.

## Matriks akses
| Aksi | Super Admin | Admin Akun | Staf |
|---|---|---|---|
| Baca dashboard | semua akun aktif yang mengizinkan baca | akun sendiri | akun/toko/menu yang diberikan |
| Tulis pesanan/produk | akun aktif write_enabled | akun sendiri write_enabled | read+write menu, toko diizinkan, akun write_enabled |
| Manajemen staf | semua | staf dan akun sendiri | tidak |
| Persetujuan, izin akun global, log teknis | ya | tidak | tidak |
| Riwayat aktivitas | semua | akun/staf sendiri | pelaku sendiri |
| Perubahan tercatat | semua | akun sendiri | intent yang dapat dikaitkan dengan pelaku sendiri dan grant toko |
| Ubah password mandiri | tidak | tidak | ya |
| OAuth/MCP (15 baca + 2 tulis) | ya, sesuai scope dan izin akun | tidak | tidak |

Seluruh mutasi marketplace tetap wajib pratinjau, intent_token identik dan confirm=true. Intent lama tanpa atribusi yang dapat dibuktikan tidak diberikan kepada staf. Tidak ada kredensial atau token intent dalam konteks audit baru.

## Migrasi lama
Enam Git blob pada dasar dan cabang fitur sama persis. Test `test_legacy_migrations_immutable` memeriksa SHA-256 dari bytes dasar; tidak ada perubahan file 0001–0006.
- 0001: 4e54f37a6fb4a8a2331103f11375ecb50b43eacd
- 0002: 24605c3f9c17f94784ccd90c0aa46ed8f0c37f1f
- 0003: bccecb2c7e8d2b38f81af5cd4c88e150b0332901
- 0004: 0370935af2728b0de7b6c8f1c0d1fcac3563fded
- 0005: add8ef9daa95d05fdb7ba6cfe2d86cba58b53855
- 0006: 58bd278bdf3df6c93e5ee7a19347a96273fa2a40

## Verifikasi
Checkpoint e9192f0: [backend](https://github.com/sm85-code/seller-ampelkuning/actions/runs/48969858371/job/150617959448) 249 passed, 1 skipped, 100.00% coverage; [frontend](https://github.com/sm85-code/seller-ampelkuning/actions/runs/48969858371/job/150617959670) typecheck, 20 tes, build sukses. CI final untuk perubahan setelah checkpoint: lihat checks pada [PR #8](https://github.com/sm85-code/seller-ampelkuning/pull/8/checks). Gunakan workflow asli, tanpa dependency baru.

Perintah reproduksi: dari apps/backend, `pytest -q --cov=seller --cov-fail-under=100 --cov-report=term-missing` dengan STAGE1A_TEST_DATABASE_URL untuk PostgreSQL; dari apps/frontend, `npm ci && npm run typecheck && npm test && npm run build`.

## Batasan dan rollback
Tes memakai fixture sintetis, bukan akun nyata. Live EasyBoss dan deployment Gio tidak dilakukan. Screenshot browser 360x740/1280x800 belum dilampirkan; lingkungan lokal tidak dapat mengambil repo via DNS. Verifikasi visual dan status toko upstream live menjadi bagian review sebelum deployment. Rollback setelah deployment kelak: kembalikan aplikasi dan downgrade Alembic ke 0006; metadata audit 0007 akan hilang, tabel lama tetap ada. Jangan menjalankan rollback produksi tanpa persetujuan pemilik.
