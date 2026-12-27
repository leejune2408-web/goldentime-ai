'use strict';
/* 운전 모드 · 노선 감시 화면. 서버 응답은 textContent 로만 넣는다(XSS 방지). 위치·저장 노선은 이 기기 안에만 둔다. */
var C = window.DC, items = [], byId = {}, lang = 'ko', mem = {}, pos = null, last = null, heading = null, speed = null;
var run = false, wid = null, wake = null, fetchedAt = 0, tick = null, activeRoute = '';
var UI = {
  ko: {start: '운전 모드 시작', stop: '운전 모드 끄기', test: '소리 확인', idle: '대기 중', idleMain: '시작을 누르면 앞쪽 지하차도를 살펴요', locWait: '위치를 찾는 중…', locDeny: '위치 권한이 꺼져 있어요', locDenyS: '브라우저 설정에서 위치를 허용해 주세요', ahead: '앞쪽', at: '기준'},
  en: {start: 'Start driving mode', stop: 'Stop driving mode', test: 'Sound check', idle: 'Waiting', idleMain: 'Press Start to watch underpasses ahead', locWait: 'Finding location…', locDeny: 'Location permission is off', locDenyS: 'Allow location in browser settings', ahead: 'Ahead', at: 'as of'},
  vi: {start: 'Bật chế độ lái xe', stop: 'Tắt chế độ lái xe', test: 'Thử âm thanh', idle: 'Đang chờ', idleMain: 'Bấm Bắt đầu để theo dõi hầm chui phía trước', locWait: 'Đang tìm vị trí…', locDeny: 'Quyền vị trí đang tắt', locDenyS: 'Hãy cho phép vị trí trong cài đặt trình duyệt', ahead: 'Phía trước', at: 'lúc'},
  zh: {start: '开启驾驶模式', stop: '关闭驾驶模式', test: '声音测试', idle: '待机', idleMain: '点击开始，查看前方下穿隧道', locWait: '正在定位…', locDeny: '定位权限已关闭', locDenyS: '请在浏览器设置中允许定位', ahead: '前方', at: '截至'}
};
function $(i) { return document.getElementById(i); }
function el(t, c, x) { var e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; }
function store(k, v) { try { if (v === undefined) return JSON.parse(localStorage.getItem(k) || 'null'); localStorage.setItem(k, JSON.stringify(v)); } catch (e) { return null; } }
function pad(n) { return (n < 10 ? '0' : '') + n; }
function hhmm(ms) { var t = new Date(ms); return pad(t.getHours()) + ':' + pad(t.getMinutes()); }
function lvName(l) { var r = C.RANK[l]; return r == null || r < 0 ? '?' : C.T[lang].lv[r]; }
function ui() { return UI[lang] || UI.ko; }
try { fetch('/api/ev?e=drive', {cache: 'no-store', keepalive: true, credentials: 'same-origin'}).catch(function () {}); } catch (x) {}

/* ------------------------------------------------------------ 자료 */
function load() {
  return fetch('/api/citizen', {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { if (!r.ok) throw 0; return r.json(); }).then(function (d) {
    load.fails = 0; items = d.items || []; byId = {}; items.forEach(function (u) { byId[u.id] = u; }); fetchedAt = Date.now(); return true;
  }).catch(function () { if ((load.fails = (load.fails || 0) + 1) <= 6) setTimeout(function () { load().then(function (ok) { if (ok && run) evaluate(); }); }, 10000); return false; });
}
function stale() { return !fetchedAt || Date.now() - fetchedAt > 5 * 60000; }

/* ------------------------------------------------------------ 말하기 */
function beep() {                                   // 음성이 안 될 때도 들리는 짧은 알림음
  try {
    var A = window.AudioContext || window.webkitAudioContext; if (!A) return;
    var a = beep.ctx || (beep.ctx = new A()), o = a.createOscillator(), g = a.createGain();
    if (a.state === 'suspended') a.resume();
    o.frequency.value = 880; g.gain.value = 0.25; o.connect(g); g.connect(a.destination); o.start(); o.stop(a.currentTime + 0.35);
  } catch (e) {}
}
var VOICES = [];
function loadVoices() { try { VOICES = window.speechSynthesis ? window.speechSynthesis.getVoices() || [] : []; } catch (e) { VOICES = []; } }
if (window.speechSynthesis) { loadVoices(); try { window.speechSynthesis.onvoiceschanged = loadVoices; } catch (e) {} }
function pickVoice(code) {                           // 언어가 맞는 음성을 직접 고른다(안 고르면 일부 안드로이드에서 소리 없이 끝남)
  if (!VOICES.length) loadVoices();
  var lc = code.toLowerCase().replace('_', '-'), pre = lc.split('-')[0], best = null;
  VOICES.forEach(function (v) { var l = String(v.lang || '').toLowerCase().replace('_', '-');
    if (l === lc && (!best || v.localService)) best = v; else if (!best && l.indexOf(pre) === 0) best = v; });
  return best;
}
function speak(text, onres) {
  if (!text) return;
  try { if (navigator.vibrate) navigator.vibrate([300, 150, 300]); } catch (e) {}
  var S = window.speechSynthesis;
  if (!S || !window.SpeechSynthesisUtterance) { beep(); if (onres) onres(false, 'none'); return; }
  try {
    var code = C.T[lang].voice, v = pickVoice(code), u = new SpeechSynthesisUtterance(text);
    u.lang = code; if (v) u.voice = v; u.rate = 1.0; u.volume = 1; u.pitch = 1;
    var done = false;
    function fin(ok, why) { if (done) return; done = true; if (!ok) beep(); if (onres) onres(ok, why); }
    u.onstart = function () { fin(true); }; u.onerror = function (e) { fin(false, (e && e.error) || 'error'); };
    setTimeout(function () { fin(false, VOICES.length && !v ? 'novoice' : 'silent'); }, 3000);
    var go = function () { try { S.resume(); } catch (e) {} S.speak(u); };
    if (S.speaking || S.pending) { S.cancel(); setTimeout(go, 150); }   // 취소 직후 바로 말하면 안드로이드 크롬에서 묻히는 문제
    else go();
  } catch (e) { beep(); if (onres) onres(false, 'error'); }
}

/* ------------------------------------------------------------ 운전 모드 */
function banner(cls, lv, main, sub) {
  $('dBanner').className = 'dbanner ' + cls; $('bLv').textContent = lv; $('bMain').textContent = main; $('bSub').textContent = sub || '';
}
function routeSet() {
  var r = activeRoute && (store('jg_routes') || []).filter(function (x) { return x.id === activeRoute; })[0];
  return r ? C.onRoute(items, r.path, 80).map(function (o) { return o.u; }) : null;
}
function evaluate() {
  if (!run) return;
  var t = ui(), L = C.T[lang];
  if (!pos) { banner('lvi', t.idle, t.locWait, ''); return; }
  var pool = routeSet() || items;
  var al = C.pickAlerts(pool, pos, heading, speed);
  if (activeRoute && pool !== items) {                           // 노선을 골랐으면 방향과 상관없이 그 길 위의 위험 지점을 보되, 가까운 순으로
    al = []; pool.forEach(function (u) { var r = C.RANK[u.level]; if (r >= 2) al.push({u: u, r: r, d: C.dist(pos, u)}); });
    al.sort(function (a, b) { return b.r - a.r || a.d - b.d; });
    al = al.filter(function (a) { return a.d <= 15000; });
  }
  var seen = {}, nt = Date.now();                                  // 뒤로 지나간 곳은 1분 뒤 기억에서 지운다 → 돌아서 다시 다가가면 다시 말한다
  al.forEach(function (x) { seen[x.u.id] = 1; });
  Object.keys(mem).forEach(function (k) { if (seen[k]) delete mem[k].gone; else if (!mem[k].gone) mem[k].gone = nt; else if (nt - mem[k].gone > 60000) delete mem[k]; });
  if (stale()) { banner('lvw', t.at + ' ' + (fetchedAt ? hhmm(fetchedAt) : '-'), L.stale, ''); }
  else if (!al.length) banner('lv0', L.lv[0], L.none, t.at + ' ' + hhmm(fetchedAt));
  else {
    var a = al[0], cls = a.r >= 4 ? 'lv4' : a.r === 3 ? 'lv3' : 'lv2';
    var lbl = L.lv[a.r >= 4 ? 4 : a.r];
    banner(cls, lbl + ' · ' + C.fmtDist(a.d, lang), a.u.name, al.length > 1 ? '+' + (al.length - 1) : (a.r < 4 && a.u.minutes > 0 ? a.u.minutes + (lang === 'ko' ? '분 뒤 출동 준비 기준' : ' min') : ''));
    if (C.shouldSpeak(mem, a, Date.now())) speak(C.sentence(lang, a));
  }
  renderNear();
}
function renderNear() {
  var ul = $('dNear'); ul.textContent = '';
  if (!pos) return;
  var rows = items.map(function (u) { return {u: u, d: C.dist(pos, u)}; }).sort(function (a, b) { return a.d - b.d; }).slice(0, 3);
  rows.forEach(function (o) {
    var r = C.RANK[o.u.level], li = el('li'), b = el('div', 'item lv-' + ['safe', 'info', 'watch', 'danger', 'stop'][Math.max(0, r)]);
    var t = el('div', 't'); t.appendChild(el('b', null, o.u.name)); t.appendChild(el('span', null, C.fmtDist(o.d, lang) + ' · ' + lvName(o.u.level)));
    b.appendChild(el('span', 'dot')); b.appendChild(t); li.appendChild(b); ul.appendChild(li);
  });
}
function onFix(p) {
  var c = p.coords, now = {lat: c.latitude, lon: c.longitude};
  if (last && C.dist(last, now) >= 30) { heading = C.bearing(last, now); last = now; }
  else if (!last) last = now;
  if (c.heading != null && !isNaN(c.heading) && c.speed != null && c.speed >= 2) heading = c.heading;
  speed = c.speed != null ? c.speed : (speed || 0);
  pos = now; evaluate();
  $('dStat').textContent = (lang === 'ko' ? '위치 정확도 약 ' + Math.round(c.accuracy || 0) + 'm · 속도 ' + Math.round((speed || 0) * 3.6) + 'km/h' : '±' + Math.round(c.accuracy || 0) + ' m · ' + Math.round((speed || 0) * 3.6) + ' km/h');
}
function onErr(e) {
  var t = ui();
  if (e && e.code === 1) { banner('lvw', t.idle, t.locDeny, t.locDenyS); stopRun(true); }
  else $('dStat').textContent = t.locWait;
}
function wakeOn() { try { if (navigator.wakeLock) navigator.wakeLock.request('screen').then(function (w) { wake = w; }).catch(function () {}); } catch (e) {} }
function startRun() {
  if (!navigator.geolocation) { banner('lvw', ui().idle, ui().locDeny, ''); return; }
  run = true; mem = {}; pos = last = heading = speed = null;
  $('btnStart').textContent = ui().stop; $('btnStart').setAttribute('aria-pressed', 'true');
  banner('lvi', ui().idle, ui().locWait, '');
  speak(C.T[lang].start);                                         // 사용자가 누른 순간에 한 번 말해서 음성 잠금을 푼다
  wakeOn();
  load().then(evaluate);
  wid = navigator.geolocation.watchPosition(onFix, onErr, {enableHighAccuracy: true, maximumAge: 5000, timeout: 20000});
  tick = setInterval(function () { load().then(evaluate); }, 60000);
}
function stopRun(keepBanner) {
  run = false; if (wid != null) navigator.geolocation.clearWatch(wid); wid = null; clearInterval(tick);
  try { if (wake) wake.release(); } catch (e) {} wake = null;
  try { window.speechSynthesis && window.speechSynthesis.cancel(); } catch (e) {}
  $('btnStart').textContent = ui().start; $('btnStart').setAttribute('aria-pressed', 'false');
  if (!keepBanner) banner('lvi', ui().idle, ui().idleMain, '');
}
document.addEventListener('visibilitychange', function () { if (run && document.visibilityState === 'visible') { wakeOn(); load().then(evaluate); } });
$('btnStart').onclick = function () { if (run) stopRun(); else startRun(); };
$('btnTest').onclick = function () {                  // 출발 전에 음성 안내가 이 휴대폰에서 들리는지 확인
  var n = $('testNote'); n.hidden = false; n.textContent = '말하는 중…';
  speak(C.T[lang].test, function (ok, why) {
    if (ok) { n.textContent = '음성이 나왔다면 준비 끝이에요. 진동만 오고 말소리가 안 들리면 미디어 음량(벨소리 음량 아님)을 올려 주세요.'; return; }
    var inapp = /KAKAOTALK|NAVER|Instagram|FBAN|FBAV|Line\//i.test(navigator.userAgent);
    n.textContent = inapp ? '앱 안의 브라우저라 음성이 막혀 있어요(삐 소리만 나요). 오른쪽 위 메뉴에서 "다른 브라우저로 열기"를 눌러 크롬으로 열어 주세요.'
      : why === 'novoice' || why === 'language-unavailable' || why === 'voice-unavailable'
      ? '휴대폰에 ' + C.T[lang].name + ' 음성이 없어요(삐 소리만 나요). 설정 → 일반 → 텍스트 음성 변환(TTS)에서 기본 엔진을 Google로 바꾸고 음성 데이터를 받아 주세요.'
      : '이 휴대폰에서 음성이 나오지 않았어요(삐 소리만 나요). 설정 → 일반 → 텍스트 음성 변환(TTS)에서 기본 엔진을 Google로 바꾸고 "듣기"로 소리가 나는지 확인해 주세요. 그래도 안 되면 크롬 앱에서 열어 주세요.';
  });
};

/* ------------------------------------------------------------ 노선 감시 */
var W = {from: null, to: null, seq: {}, timers: {}, busy: false};
function wEls(w) { return w === 'from' ? {inp: $('wFrom'), list: $('wFromList')} : {inp: $('wTo'), list: $('wToList')}; }
function wReady() { $('wSave').disabled = !(W.from && W.to) || W.busy; }
function wMsg(t) { var m = $('wMsg'); m.hidden = !t; m.textContent = t || ''; }
function wSet(w, p) { W[w] = p; var e = wEls(w); e.inp.value = p ? p.name : ''; e.list.hidden = true; wReady(); }
function wSearch(w) {
  var e = wEls(w), q = e.inp.value.trim(), n = (W.seq[w] = (W.seq[w] || 0) + 1);
  if (q.replace(/\s+/g, '').length < 2) { e.list.hidden = true; return; }
  fetch('/api/geocode?q=' + encodeURIComponent(q), {cache: 'no-store'}).then(function (r) { if (!r.ok) throw 0; return r.json(); }).then(function (d) {
    if (n !== W.seq[w]) return;
    var it = (d.items || []).slice(0, 5); e.list.textContent = '';
    it.forEach(function (x) {
      var li = el('li'), b = el('button', 'rt-opt'); b.type = 'button'; b.appendChild(el('b', null, x.name)); if (x.sub) b.appendChild(el('span', null, x.sub));
      b.onclick = function () { wSet(w, {lat: x.lat, lon: x.lon, name: x.name}); }; li.appendChild(b); e.list.appendChild(li);
    });
    if (!it.length) e.list.appendChild(el('li', 'rt-none', '찾는 장소가 없어요. 다른 이름이나 주소로 찾아보세요'));
    e.list.hidden = false;
  }).catch(function () { e.list.textContent = ''; e.list.appendChild(el('li', 'rt-none', '지금은 장소를 찾지 못했어요')); e.list.hidden = false; });
}
['from', 'to'].forEach(function (w) {
  var e = wEls(w);
  e.inp.oninput = function () { W[w] = null; wReady(); clearTimeout(W.timers[w]); W.timers[w] = setTimeout(function () { wSearch(w); }, 450); };
  e.inp.onkeydown = function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); clearTimeout(W.timers[w]); wSearch(w); } };
});
$('wHere').onclick = function () {
  if (!navigator.geolocation) return;
  navigator.geolocation.getCurrentPosition(function (p) { wSet('from', {lat: p.coords.latitude, lon: p.coords.longitude, name: '내 위치'}); }, function () { wMsg('위치를 가져오지 못했어요. 브라우저에서 위치를 허용해 주세요.'); }, {timeout: 10000});
};
$('wSave').onclick = function () {
  if (!(W.from && W.to) || W.busy) return;
  var rs = store('jg_routes') || []; if (!Array.isArray(rs)) rs = [];
  if (rs.length >= 5) { wMsg('노선은 5개까지 저장할 수 있어요. 하나를 지워 주세요.'); return; }
  W.busy = true; wReady(); wMsg('길을 찾고 있어요…');
  var f = W.from.lon.toFixed(5) + ',' + W.from.lat.toFixed(5), t = W.to.lon.toFixed(5) + ',' + W.to.lat.toFixed(5);
  fetch('/api/saferoute?from=' + f + '&to=' + t, {cache: 'no-store'}).then(function (r) { if (r.status === 429) throw new Error('rate'); if (!r.ok) throw new Error('http'); return r.json(); }).then(function (d) {
    if (d.code === 'TooNear') { wMsg('출발지와 도착지가 너무 가까워요.'); return; }
    if (d.code === 'Cap') { wMsg('오늘 길찾기를 쓸 수 있는 횟수가 다 찼어요. 내일 다시 해보세요.'); return; }
    if (d.code !== 'OK' || !d.routes || !d.routes.length) { wMsg('지금은 길을 찾지 못했어요. 잠시 뒤에 다시 해보세요.'); return; }
    var main = d.routes.filter(function (r) { return r.kind === 'fast'; })[0] || d.routes[0];   // 평소 가는 가장 빠른 길을 감시한다
    var nm = $('wName').value.trim() || (W.from.name + ' → ' + W.to.name);
    rs.push({id: 'r' + Date.now().toString(36), name: nm.slice(0, 40), path: main.path, from: W.from.name, to: W.to.name, min: Math.round(main.duration / 60), km: +(main.distance / 1000).toFixed(1), t: Date.now()});
    store('jg_routes', rs); wMsg(''); $('wName').value = ''; renderRoutes(); fillRouteSelect();
  }).catch(function (e) { wMsg(e && e.message === 'rate' ? '너무 자주 눌렀어요. 잠시 뒤에 다시 해보세요.' : '길을 찾지 못했어요. 인터넷 연결을 확인해 주세요.'); })
    .then(function () { W.busy = false; wReady(); });
};
function routeStatus(r) {
  var on = C.onRoute(items, r.path, 80), worst = -1, minMin = null;
  on.forEach(function (o) { var k = C.RANK[o.u.level]; if (k > worst) worst = k; if (o.u.minutes > 0 && k >= 2 && (minMin == null || o.u.minutes < minMin)) minMin = o.u.minutes; });
  return {on: on, worst: worst, min: minMin};
}
function routeText(r, s) {
  var head = '[' + r.name + '] ' + hhmm(fetchedAt || Date.now()) + ' 기준 경로 위 지하차도 ' + s.on.length + '곳';
  var risk = s.on.filter(function (o) { return C.RANK[o.u.level] >= 2; });
  if (!risk.length) return head + ': 우회 고려 이상인 곳 없음(위험이 없다는 뜻은 아닙니다). 참고용 정보이며 현장 안내가 우선입니다.';
  return head + ': 우회 고려 이상 ' + risk.length + '곳: ' + risk.map(function (o) { return o.u.name + '(' + C.T.ko.lv[C.RANK[o.u.level] >= 4 ? 4 : C.RANK[o.u.level]] + ')'; }).join(', ') + '. 참고용 정보이며 현장 안내가 우선입니다.';
}
function renderRoutes() {
  var rs = store('jg_routes') || [], ul = $('wList'); ul.textContent = ''; $('wEmpty').hidden = rs.length > 0;
  $('wFresh').textContent = fetchedAt ? hhmm(fetchedAt) + ' 기준 · 1분마다 갱신' : '';
  rs.forEach(function (r) {
    var s = routeStatus(r), li = el('li', 'wcard'), top = el('div', 'wtop');
    var cls = s.worst < 0 ? 'ln' : 'l' + Math.min(s.worst, 4), nm = s.worst < 0 ? (stale() ? '확인 불가' : '지하차도 없음') : C.T.ko.lv[Math.min(s.worst, 4)];
    top.appendChild(el('b', null, r.name)); top.appendChild(el('span', 'wchip ' + cls, nm)); li.appendChild(top);
    li.appendChild(el('div', 'wsum', r.from + ' → ' + r.to + ' · 약 ' + r.min + '분 · ' + r.km + 'km · 경로 위 지하차도 ' + s.on.length + '곳' + (s.min != null ? ' · 가장 빠르면 ' + s.min + '분 뒤 통제 예상' : '')));
    var ws = el('ul', 'wits');
    s.on.forEach(function (o) { var q = el('li'); q.appendChild(el('span', null, o.u.name)); q.appendChild(el('i', null, C.T.ko.lv[Math.min(Math.max(C.RANK[o.u.level], 0), 4)])); ws.appendChild(q); });
    li.appendChild(ws);
    var act = el('div', 'wact'), b1 = el('button', 'p', '알림 연결'), b2 = el('button', null, '안내 문구 복사'), b3 = el('button', null, '이 길로 운전 모드'), b4 = el('button', null, '지우기');
    [b1, b2, b3, b4].forEach(function (b) { b.type = 'button'; act.appendChild(b); }); li.appendChild(act);
    b1.onclick = function () { favAdd(s.on.map(function (o) { return o.u.id; }), b1); };
    b2.onclick = function () { copyText(routeText(r, s), b2); };
    b3.onclick = function () { activeRoute = r.id; $('selRoute').value = r.id; show('drive'); };
    b4.onclick = function () { var all = (store('jg_routes') || []).filter(function (x) { return x.id !== r.id; }); store('jg_routes', all); if (activeRoute === r.id) activeRoute = ''; renderRoutes(); fillRouteSelect(); };
    ul.appendChild(li);
  });
}
function copyText(t, btn) {
  var old = btn.textContent;
  function done() { btn.textContent = '복사했어요'; setTimeout(function () { btn.textContent = old; }, 1800); }
  try { if (navigator.clipboard) { navigator.clipboard.writeText(t).then(done, function () { btn.textContent = '복사 실패'; }); return; } } catch (e) {}
  btn.textContent = '복사 실패';
}
/* 알림 연결: 이 노선 위 지하차도를 '지켜보는 곳'(jg_fav)에 넣고, 알림이 이미 켜져 있으면 서버 구독도 바로 맞춘다. */
function b64u(t) { var p = '='.repeat((4 - t.length % 4) % 4), r = atob((t + p).replace(/-/g, '+').replace(/_/g, '/')), o = new Uint8Array(r.length); for (var i = 0; i < r.length; i++) o[i] = r.charCodeAt(i); return o; }
function postJSON(u, o) { return fetch(u, {method: 'POST', cache: 'no-store', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(o)}).then(function (r) { return r.json(); }); }
function pushSync(ids) {
  if (!('serviceWorker' in navigator) || !('PushManager' in window) || typeof Notification === 'undefined' || Notification.permission !== 'granted' || !store('jg_notify')) return Promise.resolve(false);
  return fetch('/api/push/key', {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (k) {
    if (!k || !k.key) return false;
    return navigator.serviceWorker.ready.then(function (reg) { return reg.pushManager.getSubscription().then(function (s) { return s || reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: b64u(k.key)}); }); })
      .then(function (s) { return postJSON('/api/push/sub', {sub: s.toJSON(), ids: ids}); }).then(function (r) { return !!(r && r.ok); });
  }).catch(function () { return false; });
}
function favAdd(ids, btn) {
  var f = store('jg_fav') || []; if (!Array.isArray(f)) f = [];
  ids.forEach(function (i) { if (f.indexOf(i) < 0) f.push(i); }); f = f.slice(0, 40); store('jg_fav', f);
  pushSync(f).then(function (ok) {
    btn.textContent = ok ? '알림 연결됨' : '지켜보는 곳에 넣었어요. 앱에서 알림을 켜 주세요';
  });
}

/* ------------------------------------------------------------ 화면 바꾸기·언어·시작 */
function show(w) {
  var d = w === 'drive'; $('pDrive').hidden = !d; $('pRoute').hidden = d;
  $('tabDrive').setAttribute('aria-selected', String(d)); $('tabRoute').setAttribute('aria-selected', String(!d));
  if (!d) { renderRoutes(); }
}
function fillRouteSelect() {
  var s = $('selRoute'), rs = store('jg_routes') || []; s.textContent = '';
  var o0 = el('option', null, rs.length ? '전체 (진행 방향 앞쪽 3km)' : '저장한 노선 없음 (진행 방향 앞쪽 3km)'); o0.value = ''; s.appendChild(o0);
  rs.forEach(function (r) { var o = el('option', null, r.name); o.value = r.id; s.appendChild(o); });
  s.value = rs.some(function (r) { return r.id === activeRoute; }) ? activeRoute : ''; activeRoute = s.value;
}
$('selRoute').onchange = function () { activeRoute = this.value; mem = {}; evaluate(); };
$('tabDrive').onclick = function () { show('drive'); }; $('tabRoute').onclick = function () { show('route'); };
(function () {
  var s = $('lang'); Object.keys(C.T).forEach(function (k) { var o = el('option', null, C.T[k].name); o.value = k; s.appendChild(o); });
  var l = store('jg_lang'); lang = C.T[l] ? l : 'ko'; s.value = lang;
  s.onchange = function () { lang = this.value; store('jg_lang', lang); document.documentElement.lang = lang; $('btnStart').textContent = run ? ui().stop : ui().start; $('btnTest').textContent = ui().test; mem = {}; if (run) evaluate(); else banner('lvi', ui().idle, ui().idleMain, ''); };
  document.documentElement.lang = lang;
})();
$('btnStart').textContent = ui().start; $('btnTest').textContent = ui().test; banner('lvi', ui().idle, ui().idleMain, '');
fillRouteSelect();
load().then(function () { renderRoutes(); });
setInterval(function () { if (!$('pRoute').hidden) load().then(renderRoutes); }, 60000);
if (location.hash === '#route') show('route');
