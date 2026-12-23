# Tahap 6 — Standardisasi UI/UX
Base produksi: PR #30, 47fd583b3afa8a55c1139988314ec0b1dd8f5e9a.

Audit langsung: navigasi SA pada 15 halaman, lebar 1366, 412 dan 320 px; tidak ada overflow viewport dalam pemeriksaan awal. Desktop Pesanan sebelumnya menggunakan tabel dengan sebagian atribut dan menyembunyikan ringkasan; CSS desktop filter juga tertimpa aturan mobile. Sinkronisasi menampilkan 17 panel panjang tanpa filter; billing dan monitor bertumpuk vertikal di desktop. Perbaikan:
- Pesanan menggunakan satu komponen OrderCard yang sama untuk desktop dan mobile, tanpa mengubah OrderCard.tsx, Pesanan.tsx, Tracking.tsx atau aturan CSS mobile yang sudah disetujui. Desktop grid adaptif, ringkasan dan filter desktop; label Lacak Pengiriman tetap mengikuti canTrackOrder dan tidak ditambah ke status lain.
- Navigasi desktop dikelompokkan tanpa mengubah menu, akses atau navigasi bawah mobile; header pengelolaan tidak salah menyatakan baca saja bagi SA.
- Panel, filter dan grid responsif untuk katalog, sinkronisasi, monitoring dan billing. Filter lokal dataset dan status, ringkasan, empty/loading/error state. Pengamanan offline untuk antrean tracking dan billing.
- Bahasa visual yang ada: Inter, amber/netral, status semantik, mode gelap, target kontrol, akses keyboard dan fokus. Tidak menambah font/tema eksternal. Tidak mengubah API, ERP, harga, aturan bisnis, drop-off atau auto-cancel.
- Kriteria rilis: tes frontend dan CI penuh SQLite/PostgreSQL, pemeriksaan visual/geometri live 320/412/1366, kesetaraan atribut/action desktop-mobile, backup serta deployment GIO. Desktop merupakan implementasi berdasarkan parity, bukan klaim persetujuan visual dari pemilik.
