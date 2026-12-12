# Tahap 1D — Dashboard Seller Ampel Kuning

Baseline: e7b682aafc54f4ba825bedf7d4d11433c2cbbc0b (Tahap 1C, main).

## Implementasi
- React 19, Vite, TypeScript, Tailwind; antarmuka Indonesia, tema slate/obsidian dan amber, light/dark persisten, ornamen geometris, sidebar desktop, navigasi bawah dan kartu mobile. Tidak mengambil tema ERP.
- Login, Sign Up, tambahan akun melalui antrean, switcher satu akun eksplisit, Beranda, Toko, Pesanan, Produk & Stok, Collect Box, Laporan, Pengaturan, manajemen staf dan panel khusus Super Admin. Panel admin mengelola persetujuan, user, flag akun, audit dan status OAuth lokal. Tidak ada mutasi bisnis EasyBoss.
- REST cookie-authenticated: GET /api/accounts; GET /api/dashboard/{summary,stores,orders,products,collect-box,reports}; detail orders/{order_id} dan products/{product_id}. PATCH /api/admin/users/{id}; GET /api/admin/mcp-status. Memakai ulang run_account dan binding Tahap 1C; RBAC per akun, menu dan toko, proyeksi respons tanpa kredensial, Cache-Control no-store, audit metadata. Tidak ada agregasi antar akun.
- Untuk staf terbatas toko: hanya baris dengan shopId yang diizinkan; total/petunjuk pagination akun disembunyikan, data tanpa shopId tidak ditampilkan. Collect Box dan laporan agregat ditolak. Pengaturan staf memakai ID toko opsional dan grants Tahap 1B. Izin write akun merupakan konfigurasi, tidak membuka mutasi bisnis. Super Admin tidak dapat dinonaktifkan dari UI/API panel; pendaftaran belum disetujui tidak dapat diaktifkan lewat toggle user.
- Manifest standalone, favicon, 192/512/maskable icons, service worker shell dan aset statis, pengaturan izin Web Notification API. Tidak cache API, kredensial atau data akun; offline hanya shell. Notifikasi belum berupa layanan push server.

## Aset resmi
Sembilan file dari sm85-code/erp-ampelkuning/apps/frontend/public, dipilih mengikuti LogoApp.tsx. Git blob SHA sumber dan salinan identik untuk wordmark-abu-240/720.png, wordmark-putih-240/720.png, favicon.ico, icon-192.png, icon-512.png, icon-maskable-512.png, apple-touch-icon.png. Dimensi 192x192, 512x512, maskable 512x512 diperiksa. Tidak ada aset logo buatan ulang.

## Verifikasi aktual lokal di Gio
Checkout sementara /tmp, container sekali pakai, database PostgreSQL test terisolasi (tanpa port/volume produksi), SQLite. Tidak mengakses .env asli atau kredensial produksi, tidak menghubungi EasyBoss langsung.
- pytest -q --cov=seller --cov-fail-under=100 --cov-report=term-missing: **123 passed, 1 dependency deprecation warning, 159.23 s, statement coverage 100.00% (1591/1591)**. Mencakup regresi 1A–1C, migration upgrade/downgrade SQLite + PostgreSQL, autentikasi, account/menu/store RBAC, detail proyeksi, kuota, laporan, kegagalan sumber, quarantine, admin control. Container dan network test dibersihkan.
- Node 22 disposable container: npm ci; npm run typecheck; npm test (**7/7 tests passed**); npm run build sukses. Pengujian komponen: light/dark, login, signup, switcher, route guard super admin untuk admin/staf, manifest dan eksklusi cache API. Audit dependency runtime npm audit --omit=dev: 0 vulnerabilities. Build output JS 215.01 kB (gzip 67.67 kB), CSS 13.42 kB (gzip 3.79 kB).
- GitHub Actions workflow test.yml ditambah job frontend (npm ci, typecheck, test, build); hasil CI wajib diperiksa dari commit aktual setelah push.

## Batasan dan keputusan untuk Tahap 1E
- Seluruh pengujian upstream menggunakan fixture/MockTransport; tidak membuktikan kontrak EasyBoss live, instalasi PWA pada perangkat nyata, interoperabilitas ChatGPT atau DNS/TLS/ingress. Tidak ada deploy maupun perubahan DNS/container produksi.
- Detail pesanan adalah pencarian nomor persis dengan proyeksi daftar; detail produk hanya berdasarkan ID dalam halaman hasil pencarian. Pencarian nomor pesanan parsial terbatas pada halaman, pencarian produk mengikuti kontrak 1C. Collect Box hanya sumber/kapasitas/kuota, bukan daftar item. Jangan mengarang endpoint atau mengklaim detail lengkap.
- Data staf dengan pembatasan toko tidak memiliki total lintas toko, pagination dapat menghasilkan halaman kosong, dan produk tanpa shopId yang terbukti disembunyikan. Agregat toko terbatas ditahan sampai tersedia kontrak server-side yang aman. Tidak tersedia mode gabungan akun. Akun aktif tanpa sesi dilaporkan tidak tersedia; pemulihan akun expired/quarantined memerlukan prosedur verifikasi terpisah.
- Tahap 1E perlu serving static dist dan proxy /api/* same-origin HTTPS, backend Secure cookie dan ingress terpisah MCP, pengujian browser nyata, kontrak live yang disanitasi, mekanisme pemulihan sesi, hardening/rate limit/egress, dan validasi ChatGPT OAuth/MCP. PWA push delivery bukan bagian tahap ini.
