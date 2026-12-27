/* 오프라인: 화면 껍데기는 캐시, 자료(/api/citizen)는 먼저 서버 → 실패하면 마지막 응답 */
var V='jg-v52',SHELL=['/citizen2.html','/hero_0.webp','/hero_1.webp','/hero_2.webp','/hero_3.webp','/hero_4.webp','/citizen2.css','/citizen2.js','/manifest.webmanifest','/icon-192.png','/vendor/pretendard.woff2','/vendor/leaflet.js','/vendor/leaflet.css','/replay.html','/replay.css','/replay.js','/replay.json','/replay_day.html','/replay_day.css','/replay_day.js','/dunchi.html','/dunchi.js','/drive.html','/drive.js','/drive.css','/drive_core.js','/report.html','/report.js','/report.css','/muni.html','/muni.js','/muni.css','/gov.html','/gov.js','/gov.css','/privacy.html','/status.html','/status.js','/status.css','/survey.html','/survey.js','/survey.css'];
/* 설치 때 한꺼번에 40여 개를 받으면 서버의 접속 제한(503)에 걸려 화면 파일까지 막힌다 → 한 개씩, 0.3초 간격으로, 실패한 것은 건너뛰고 받는다 */
self.addEventListener('install',function(e){self.skipWaiting();e.waitUntil(caches.open(V).then(function(c){var i=0;function next(){if(i>=SHELL.length)return;var u=SHELL[i++];return c.add(u).catch(function(){}).then(function(){return new Promise(function(r){setTimeout(r,300);});}).then(next);}return new Promise(function(r){setTimeout(r,4000);}).then(next);}));});
self.addEventListener('activate',function(e){e.waitUntil(caches.keys().then(function(ks){return Promise.all(ks.filter(function(k){return k!==V;}).map(function(k){return caches.delete(k);}));}));self.clients.claim();});
self.addEventListener('fetch',function(e){
  var u=new URL(e.request.url);
  if(e.request.method!=='GET'||u.origin!==location.origin) return;
  if(u.pathname==='/api/citizen'){
    e.respondWith(fetch(e.request).then(function(r){var c=r.clone();caches.open(V).then(function(x){x.put(e.request,c);});return r;}).catch(function(){return caches.match(e.request);}));
    return;
  }
  if(SHELL.indexOf(u.pathname)>=0||u.pathname==='/'){
    e.respondWith(fetch(e.request).catch(function(){return caches.match(e.request).then(function(r){return r||caches.match('/citizen2.html');});}));
  }
});

/* 웹 푸시: 서버가 보낸 알림을 앱이 닫혀 있어도 띄움 */
self.addEventListener('push',function(e){
  var d={};try{d=e.data?e.data.json():{};}catch(x){}
  var t=String(d.title||'골든타임 AI').slice(0,80),b=String(d.body||'').slice(0,200);
  var url=typeof d.url==='string'&&d.url.charAt(0)==='/'?d.url:'/';
  e.waitUntil(self.registration.showNotification(t,{body:b,tag:String(d.tag||'jg'),renotify:!d.quiet,silent:!!d.quiet,icon:'/icon-192.png',badge:'/icon-192.png',data:{url:url}}));
});
self.addEventListener('notificationclick',function(e){
  e.notification.close();
  var url=(e.notification.data&&e.notification.data.url)||'/';
  e.waitUntil(self.clients.matchAll({type:'window',includeUncontrolled:true}).then(function(cs){
    for(var i=0;i<cs.length;i++){if(cs[i].url.indexOf(location.origin)===0&&'focus' in cs[i]){cs[i].focus();if('navigate' in cs[i])return cs[i].navigate(url);return;}}
    return self.clients.openWindow(url);
  }));
});
