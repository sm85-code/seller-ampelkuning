/* Cache only anonymous static shell, never authenticated data. */
const CACHE='seller-shell-push-v5';
self.addEventListener('install',event=>event.waitUntil((async()=>{
 const cache=await caches.open(CACHE);
 const shell=await fetch('/',{cache:'reload',credentials:'omit'});
 if(!shell.ok)throw new Error('Shell tidak tersedia');
 const html=await shell.clone().text();
 const assets=[...html.matchAll(/(?:src|href)="(\/assets\/[^"<>]+)"/g)].map(m=>m[1]);
 await cache.addAll([...new Set([...assets,'/manifest.webmanifest','/icon-192.png?v=2','/icon-512.png?v=2','/icon-maskable-192.png?v=2','/icon-maskable-512.png?v=2','/favicon.ico','/apple-touch-icon.png?v=2','/wordmark-abu-240.png','/wordmark-putih-240.png','/wordmark-abu-720.png','/wordmark-putih-720.png','/ornament.svg'])]);
 await cache.put('/',shell);
 await self.skipWaiting();
})()));
self.addEventListener('activate',event=>event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(key=>key.startsWith('seller-shell-')&&key!==CACHE).map(key=>caches.delete(key)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',event=>{
 const req=event.request,url=new URL(req.url);
 if(req.method!=='GET'||url.origin!==self.location.origin||url.pathname.startsWith('/api')||url.pathname.startsWith('/oauth')||url.pathname.startsWith('/mcp'))return;
 if(req.mode==='navigate'){event.respondWith(fetch(req).catch(()=>caches.match('/')));return;}
 if(!/^\/(assets\/|wordmark-|icon-|favicon\.|apple-touch-icon|ornament\.svg|manifest\.webmanifest)/.test(url.pathname))return;
 event.respondWith(caches.open(CACHE).then(async cache=>{const hit=await cache.match(req);if(hit)return hit;const res=await fetch(req);if(res.ok)await cache.put(req,res.clone());return res;}));
});

self.addEventListener('push',event=>{
 event.waitUntil((async()=>{
  let data={}
  try{data=event.data?.json()||{}}catch{}
  await self.registration.showNotification(typeof data.title==='string'?data.title:'Seller Ampel Kuning',{
   body:typeof data.body==='string'?data.body:'Ada pemberitahuan baru.',
   icon:'/icon-192.png',badge:'/icon-192.png',
   tag:typeof data.tag==='string'?data.tag:'seller-push',
   data:{url:'/#orders'}
  });
 })());
});
self.addEventListener('notificationclick',event=>{
 event.notification.close();
 event.waitUntil((async()=>{
  const target='/#orders';
  try{
   const windows=await self.clients.matchAll({type:'window',includeUncontrolled:true});
   for(const client of windows){
    if(new URL(client.url).origin!==self.location.origin)continue;
    try{
     const focused=await client.focus();
     if(!focused)continue;
     focused.postMessage({type:'SELLER_ORDER_PUSH',url:target,ts:Date.now()});
     return focused;
    }catch{
     // Another window may still be focusable. Never navigate before focus.
    }
   }
  }catch{}
  return self.clients.openWindow('/#orders');
 })());
});
