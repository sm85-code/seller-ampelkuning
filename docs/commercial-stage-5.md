# Tahap 5 — Billing manual
Basis produksi PR #29: 33814eb4104fe37939cc2a3653cac03a86e7645b.
- Tidak ada payment gateway, auto-charge, ERP, pemrosesan dana atau perubahan marketplace. Tagihan adalah pencatatan internal.
- Tarif per paket dan periode hari diatur Super Admin; tidak ada tarif/rekening fiktif atau tagihan awal otomatis. Tagihan menyimpan nilai, paket dan tanggal yang disepakati, independen dari perubahan tarif berikutnya.
- Super Admin dapat menandai lunas atau belum lunas, termasuk koreksi status dengan audit. Tidak wajib mengunggah bukti atau memproses pembayaran eksternal. Admin akun hanya melihat tagihan miliknya; staf dan MCP tidak memiliki billing.
- Status pembayaran terpisah dari masa aktif. Penerapan tagihan lunas ke layanan merupakan tindakan eksplisit dan tidak memperpendek masa aktif; Super Admin tetap bisa menetapkan masa aktif, trial, masa tenggang dan penangguhan melalui panel pelanggan. Periode tanggal inklusif WIB; layanan berakhir pukul 00.00 WIB hari berikutnya.
- Migrasi 0011 aditif: tidak mengubah status, trial, paket, atau hak akses pelanggan lama, tidak membuat invoice otomatis.
