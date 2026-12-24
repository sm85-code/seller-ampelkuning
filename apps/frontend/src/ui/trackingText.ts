// Translate verified courier phrases without altering the stored source event.
const phrases:[RegExp,string][]=[
 [/Your package has been collected by our carrier in ([^.\n]+(?:\.[^.\n]+)*?)\.(?=\s|$)/gi,'Paket telah dijemput kurir kami di $1.'],
 [/Your package has arrived at the delivery hub in ([^.\n]+(?:\.[^.\n]+)*?)\.(?=\s|$)/gi,'Paket tiba di pusat pengantaran di $1.'],
 [/Your package has been collected by our carrier\.?/gi,'Paket telah dijemput kurir kami.'],
 [/Your package has arrived at the delivery hub\.?/gi,'Paket tiba di pusat pengantaran.'],
 [/Your package has arrived at the sorting center in ([^.\n]+(?:\.[^.\n]+)*?)\.(?=\s|$)/gi,'Paket tiba di pusat sortir di $1.'],
 [/Your package has left the sorting center in ([^.\n]+(?:\.[^.\n]+)*?)\.(?=\s|$)/gi,'Paket telah berangkat dari pusat sortir di $1.'],
 [/Your package has been returned to the seller in ([^.\n]+(?:\.[^.\n]+)*?)\.(?=\s|$)/gi,'Paket telah dikembalikan kepada penjual di $1.'],
 [/Your package is being returned to the seller in ([^.\n]+(?:\.[^.\n]+)*?)\.(?=\s|$)/gi,'Paket sedang dikembalikan kepada penjual di $1.'],
 [/Your package has arrived at the sorting center\.?/gi,'Paket tiba di pusat sortir.'],
 [/Your package has left the sorting center\.?/gi,'Paket telah berangkat dari pusat sortir.'],
 [/Your package is out for delivery\.?/gi,'Paket sedang diantar oleh kurir.'],
 [/Your package has been delivered\.?/gi,'Paket telah diterima.'],
 [/Your package delivery was canceled\.?/gi,'Pengiriman paket dibatalkan.'],
 [/Your package has been picked up\.?/gi,'Paket telah dijemput kurir.'],
 [/Your package is ready for pickup\.?/gi,'Paket siap diambil.'],
 [/Your package is on its way\.?/gi,'Paket sedang dalam perjalanan.'],
 [/Your package delivery has failed\.?/gi,'Pengiriman paket gagal.'],
 [/Your package has been returned to the seller\.?/gi,'Paket telah dikembalikan kepada penjual.'],
 [/Your package is being returned to the seller\.?/gi,'Paket sedang dikembalikan kepada penjual.'],
 [/Recipient:\s*Customer\b/gi,'Penerima: Pembeli'],
 [/Recipient:\s*Others\b/gi,'Penerima: Orang lain'],
 [/Recipient:\s*Receptionist\b/gi,'Penerima: Resepsionis'],
 [/Recipient:\s*Family member\b/gi,'Penerima: Anggota keluarga'],
 [/Recipient:\s*Mail room\b/gi,'Penerima: Ruang penerimaan surat'],
 [/Recipient:\s*Security\b/gi,'Penerima: Petugas keamanan'],
 [/Recipient:/gi,'Penerima:'],
]
// Preserve native option values and carrier names; only translate display labels.
export function courierText(value:unknown):string{
 if(value==null)return '—'
 return String(value).replace(/\b(?:pick[ -]?up)\s*:/gi,'Penjemputan:').replace(/\bdrop[ -]?off\s*:/gi,'Antar ke titik serah:').replace(/\bdelivery\s*:/gi,'Pengantaran:')
}
export function trackingText(value:unknown):string{
 if(typeof value!=='string'||!value.trim())return '—'
 return phrases.reduce((text,[pattern,replacement])=>text.replace(pattern,replacement),value)
}
