// Translate verified courier phrases without altering the stored source event.
const phrases:[RegExp,string][]=[
 // Translate the clause and its optional location separately. This preserves
 // abbreviations (Kab., Kota), punctuation, and any additional courier detail.
 [/\b(?:The )?seller (?:has )?dropped[ -]?off (?:your |the )?package (?:to|at|with) (?:our |the )?(?:shipping )?carrier\b/gi,'Penjual telah menyerahkan paket kepada kurir'],
 [/\b(?:The )?seller (?:has )?handed (?:your |the )?package over to (?:our |the )?(?:shipping )?carrier\b/gi,'Penjual telah menyerahkan paket kepada kurir'],
 [/\b(?:The )?seller (?:has )?handed over (?:your |the )?package to (?:our |the )?(?:shipping )?carrier\b/gi,'Penjual telah menyerahkan paket kepada kurir'],
 [/\b(?:The )?seller is preparing (?:your |the )?package,?\s+and will hand it over to (?:our |the )?(?:shipping )?carrier(?: for shipping)?\b/gi,'Penjual sedang menyiapkan paket dan akan menyerahkannya kepada kurir untuk dikirim'],
 [/\b(?:The )?seller is preparing (?:your |the )?package\b/gi,'Penjual sedang menyiapkan paket'],
 [/\b(?:The )?(?:shipping )?carrier is on (?:the|its) way to pick[ -]?up (?:your |the )?package\b/gi,'Kurir sedang menuju lokasi untuk menjemput paket'],
 [/\b(?:The )?(?:shipping )?carrier (?:has )?picked[ -]?up (?:your |the )?package\b/gi,'Kurir telah menjemput paket'],
 [/\b(?:The )?(?:shipping )?carrier (?:has )?collected (?:your |the )?package\b/gi,'Kurir telah menjemput paket'],
 [/\b(Penjual telah menyerahkan paket kepada kurir|Kurir telah menjemput paket) in\b/gi,'$1 di'],
 [/\bDriver(?:'s)? phone number\s*:/gi,'Nomor telepon kurir:'],
 [/\bDelivered to\s*(?=\[)/gi,'Diterima oleh '],
 [/\b(?:Your |The )package (?:has been |was )?delivered to\b/gi,'Paket telah diterima oleh'],
 [/\b(?:Your |The )package (?:has )?arrived at the delivery hub in\b/gi,'Paket tiba di pusat pengantaran di'],
 [/\b(?:Your |The )package (?:has )?left the delivery hub in\b/gi,'Paket telah berangkat dari pusat pengantaran di'],
 [/\b(?:Your |The )package (?:has )?left the delivery hub\b/gi,'Paket telah berangkat dari pusat pengantaran'],
 [/\b(?:Your |The )package is ready for (?:collection|pick[ -]?up)\b/gi,'Paket siap diambil'],
 [/\b(?:Your |The )package is waiting for (?:collection|pick[ -]?up)\b/gi,'Paket menunggu penjemputan'],
 [/\b(?:Your |The )package is (?:in transit|on the way)\b/gi,'Paket sedang dalam perjalanan'],
 [/\b(?:Your |The )package (?:delivery )?(?:was|has been) cancelled\b/gi,'Pengiriman paket dibatalkan'],
 [/\b(?:Your |The )package (?:could not|couldn't) be delivered\b/gi,'Paket belum berhasil diantar'],
 [/\bDelivery attempt failed\b/gi,'Percobaan pengantaran gagal'],
 [/\bDelivery failed\b/gi,'Pengantaran gagal'],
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

// Normalize presentation only; preserve unknown carrier wording and unique
// source fields. The event's own status is independent of current package status.
const eventLabels:Record<string,string>={
 'in transit':'Dalam Perjalanan','intransit':'Dalam Perjalanan','delivered':'Diterima',
 'out for delivery':'Dalam Pengantaran','picked up':'Paket Dijemput','pickup':'Paket Dijemput',
 'arrived at sorting center':'Tiba di Pusat Sortir','arrived at delivery hub':'Tiba di Pusat Pengantaran',
 'delivery failed':'Pengantaran Gagal','returned':'Paket Kembali','waiting for pickup':'Menunggu Penjemputan',
 'shipped':'Dikirim','order created':'Pesanan Dibuat','pending':'Menunggu'
}
function cleanEvent(value:unknown){return typeof value==='string'?value.replace(/\r\n?/g,'\n').replace(/[\t ]+/g,' ').replace(/ *\n */g,'\n').replace(/\n{3,}/g,'\n\n').trim():value==null?'':String(value)}
function translatedEvent(value:unknown){const text=cleanEvent(value);return text?eventLabels[text.toLowerCase().replace(/[_-]+/g,' ')]??trackingText(text):''}
function comparable(value:string){return value.toLocaleLowerCase('id-ID').replace(/[\s.!?;:]+/g,' ').trim()}
export function timelineEvent(event:Record<string,unknown>){
 const heading=translatedEvent(event.title),description=translatedEvent(event.description),status=translatedEvent(event.platformLogisticsStatus)
 // Carrier status codes may be reused at every transit or sorting stop.
 // A descriptive event is the authoritative display text, not its generic code.
 if(description)return {title:'',description,sourceStatus:''}
 const title=heading||status||'Pembaruan Pengiriman'
 const sourceStatus=status&&comparable(title)!==comparable(status)?status:''
 return {title,description:'',sourceStatus}
}
