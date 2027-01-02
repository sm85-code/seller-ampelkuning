# Panduan desain editor produk Seller

## Tujuan

Editor menampilkan data produk yang sudah ada agar operator dapat mengubah bagian yang tepat. Alur utama mengikuti prinsip formulir edit produk Shopee di HP. Data marketplace dan izin akun tetap menjadi sumber kebenaran.

## Referensi

- [Style UI](https://style.ai.id/) digunakan sebagai direktori referensi.
- [shadcn/ui](https://ui.shadcn.com/) menjadi referensi pola formulir dan navigasi. Komponen yang ada di Seller tetap digunakan.
- [Design.md](https://style.ai.id/design-md) menjadi referensi cara mendokumentasikan aturan desain.

## Tampilan

- Gunakan warna, tipografi, batas, dan tema terang/gelap dari token Seller yang sudah ada.
- Desktop menampilkan navigasi bagian dan satu panel aktif. HP menampilkan daftar bagian berkelompok dengan ringkasan nilai, lalu membuka satu formulir dengan tombol kembali ke daftar. COD dipisahkan dari preorder. Jika EasyBoss tidak mendukung COD pada platform, tampilkan keterangan batasan tanpa mengarang status.
- Foto ditampilkan dalam grid ringkas. Pilih foto untuk mengganti atau mengatur posisinya. Kontrol penghapusan berada di bagian pengaturan foto terpilih.
- Tampilkan nilai saat ini pada input. Nilai yang belum tersedia ditandai secara jelas. Pertahankan nilai nol yang sah.
- Untuk pengaturan dengan beberapa operasi, tampilkan ringkasan nilai dan satu formulir aktif. Pertahankan draf ketika berpindah bagian.
- Hindari animasi dekoratif, latar shader, dan komponen baru yang menambah beban halaman operasional.

## Perilaku

- Muat pilihan kategori dan logistik ketika bagian terkait dibuka.
- Tampilkan pratinjau sebelum perubahan dikirim. Pertahankan pemeriksaan izin, validasi, dan konfirmasi marketplace yang sudah ada.
- Jangan kirim nilai yang tidak berubah untuk harga dan stok.
- Gunakan label yang dapat dibaca pembaca layar, fokus keyboard yang terlihat, dan tata letak tanpa gulir horizontal.

## Verifikasi

Uji nilai awal, stok nol, pergantian bagian, draf, pratinjau, hak akses, dan tampilan pada lebar HP serta desktop. Perubahan nyata pada produk harus mengikuti alur konfirmasi yang sudah berlaku.
