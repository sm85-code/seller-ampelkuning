# Notifikasi Perangkat Seller (Web Push)

- Perangkat mendaftar dari Pengaturan > Notifikasi Perangkat. Subscription disimpan terenkripsi, dengan identitas user dan cookie perangkat HttpOnly/Secure/SameSite=Strict. Tidak menggunakan kredensial EasyBoss atau data ERP.
- Sinkronisasi pesanan sukses membandingkan nomor order dalam akun, marketplace dan toko. Baseline awal tiap dataset tidak mengirim notifikasi historis. Dataset all dan waitProcess berbagi deduplikasi; perubahan status/paket tidak dihitung sebagai order baru.
- Pengiriman melalui antrean database setelah transaksi snapshot berhasil. Izin baca orders per akun/toko diperiksa saat antre dan saat kirim. Isi hanya marketplace, nama toko dan jumlah order baru; tidak berisi alamat/nama pembeli atau nilai transaksi.
- Pengiriman dicoba maksimal tiga kali pada kegagalan sementara, kedaluwarsa setelah satu jam. Subscription 404/410 dibuang. Logout menghapus subscription perangkat; perangkat lain tidak terpengaruh.
- Tombol Tes Notifikasi mengirim pesan Web Push asli dari server, bukan local Notification API. Respons accepted berarti push service menerima permintaan. Tag tes unik dikembalikan ke UI; UI memeriksa notifikasi nyata dari Service Worker pada perangkat yang sama selama maksimal 20 detik. Jika belum terlihat, status tetap belum terverifikasi. Browser yang menolak izin push atau gagal menghubungi push service tidak boleh dilaporkan berhasil. Gunakan profil browser biasa, bukan profil privat/headless yang tidak mendukung push. Subscription lokal tanpa registrasi server dapat dinonaktifkan dan dibuat ulang.

## Konfigurasi produksi

Simpan SELLER_VAPID_PRIVATE_KEY (base64url tanpa padding, scalar P-256 32 byte) di file .env lokal Gio, mode 0600, tidak masuk Git. SELLER_VAPID_SUBJECT adalah URL HTTPS atau alamat mailto kontak operator. Public key diturunkan otomatis dan hanya public key dikirim ke browser. Pertahankan private key yang sama lintas deploy; rotasi membutuhkan registrasi ulang perangkat. Gunakan backup database dan migrasi 0014_web_push sebelum menjalankan worker versi baru.

Provider yang didukung: Chrome/Chromium (FCM; host jmt17.google.com dibatasi pada /fcm/send/ untuk kanal non-stable resmi Chromium), Firefox (Mozilla Push), Safari PWA (Apple Web Push). Perangkat harus mengizinkan notifikasi dan browser harus dapat mendaftarkan subscription. Tes akhir: buka Seller PWA di perangkat, Pengaturan, Aktifkan Notifikasi, Tes Notifikasi. Periksa notifikasi OS, kemudian buka notifikasi untuk menuju halaman Pesanan.
