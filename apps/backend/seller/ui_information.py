"""Read-only information from the verified EasyBoss UI audit; no external navigation."""
AUDIT_DATE="2026-12-11"
INFORMATION=[
    {"page":84,"feature":"PDA","url":"https://www.easyboss.com/warehouse/pda_work","information":"PDA/Android, WeChat Mini Program, perangkat Urovo; tidak membeli perangkat."},
    {"page":116,"feature":"APP","information":"Popover QR untuk PDA/Android dan WeChat Mini Program; QR tidak dipindai."},
    {"page":119,"feature":"Help Center English","url":"https://www.easyboss.com/en-us/help_center/index.html","information":"Video Tutorial, User Guide, Graphic Tutorial, FAQs."},
    {"page":120,"feature":"Help Center Indonesia","url":"https://www.easyboss.com/id/help_center/index.html","information":"Panduan Pengguna, Video Tutorial, Bantuan, Q&A."},
    {"page":122,"feature":"Customer Service","url":"https://www.askchat.com/","information":"Tautan eksternal layanan chat multishop."},
    {"page":123,"feature":"TopWMS","url":"https://www.topwms.com/","information":"Tautan eksternal layanan gudang global."},
]
PARTIAL=[
    {"page":117,"feature":"Language","options":["Simplified Chinese","Traditional Chinese","English","Vietnam","Indonesia","Thai"],"held":"Perubahan bahasa belum memiliki kontrak write terverifikasi."},
    {"page":121,"feature":"Account menu","options":["Harga Pesanan","Toko Otorisasi","Manajemen Akun","Pengaturan Nilai Tukar","Pengaturan Nomor Pajak","Keluar dari Akun","Tampilkan Semua"],"held":"Profil, preferensi, perubahan password belum memiliki kontrak terverifikasi; tidak membuka data sensitif."},
]
ACCOUNT_UNAVAILABLE=[
    {"page":75,"feature":"Source Distribution","reason":"Distribusi Pasokan belum aktif; UI menampilkan Aktifkan Distribusi."},
    {"page":89,"feature":"Push products","reason":"Tidak ada provider gudang pihak ketiga terotorisasi; pengiriman produk tidak tersedia untuk akun yang diaudit."},
    {"page":90,"feature":"Third-party bundle goods","reason":"Tidak ada provider gudang pihak ketiga terotorisasi; pemetaan kombinasi tidak tersedia untuk akun yang diaudit."},
]

def ui_information():
    return {"source":"verified EasyBoss UI audit","observed_on":AUDIT_DATE,"information_only":INFORMATION,"partial_information":PARTIAL,"account_unavailable_observed_on":"2026-12-24","account_unavailable":ACCOUNT_UNAVAILABLE,"external_navigation":False}
