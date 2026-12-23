# Roadmap komersialisasi Seller — keputusan pemilik 23 Desember 2026

Tahap pengembangan bukan nomor PR GitHub. Ini roadmap lanjutan sistem yang sudah ada, bukan penulisan ulang.

## Lima aturan final (mengikat seluruh tahap)
1. Produksi tetap di GIO (103.196.152.227), `seller.ampelkuning.com`; tidak pindah ke Hostinger VPS sebelum sistem stabil dan migrasi diperintahkan.
2. Tahap 5 memakai verifikasi pembayaran manual oleh Super Admin; Super Admin menentukan lunas/belum lunas, masa aktif, aktivasi, perpanjangan dan penangguhan. Tidak ada payment gateway pada tahap ini.
3. Seller independen dan bersumber dari EasyBoss; tidak ada integrasi, dependensi, atau pertukaran data dengan ERP Ampel Kuning. Kunci entitlement ERP lama bukan fitur aktif dan tidak menjadi target implementasi.
4. EasyBoss Tools MCP eksklusif Super Admin. Target cakupan semua fitur yang memang dapat diakses pengguna ketika login EasyBoss, termasuk sinkron pesanan/produk, pelacakan, dan aksi operasional. Inventaris kemampuan berdasarkan UI nyata, kontrak endpoint dan izin akun; binding bertipe, verifikasi akun/toko, audit, dry run dan konfirmasi untuk perubahan sensitif. Tidak ada endpoint mentah bebas atau aksi yang tidak terverifikasi. Fitur yang belum terbukti harus dinyatakan belum didukung.
5. Pertahankan persetujuan Super Admin untuk pendaftaran akun EasyBoss, pengiriman default drop-off kecuali Lazada (mengikuti kontrak provider Lazada), dan larangan pembatalan pesanan otomatis. Jika drop-off tidak tersedia, jangan diam-diam mengganti pickup; minta pilihan eksplisit pengguna. Implementasi saat ini masih mempunyai default platform_default pada pilihan pengiriman; perbaiki kebijakan tersebut di Tahap 3 setelah verifikasi kontrak, bukan melalui aksi otomatis pada pesanan produksi.

## Tahapan dan kriteria rilis
| Tahap | Ruang lingkup |
|---|---|
| 1 | Fondasi SaaS: pelanggan, status akun terpisah dari layanan, trial 14 hari setelah persetujuan, paket, entitlement, isolasi akun/staf, MCP SA saja. Pelanggan lama dipertahankan. PR #24 merged; GIO commit 0618df62d8cc3ed28f0bb6db607cf6f0ae8c9266, migrasi 0009, CI 475 lulus/100%, health dan login/panel SA desktop dan mobile terverifikasi. |
| 2 | Mesin sinkronisasi terpusat EasyBoss: antrean persisten, penyimpanan lokal per akun, scheduler dan manual refresh, retry terbatas, deduplikasi, rate limit, monitoring dan kesegaran data; toko, pesanan, produk dan pelacakan sesuai kontrak. MCP SA untuk sinkronisasi; bedakan refresh Seller dari permintaan sinkron marketplace yang benar-benar mengubah upstream. |
| 3 | Pesanan/pengiriman: drop-off default kecuali Lazada, tanpa auto-cancel, pelacakan native EasyBoss Lihat Jalur, monitoring, status, retur, label; perluas MCP SA dengan kontrak aksi terverifikasi. Issue #25. |
| 4 | Produk: katalog, atribut, foto, varian, harga/stok dan sinkronisasi; MCP SA mencakup operasi EasyBoss yang terverifikasi. |
| 5 | Billing manual: paket, invoice, trial, pembayaran, status lunas/belum lunas oleh SA, aktivasi/perpanjangan/penangguhan; tanpa payment gateway dan tanpa integrasi ERP. |
| 6 | UI/UX: desain mobile Pesanan disetujui dan dipertahankan; desktop belum disetujui, atribut/fungsi setara; penambahan mengikuti bahasa visual yang ada. |
| 7 | QA dan kesiapan komunitas: uji keamanan/isolasi, fungsi, regresi, backup/restore, performa dan operasional. Inventaris MCP lengkap dan verifikasi coverage per kemampuan, termasuk domain EasyBoss lain yang tidak dibuka untuk pelanggan Seller. Merge/deploy GIO dan bukti live. |

Tidak ada pembatalan otomatis, tidak ada perubahan harga/stok/pesanan sebagai efek samping refresh baca, dan tidak ada tindakan nyata pada pesanan pelanggan untuk uji coba tanpa izin. Setiap tahap harus melalui pengujian sesuai standar repositori, merge, deploy dan verifikasi live sebelum dinyatakan selesai.
