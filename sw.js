// 離線快取。更新題庫（重新產生 data.enc）時，把 VERSION 數字 +1
var VERSION = "v11";
var FILES = [
  "./",
  "index.html",
  "manifest.json",
  "icon-180.png",
  "icon-512.png",
  "data.enc"
];
self.addEventListener("install", function(e){
  e.waitUntil(caches.open(VERSION).then(function(c){ return c.addAll(FILES); }).then(function(){ return self.skipWaiting(); }));
});
self.addEventListener("activate", function(e){
  e.waitUntil(caches.keys().then(function(keys){
    return Promise.all(keys.filter(function(k){ return k !== VERSION; }).map(function(k){ return caches.delete(k); }));
  }).then(function(){ return self.clients.claim(); }));
});
self.addEventListener("fetch", function(e){
  if(e.request.method !== "GET") return;
  e.respondWith(caches.match(e.request, {ignoreSearch:true}).then(function(hit){
    return hit || fetch(e.request).then(function(res){
      var copy = res.clone();
      caches.open(VERSION).then(function(c){ c.put(e.request, copy); });
      return res;
    });
  }));
});
