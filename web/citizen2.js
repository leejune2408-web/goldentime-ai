'use strict';
/* 시민용 화면 (홈·상세·지도·알림·안내). 서버 응답은 textContent/클래스로만 화면에 넣는다(HTML 해석 금지 → XSS 방지).
   위치는 이 기기 안에서만 쓰고 서버로 보내지 않는다. 인라인 style 속성은 CSP 때문에 쓰지 않고 JS로 CSSOM 만 건드린다. */
var LV = {
  '정상': {t: '괜찮아요', c: 'lv-safe', r: 0, h: '지금은 괜찮아요', s: '비와 하천 수위가 평소와 같아요'},
  '관심': {t: '비 조심', c: 'lv-info', r: 1, h: '비가 오고 있어요', s: '물이 차는지 지켜보고 있어요'},
  '주의': {t: '다른 길 추천', c: 'lv-watch', r: 2, h: '가급적 다른 길로 가세요', s: '물이 차기 시작할 수 있어요'},
  '통제준비': {t: '돌아가세요', c: 'lv-danger', r: 3, h: '돌아가세요', s: '곧 통제될 수 있어요. 다른 길을 찾아 보세요'},
  '즉시통제': {t: '들어가지 마세요', c: 'lv-stop', r: 4, h: '들어가지 마세요', s: '물이 차거나 하천이 넘칠 위험이 커요'},
  '자료없음': {t: '확인 불가', c: 'lv-none', r: -1, h: '지금은 확인할 수 없어요', s: '현장 안내를 따르세요'}
};
var OFFICIAL = {'관심': '지켜보기', '주의': '우회 고려', '통제준비': '우회 권장', '즉시통제': '진입 자제 권고'};
function heroPic(r) { return '/hero_' + Math.max(0, Math.min(4, r)) + '.webp'; }
var MK = {'정상': '✓', '관심': 'i', '주의': '!', '통제준비': '!', '즉시통제': '✕', '자료없음': '?'};
var WATER_H = {'정상': 2, '관심': 5, '주의': 11, '통제준비': 20, '즉시통제': 30, '자료없음': 2};
var browsed = false;      // 지역 단추(전체 포함)를 한 번이라도 누르면 목록을 보여 준다
var items = [], byId = {}, here = null, lastGen = null, group = '전체', query = '', shown = 12, favs = [], prevLevel = {}, notifyOn = false;
var cur = {view: 'home', id: null}, map = null, mapReady = null, markers = {}, meMarker = null, mapSel = null, L = window.L;

function $(id) { return document.getElementById(id); }
function lvOf(l) { return LV[l] || LV['자료없음']; }
// '정상'은 초록 '괜찮아요'. 뜻은 '지금 비와 하천 수위가 평소와 같다'까지만(안전을 보장한다는 말은 쓰지 않는다)
function ncIdle(u) { return !!u.nocalc && u.level === '정상'; }
function km(a, b) { var R = 6371, d = Math.PI / 180, x = (b.lon - a.lon) * d * Math.cos((a.lat + b.lat) / 2 * d), y = (b.lat - a.lat) * d; return Math.sqrt(x * x + y * y) * R; }
function pad(n) { return (n < 10 ? '0' : '') + n; }
function hhmm(ms) { var t = new Date(ms); return pad(t.getHours()) + ':' + pad(t.getMinutes()); }
function fmtMin(m) { if (m < 60) return m + '분'; var h = Math.floor(m / 60), r = m % 60; return h + '시간' + (r ? ' ' + r + '분' : ''); }
function store(k, v) { try { if (v === undefined) return JSON.parse(localStorage.getItem(k) || 'null'); localStorage.setItem(k, JSON.stringify(v)); } catch (e) { return null; } }
function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
function setLvClass(node, base, c) { node.className = base + ' ' + c; }

/* ------------------------------------------------------------ 자료 */
var GMAP = {'전주 시범지역': '전북', '사고 재현 지점': '충북'};
function gOf(u) { return GMAP[u.group] || u.group || '그 밖'; }
function withDist() {
  return items.map(function (u) { var o = Object.create(u); o.d = here ? km(here, u) : null; return o; });
}
function pickHero(rows) {
  var fv = rows.filter(function (u) { return favs.indexOf(u.id) >= 0; });
  var pool, label;
  if (fv.length) { pool = fv; label = '내가 지켜보는 곳'; }
  else if (here) {                       // 10km 안에서 단계가 가장 높은 곳(같으면 가까운 곳). 10km 안에 없으면 30km
    var by = rows.slice().sort(function (a, b) { return a.d - b.d; });
    pool = by.filter(function (u) { return u.d <= 10; }); label = '내 주변 10km에서 가장 주의할 곳';
    if (!pool.length) { pool = by.filter(function (u) { return u.d <= 30; }).slice(0, 3); label = '가까운 지하차도'; }
  }
  else {
    pool = rows; label = '전국에서 가장 주의할 곳';
    if (!rows.some(function (u) { return lvOf(u.level).r >= 1; })) return {item: null, label: '전국 지하차도', calm: true, n: rows.length};
  }
  if (!pool.length) return {item: null, label: '가까운 지하차도'};
  var best = pool.reduce(function (w, u) {
    var ru = lvOf(u.level).r, rw = lvOf(w.level).r;
    if (ru !== rw) return ru > rw ? u : w;
    if (u.minutes != null && (w.minutes == null || u.minutes < w.minutes)) return u;
    if (here && u.minutes == null && w.minutes == null && u.d < w.d) return u;
    return w;
  }, pool[0]);
  if (here && label.indexOf('10km') >= 0 && lvOf(best.level).r <= 0) label = '가장 가까운 지하차도';
  return {item: best, label: label};
}
function eta(u) { return u.rain_eta == null ? null : u.rain_eta; }
function etaPair(u) {
  if (u.level === '자료없음') return ['-', ''];
  var e = eta(u);
  if (e == null) return ['없음', ''];
  if (e === 0) return ['지금', ''];
  return ['다가오는 중', ''];   // 레이더 관측으로 다가오는 모습만 표시(도착 시각 예보는 하지 않음, 기상법)
}
function riverPair(u) {
  if (u.river && u.river_gap != null) return ['위험수위까지', u.river_gap.toFixed(1), 'm'];
  return ['하천', '없음', ''];
}

/* ------------------------------------------------------------ 시간 막대 ("언제까지 지나갈 수 있나요?") */
var BAR_D = {holder: 'dTime', big: 'dTimeBig', g: 'tbG', y: 'tbY', o: 'tbO', dot: 'tbDot', lg: 'tlG', ly: 'tlY', lo: 'tlO'};
var BAR_M = {holder: 'mTime', big: 'mTimeBig', g: 'mG', y: 'mY', o: 'mO', dot: 'mDot', lg: 'mlG', ly: 'mlY', lo: 'mlO'};
function setBar(ids, u) {
  var big = $(ids.big), g = $(ids.g), y = $(ids.y), o = $(ids.o), dot = $(ids.dot), lg = $(ids.lg), ly = $(ids.ly), lo = $(ids.lo), holder = $(ids.holder);
  var now = Date.now(), m = u.minutes, lbl;
  lg.textContent = ly.textContent = lo.textContent = ''; dot.hidden = false;
  function grow(a, b, c) { [a, b, c].forEach(function (v, k) { var seg = [g, y, o][k], lab = [lg, ly, lo][k]; seg.style.flexGrow = v; seg.hidden = !v; lab.style.flexGrow = v; lab.hidden = !v; }); }
  var r = lvOf(u.level).r;
  if (u.level === '자료없음') { big.textContent = '지금은 확인할 수 없어요'; grow(0, 0, 0); dot.hidden = true; lbl = big.textContent; }
  else if (r >= 4) { big.textContent = '들어가지 않기를 권해요'; grow(0, 0, 1); lo.textContent = m != null ? hhmm(now + m * 60000) + ' 출동 준비 기준(5cm)' : '진입 자제 권고'; dot.hidden = true; lbl = big.textContent; }
  else if (m != null) {
    var safe = Math.max(m - 20, 0), warn = Math.min(20, m), total = Math.max(m / 0.75, 40), at = hhmm(now + m * 60000);
    grow(safe, warn, total - m);
    big.textContent = safe > 0 ? at + '쯤 출동 준비 기준(5cm)에 닿는 것으로 계산돼요' : '서두르세요. ' + at + ' 출동 준비 기준';
    if (safe > 0) lg.textContent = '지금';
    ly.textContent = '서둘러요'; lo.textContent = at + ' 5cm';
    lbl = big.textContent + ', ' + at + '에 출동 준비 기준';
  } else if (r >= 3) { big.textContent = '지금은 지나가지 마세요'; grow(0, 0, 1); lo.textContent = '통제 구간'; dot.hidden = true; lbl = big.textContent; }
  else if (r === 2) { big.textContent = '가급적 다른 길로 가세요'; grow(1, 2, 0); lg.textContent = '지금'; ly.textContent = '물이 찰 수 있음'; lbl = big.textContent; }
  else { big.textContent = r === 1 ? '비가 오고 있어요. 지켜보고 있어요' : u.nocalc ? '지금은 괜찮아요. 이곳은 비와 하천으로 판단해요' : '지금은 괜찮아요. 비가 오면 바로 바뀌어요'; grow(1, 0, 0); lg.textContent = r === 1 ? '1시간 안에 강한 비 가능' : '평소와 같아요'; lbl = big.textContent; }
  holder.setAttribute('role', 'img'); holder.setAttribute('aria-label', lbl);
}

/* ------------------------------------------------------------ 상세: 3D 물 높이 (지금·10·30·60·120분 뒤) — jg3d.js(고품질 장면) */
var D3 = {v: null, loading: null, id: null, h: 0, info: null};
function loadScript(src, n) {          // 서버가 잠깐 바쁘면(503) 받지 못할 수 있어 1.5·3초 뒤 두 번 더 받아 본다
  n = n || 0;
  return new Promise(function (ok, bad) { var s = document.createElement('script'); s.src = src; s.onload = ok; s.onerror = function (e) { s.remove(); bad(e); }; document.head.appendChild(s); })
    .catch(function (e) { if (n >= 2) throw e; return new Promise(function (r) { setTimeout(r, 1500 * (n + 1)); }).then(function () { return loadScript(src, n + 1); }); });
}
function picRetry(img) { if (!img || img.dataset.rt) return; img.dataset.rt = '1'; img.addEventListener('error', function () { var n = +(img.dataset.rn || 0); if (n >= 2) return; img.dataset.rn = n + 1; var u = img.src.split('?')[0]; setTimeout(function () { img.src = u + '?r=' + (n + 1); }, 1500 * (n + 1)); }); }
function d3Lib() {
  if (!D3.loading) D3.loading = loadScript('/vendor/three.min.js').then(function () { return loadScript('/vendor/OrbitControls.js'); }).then(function () { return loadScript('/jg3d.js'); })
    .catch(function (e) { D3.loading = null; throw e; });             // 실패하면 다음에 다시 받는다
  return D3.loading;
}
var IG = {};
function gcls(g) { return g === '공식' ? 'g1' : g === '등록' ? 'g2' : g === '법정 상한 안전값' ? 'g3' : g === '확인 필요' ? 'g5' : 'g4'; }
function fmtN(v) { return String(Math.round(v * 1000) / 1000); }
function igText(v) {
  if (v.value != null) return fmtN(v.value) + (v.unit === '비율' ? '' : ' ' + (v.unit || ''));
  if (v.low != null && v.high != null) return fmtN(Math.min(v.low, v.high)) + '~' + fmtN(Math.max(v.low, v.high)) + ' ' + (v.unit || '');
  return '미확인';
}
function renderInputs(u) {      // 폭·박스 길이·경사·펌프·유입 면적의 출처 등급(값은 서버 /api/inputs, 화면에는 textContent 로만)
  var box = $('dInputs'); if (!box) return;
  box.hidden = true;
  var draw = function (c) {
    if (!c || !c.inputs || $('dInputs').dataset.id !== u.id) return;
    box.textContent = '';
    var h = document.createElement('p'); h.className = 'ginp-h'; h.textContent = (c.calc_label || '참고용 (제원 미등록)') + ' · 입력 값 출처 등급'; box.appendChild(h);
    [['width', '폭'], ['box_length', '박스 길이'], ['slope', '경사'], ['pump_capacity', '펌프'], ['catchment_area', '유입 면적']].forEach(function (r) {
      var v = c.inputs[r[0]]; if (!v) return;
      var row = document.createElement('div'); row.className = 'ginp-r';
      var a = document.createElement('span'); a.className = 'ginp-k'; a.textContent = r[1]; row.appendChild(a);
      var b = document.createElement('span'); b.className = 'ginp-v'; b.textContent = r[0] === 'slope' && v.value != null ? fmtN(v.value * 100) + '%' : igText(v); row.appendChild(b);
      var g = document.createElement('span'); g.className = 'ginp-g ' + gcls(v.grade); g.textContent = v.grade; g.title = v.source || ''; row.appendChild(g);
      box.appendChild(row);
    });
    box.hidden = false;
  };
  box.dataset.id = u.id;
  if (IG[u.id]) return draw(IG[u.id]);
  fetch('/api/inputs?id=' + encodeURIComponent(u.id), {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (c) { IG[u.id] = c; draw(c); }).catch(function () {});
}
function liText(ul, rows) {
  ul.textContent = '';
  rows.forEach(function (r) { var li = document.createElement('li'); li.textContent = r.t; if (r.s) li.className = 'sig'; ul.appendChild(li); });
}
function renderSplit(u) {       // 판단 근거를 내수(비)와 외수(하천) 두 칸으로. 값은 서버 /api/why, 화면에는 textContent 로만
  var box = $('dSplit'); if (!box) return;
  var other = $('dSplitO');
  if (box.dataset.id !== u.id) { box.hidden = true; other.hidden = true; }
  box.dataset.id = u.id;
  fetch('/api/why?id=' + encodeURIComponent(u.id), {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (c) {
    if (!c || !c.ok || box.dataset.id !== u.id) return;
    [['inner', 'dIn'], ['outer', 'dOut']].forEach(function (k) {
      var x = c[k[0]];
      $(k[1] + 'T').textContent = x.title; $(k[1] + 'B').textContent = '근거: ' + x.basis;
      liText($(k[1] + 'L'), x.signals.map(function (t) { return {t: t, s: true}; }).concat(x.facts.map(function (t) { return {t: t}; })));
    });
    box.hidden = false;
    other.hidden = !c.other.length; other.textContent = c.other.length ? '그 밖의 근거: ' + c.other.join(' / ') : '';
  }).catch(function () {});
}
var BUF = {map: null, layer: null, id: null, data: {}};
function renderBuffer(u) {      // 주변 하천과 제방(반경은 오송 실제 거리). 단계 판단과 상관없는 참고 지도
  var card = $('dBufC'); if (!card || BUF.id === u.id) return;
  BUF.id = u.id; card.hidden = true;
  var draw = function (d) {
    if (!d || !d.meta || BUF.id !== u.id) return;
    loadMapLib().then(function () {
      if (BUF.id !== u.id) return;
      card.hidden = false;
      if (!BUF.map) {
        BUF.map = L.map('dBufMap', {zoomControl: true, attributionControl: true, minZoom: 10, maxZoom: 18, scrollWheelZoom: false});
        L.tileLayer('/tiles/{z}/{y}/{x}.png', {maxZoom: 18, attribution: '© VWorld'}).addTo(BUF.map);
        BUF.layer = L.layerGroup().addTo(BUF.map);
      }
      BUF.layer.clearLayers();
      var R = d.meta.radius_m, c = [d.lat, d.lon], s = d.site || {rivers: [], levees: [], river_names: [], outer_risk: '미확인'};
      L.circle(c, {radius: R, color: '#56657D', weight: 1, dashArray: '4 4', fill: false}).addTo(BUF.layer);
      s.rivers.forEach(function (l) { L.polyline(l, {color: '#2459D8', weight: 2}).addTo(BUF.layer); });
      s.levees.forEach(function (l) { L.polyline(l[1], {color: '#E06A2A', weight: 4}).addTo(BUF.layer); });
      L.circleMarker(c, {radius: 6, color: '#0F2240', weight: 2, fillColor: '#fff', fillOpacity: 1}).addTo(BUF.layer);
      BUF.map.invalidateSize();
      var dLat = R / 111000, dLon = R / (111320 * Math.cos(d.lat * Math.PI / 180));
      BUF.map.fitBounds([[d.lat - dLat, d.lon - dLon], [d.lat + dLat, d.lon + dLon]]);
      $('dBufRisk').textContent = '외수 위험: ' + s.outer_risk + (s.floor_el == null ? ' (지하차도 바닥 높이 자료가 없어요)' : '');
      var names = []; s.levees.forEach(function (l) { if (l[0] && names.indexOf(l[0]) < 0) names.push(l[0]); });
      var txt = '반경 ' + R + 'm. 오송 사고의 미호천교에서 궁평2지하차도까지 거리예요. ';
      txt += names.length ? '제방: ' + names.join(', ') + '. ' : '자료에 있는 제방 선이 없어요. 제방이 없다는 뜻은 아니에요. ';
      if (s.pfh_el != null) txt += '연결 관측소의 계획홍수위 EL.' + s.pfh_el + 'm. ';
      txt += '바닥이 계획홍수위보다 낮다고 확인된 곳만 외수 위험으로 표시해요. 이 지도는 단계 판단에 쓰지 않아요. 자료: 기후에너지환경부 제방, 국토지리정보원 하천경계';
      $('dBufTxt').textContent = txt;
    }).catch(function () {});
  };
  if (BUF.data[u.id]) return draw(BUF.data[u.id]);
  fetch('/api/buffer?id=' + encodeURIComponent(u.id), {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (d) { BUF.data[u.id] = d; draw(d); }).catch(function () { BUF.id = null; });
}
function d3Target(u, m) {
  var fc = u.fc || {}, sfc = u.sfc || {};
  return {depth: +(fc[String(m)] || 0), stage: sfc[String(m)] != null ? +sfc[String(m)] : null};
}
function d3Caption(u, m, t) {
  if (u.scen) { var wn = m === 0 ? '지금' : (m < 60 ? m + '분 뒤' : (m / 60) + '시간 뒤');
    if (t.depth > 0) return '만약 펌프가 멈춘다면 ' + wn + ' 5cm에 닿아요. 그 이상은 계산하지 않아요 (만약의 계산, 예보 아님)';
    return u.scenMin != null ? '만약 펌프가 멈춘다면 ' + wn + '은 아직 5cm 전이에요 (만약의 계산, 예보 아님)' : (+u.rain1h > 0 ? '지금 비로는 펌프가 멈춰도 3시간 안에 5cm까지 차지 않는 것으로 계산돼요 (만약의 계산, 예보 아님)' : '지금은 비가 없어 물이 차지 않아요. 센 비를 넣어 보려면 아래 \'만약 ~라면 보기\'를 눌러 보세요'); }
  var when = m === 0 ? '지금' : (m < 60 ? m + '분 뒤' : (m / 60) + '시간 뒤');
  var d = t.depth < 0.01 ? '0cm' : (t.depth < 1 ? Math.round(t.depth * 100) + 'cm' : t.depth.toFixed(2) + 'm');
  var s = '계산상 ' + when + ' 수심 ' + d + (t.depth >= 0.3 ? ', 차가 지나가면 위험해요' : t.depth >= 0.05 ? ', 출동 준비 기준 5cm를 넘어요' : '') + ' (참고용)';
  if (t.stage != null && u.linked) s += '. 하천 수위 EL.' + t.stage.toFixed(2) + 'm';
  return s;
}
function d3Apply(u, m, instant) {
  var t = d3Target(u, m); D3.h = m;
  Array.prototype.forEach.call(document.querySelectorAll('.f3d-btns button'), function (b) { b.setAttribute('aria-pressed', String(+b.dataset.h === m)); });
  $('d3Cap').textContent = d3Caption(u, m, t);
  var rb = $('d3Rain'), rr = +u.rain1h || 0;
  if (rb) { rb.hidden = !(rr > 0.05); rb.textContent = '지금 비 시간당 ' + (rr < 10 ? rr.toFixed(1) : Math.round(rr)) + 'mm'; }
  if (!D3.v) return;
  if (instant) D3.v.jump(t.depth); else D3.v.set(t.depth, u.rain1h);
  D3.v.set(t.depth, u.rain1h);
}
function noCalc3d(u) {          // 펌프 용량을 모르는 지점: 물 높이를 지어내지 않는다. 박스 연장이 공식인 곳은 '만약 펌프가 멈추면' 시나리오로 3D 를 보여 준다
  var off = !!u.nocalc, f = $('f3d');
  var cv = f.querySelector('.f3d-cv'), bt = f.querySelector('.f3d-btns'), ct = f.querySelector('.card-t');
  if (cv) cv.hidden = false; if (bt) bt.hidden = false;
  var nt = f.querySelector('p.note'); if (nt) nt.hidden = off;     // '계산한 예상'이라는 설명은 계산하는 곳에만
  if (ct) ct.textContent = off ? '만약 펌프가 멈춘다면' : '앞으로 물이 얼마나 찰까요';
  var has = !!(off && u.est && u.est.min != null), es = $('dEst'); es.hidden = !has;
  u.scen = off;
  if (off) {                   // 화면 표시 전용 계산(서버 jamgi/estimate.py). 단계와 알림에는 쓰지 않는다. 5cm 에 닿는 시각 하나만 알아서 그 뒤는 '5cm 이상'으로만 그린다
    var m = has ? u.est.min : null, fc = {};
    [0, 10, 30, 60, 120].forEach(function (h) { fc[String(h)] = m != null && h >= m ? 0.05 : 0; });
    u.fc = fc; u.sfc = {}; u.scenMin = m;
    if (has) {
      $('dEstBig').textContent = m < 1 ? '펌프가 멈추면 곧 물이 차기 시작해요' : '펌프가 멈추면 약 ' + m + '분 뒤 물이 차기 시작해요';
      $('dEstNote').textContent = '5cm가 차는 시각이에요. ' + u.est.note;
    }
  }
  return false;
}
function render3d(u) {
  if (!$('f3d')) return;
  if (noCalc3d(u)) return;
  var fresh = D3.id !== u.id;
  if (fresh && $('dShape')) $('dShape').hidden = true;
  if (fresh) { D3.id = u.id; D3.h = 0; D3.info = null; if (D3.v) { D3.v.dispose(); D3.v = null; var o0 = $('d3'), c0 = document.createElement('canvas'); c0.id = 'd3'; c0.setAttribute('aria-label', o0.getAttribute('aria-label')); o0.parentNode.replaceChild(c0, o0); } $('d3Msg').hidden = false; $('d3Msg').textContent = '3D 불러오는 중'; $('d3Msg').onclick = null; }   // 다른 지하차도의 그림이 남지 않게
  d3Apply(u, D3.h, true);
  if (!fresh && D3.v) { D3.v.pause(false); return; }
  d3Lib().then(function () {
    if (!window.THREE || !window.JG3D) throw new Error('no3d');
    return fetch('/api/u3d?id=' + encodeURIComponent(u.id), {cache: 'no-store'}).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
  }).then(function (info) {
    if (!info || cur.view !== 'detail' || cur.id !== u.id) return;
    D3.info = info;
    var sn = $('dShape'); if (sn) { sn.textContent = info.note || ''; sn.hidden = !info.note; }
    if (D3.v) { D3.v.dispose(); D3.v = null; }
    var old = $('d3'), cv = document.createElement('canvas'); cv.id = 'd3'; cv.setAttribute('aria-label', old.getAttribute('aria-label')); old.parentNode.replaceChild(cv, old);
    D3.v = JG3D(cv, Object.assign({ name: u.name }, info.geom));
    $('d3Msg').hidden = true;
    var x = byId[u.id] || u; D3.v.jump(0); d3Apply(x, D3.h, false);
  }).catch(function (er) {
    if (u.nocalc && String(er && er.message) === '404') {          // 박스 길이도 모르는 곳: 모양 값을 지어내지 않고 3D 를 숨긴다
      var f = $('f3d'); f.querySelector('.f3d-cv').hidden = true; f.querySelector('.f3d-btns').hidden = true; f.querySelector('.card-t').textContent = '앞으로 물이 얼마나 찰까요';
      $('d3Cap').textContent = '박스 길이와 펌프 용량이 확인되지 않아 물 높이와 3D를 그리지 않아요. 비와 하천 상황으로만 알려 드려요. 담당자가 도로대장을 등록하면 바로 계산해요'; D3.id = null; return;
    }
    var gl = false; try { var c = document.createElement('canvas'); gl = !!(c.getContext('webgl') || c.getContext('experimental-webgl')); } catch (e) {}
    $('d3Msg').hidden = false;
    $('d3Msg').textContent = gl ? '3D를 불러오지 못했어요. 화면을 눌러 다시 시도해 주세요' : '이 기기에서는 3D를 볼 수 없어요';
    if (gl) $('d3Msg').onclick = function () { $('d3Msg').onclick = null; D3.id = null; render3d(u); };
  });
}
Array.prototype.forEach.call(document.querySelectorAll('.f3d-btns button'), function (b) {
  b.onclick = function () { var u = byId[cur.id]; if (!u) return; track('d3_' + b.dataset.h); d3Apply(u, +b.dataset.h, false); };
});

/* ------------------------------------------------------------ 홈 */
function itemRow(u, onclick) {
  var i = lvOf(u.level), li = el('li'), b = el('button', 'item ' + i.c);
  b.type = 'button';
  var t = el('div', 't'), nm = el('b', null, u.name);
  var sub = (u.minutes != null ? fmtMin(u.minutes) + ' 뒤 출동 준비 기준, ' : '') + (u.area || u.group || '') + (u.d != null ? ', ' + u.d.toFixed(1) + 'km' : '');
  t.appendChild(nm); t.appendChild(el('span', null, sub));
  b.appendChild(el('span', 'dot')); b.appendChild(t); b.appendChild(el('span', 'tag', i.t));
  b.onclick = onclick; li.appendChild(b); return li;
}
function filtered(rows) {
  var q = query.replace(/\s+/g, '').toLowerCase();
  var r = rows.filter(function (u) {
    if (group !== '전체' && gOf(u) !== group) return false;
    if (!q) return true;
    return (u.name + (u.area || '') + (u.group || '')).replace(/\s+/g, '').toLowerCase().indexOf(q) >= 0;
  });
  if (here) r.sort(function (a, b) { return a.d - b.d; });
  else r.sort(function (a, b) { return lvOf(b.level).r - lvOf(a.level).r || (a.minutes == null ? 1e9 : a.minutes) - (b.minutes == null ? 1e9 : b.minutes) || gOf(a).localeCompare(gOf(b), 'ko') || a.name.localeCompare(b.name, 'ko'); });
  return r;
}
function renderChips() {
  var present = {}; items.forEach(function (u) { present[gOf(u)] = 1; });
  var order = ['서울', '경기', '인천'].filter(function (g) { return present[g]; });
  Object.keys(present).sort().forEach(function (g) { if (order.indexOf(g) < 0) order.push(g); });
  var box = $('chips'); box.textContent = '';
  ['전체'].concat(order).forEach(function (g) {
    var b = el('button', 'fchip', g); b.type = 'button'; b.setAttribute('aria-pressed', g === group && (browsed || g !== '전체') ? 'true' : 'false');
    b.onclick = function () { group = g; shown = 12; browsed = true; renderHome(); }; box.appendChild(b);
  });
}
function countLv(rows) { var c = [0, 0, 0, 0, 0]; rows.forEach(function (u) { var r = lvOf(u.level).r; if (r >= 0) c[r]++; }); return c; }
function setHeroBar(c, scope) {
  var segs = $('heroBar').querySelectorAll('i'), tot = c.reduce(function (a, b) { return a + b; }, 0) || 1, up = c[1] + c[2] + c[3] + c[4];
  for (var k = 0; k < 5; k++) { segs[k].style.flexGrow = c[k] ? Math.max(c[k] / tot, 0.035) : 0; segs[k].hidden = !c[k]; }
  $('heroBar').hidden = false;
  $('heroBarT').textContent = scope + ' ' + tot.toLocaleString() + '곳 중 ' + (up ? '주의할 곳 ' + up.toLocaleString() + '곳' : '모두 괜찮아요');
}
function setLadder(r) {
  Array.prototype.forEach.call($('ladder').children, function (li, k) { if (k === r) li.setAttribute('aria-current', 'true'); else li.removeAttribute('aria-current'); });
}
function renderAlerts(rows) {
  var pool = rows.filter(function (u) { return lvOf(u.level).r >= 1 && (!here || u.d <= 30); });
  pool.sort(function (a, b) { return lvOf(b.level).r - lvOf(a.level).r || (a.minutes == null ? 1e9 : a.minutes) - (b.minutes == null ? 1e9 : b.minutes) || (here ? a.d - b.d : (a.name < b.name ? -1 : 1)); });
  var box = $('alertList'); box.textContent = '';
  pool.slice(0, 5).forEach(function (x) { box.appendChild(itemRow(x, function () { go('/u/' + x.id); })); });
  $('alertEmpty').hidden = pool.length > 0; box.hidden = !pool.length;
  $('alertT').textContent = here ? '내 주변 30km에서 주의할 곳' : '지금 주의할 곳';
  $('alertN').textContent = pool.length > 5 ? '위험한 순 5곳 / ' + pool.length.toLocaleString() + '곳' : '';
  $('alertEmpty').querySelector('b').textContent = here ? '내 주변은 지금 괜찮아요' : '지금은 모두 괜찮아요';
}
function renderHome() {
  var rows = withDist();
  if (!rows.length) { $('heroTxt').textContent = lastGen ? '표시할 지하차도가 없어요' : '불러오는 중'; return; }
  var ph = pickHero(rows), u = ph.item, hero = $('hero'), num = $('heroNum'), txt = $('heroTxt');
  num.hidden = true; $('heroChip').hidden = true;     // 큰 글씨가 곧 단계라서 같은 말을 표지로 또 쓰지 않는다
  var near = here ? rows.filter(function (x) { return x.d <= 10; }) : rows;
  if (!u) {
    setLvClass(hero, 'hero', ph.calm ? 'lv-safe' : 'lv-none'); picRetry($('heroImg')); $('heroImg').src = heroPic(0); setLadder(ph.calm ? 0 : -1);
    $('heroLabel').textContent = ph.calm ? '전국 지하차도' : ph.label;
    $('heroChip').textContent = ph.calm ? '괜찮아요' : '없음';
    if (ph.calm) { txt.textContent = '지금은 괜찮아요'; $('heroName').textContent = '비와 하천 수위가 평소와 같아요'; $('heroSub').textContent = '비가 오기 시작하면 위험한 곳부터 바로 알려 드려요'; setHeroBar(countLv(rows), '전국'); }
    else { txt.textContent = '30km 안에 지하차도가 없어요'; $('heroName').textContent = ''; $('heroSub').textContent = '지도에서 다른 지역을 볼 수 있어요'; $('heroBar').hidden = true; }
    $('heroGo').hidden = true; hero.onclick = null;
    $('summary').hidden = true;
    $('placeName').textContent = here ? '내 주변' : '전국';
  } else {
    var i = lvOf(u.level);
    setLvClass(hero, 'hero', i.c); picRetry($('heroImg')); $('heroImg').src = heroPic(i.r); setLadder(i.r);
    $('heroLabel').textContent = ph.label; $('heroChip').textContent = i.t;
    $('heroName').textContent = u.name + (u.d != null ? ' · ' + u.d.toFixed(1) + 'km' : ' · ' + (u.area || u.group || ''));
    txt.textContent = i.h;
    var sub = i.s;
    if (u.minutes != null && u.level !== '자료없음') sub = '계산상 ' + hhmm(Date.now() + u.minutes * 60000) + '쯤(' + fmtMin(u.minutes) + ' 뒤) 물이 5cm 차요. 담당자 출동 준비 기준이에요';
    else if (i.r === 0 && ncIdle(u)) sub = i.s + '. 이곳은 물 높이 대신 비와 하천을 봐요';
    $('heroSub').textContent = sub;
    setHeroBar(countLv(near), here ? '10km 안' : '전국');
    $('heroGo').hidden = false;
    var nst = here ? rows.reduce(function (a, b) { return b.d < a.d ? b : a; }, rows[0]) : null;
    $('placeName').textContent = here ? (nst.area || nst.group || '내 주변') : '전국';
    if (u.level === '자료없음' || !here) { $('summary').hidden = true; }
    else {
      $('summary').hidden = false;
      $('stRain').textContent = u.rain1h == null ? '-' : u.rain1h;
      var e = etaPair(u); $('stEta').textContent = e[0]; $('stEtaU').textContent = e[1];
      var r = riverPair(u); $('stRiverK').textContent = r[0]; $('stRiver').textContent = r[1]; $('stRiverU').textContent = r[2];
    }
    hero.onclick = function () { go('/u/' + u.id); };
  }
  var anyRain = rows.filter(function (x) { return (!here || x.d < 15) && x.rain1h > 0.5; }).length;
  $('greet').textContent = anyRain ? (here ? '지금 주변에 비가 와요' : '지금 비 오는 곳 ' + anyRain.toLocaleString() + '곳') : '지하차도 ' + rows.length.toLocaleString() + '곳을 5분마다 확인해요';
  $('bellDot').hidden = !rows.some(function (x) { return favs.indexOf(x.id) >= 0 && lvOf(x.level).r >= 2; });
  renderAlerts(rows);
  renderChips();
  var browsing = here || query || group !== '전체' || browsed;
  var list = browsing ? filtered(rows) : [], box = $('list'); box.textContent = '';
  list.slice(0, shown).forEach(function (x) { box.appendChild(itemRow(x, function () { go('/u/' + x.id); })); });
  if (browsing && !list.length) box.appendChild(el('li', 'empty', '찾는 지하차도가 없어요'));
  $('more').hidden = list.length <= shown;
  if (list.length > shown) $('more').textContent = '더 보기 (' + (list.length - shown).toLocaleString() + '곳)';
  $('listCount').textContent = browsing ? (here && !query ? '가까운 순 ' : '') + list.length.toLocaleString() + '곳' : '이름, 동네, 지역으로 찾아요';
  renderNudge(); if (cur.view === 'home') RT_AVOID = null;
  $('list').setAttribute('aria-label', here ? '가까운 순 지하차도 목록' : '지하차도 찾기 결과');
}

/* ------------------------------------------------------------ 상세 */
function renderDetail() {
  var u0 = byId[cur.id];
  if (!u0) { $('dName').textContent = '찾을 수 없는 지하차도예요'; return; }
  var u = Object.create(u0); u.d = here ? km(here, u0) : null;
  var i = lvOf(u.level);
  $('dName').textContent = u.name; $('dArea').textContent = (u.area || u.group || '') + (u.linked ? ', 하천 옆' : '') + (u.d != null ? ', ' + u.d.toFixed(1) + 'km' : '');
  var lc = $('dLevel'); lc.textContent = i.t; lc.className = 'chip lv-chip ' + i.c;
  setLvClass($('dStat'), 'dstat', i.c); $('dHead').textContent = i.h;
  $('dSub').textContent = (OFFICIAL[u.level] ? '담당자 단계: ' + OFFICIAL[u.level] + '. ' : '') + (i.r === 0 && u.nocalc ? i.s + '. 이곳은 물 높이 대신 비와 하천을 봐요' : i.s);
  picRetry($('dImg')); $('dImg').src = heroPic(i.r);
  var mn = $('dMin'); if (u.minutes != null) { mn.hidden = false; mn.textContent = fmtMin(u.minutes) + ' 뒤 출동 준비 기준'; } else mn.hidden = true;
  setBar(BAR_D, u);
  $('dTime').hidden = !(u.minutes != null && i.r <= 3 && u.level !== '자료없음');
  $('dsRain').textContent = u.rain1h == null ? '-' : u.rain1h + 'mm';
  var e = etaPair(u); $('dsEta').textContent = e[0];
  if (u.river && u.river_gap != null) { $('dsRiver').textContent = u.river_gap.toFixed(1) + 'm'; $('dsRiverK').textContent = '위험수위까지'; }
  else { $('dsRiver').textContent = '없음'; $('dsRiverK').textContent = '하천 수위'; }
  $('dsAt').textContent = u.minutes != null ? hhmm(Date.now() + u.minutes * 60000) : '-';
  // 쉬운 말 설명
  var s = [];
  if (u.level === '자료없음') s.push('지금은 판단할 자료를 받지 못했어요. 현장 안내를 따르세요.');
  else {
    if (u.rain_eta != null && u.rain_eta > 0) s.push('기상청 레이더에 비구름이 다가오는 모습이 보여요(관측 기준).');
    else if (u.rain_eta === 0) s.push('지금 비구름이 지나고 있어요.');
    if (u.rain1h > 0) s.push('최근 1시간 동안 ' + u.rain1h + 'mm의 비가 내렸어요.');
    if (u.river && u.river_gap != null) s.push(u.river + ' 수위는 위험수위까지 ' + u.river_gap.toFixed(1) + 'm 남았어요.');
    if (u.minutes != null) s.push('이 속도면 ' + hhmm(Date.now() + u.minutes * 60000) + '쯤 출동 준비 기준(5cm)에 닿을 수 있어요.');
    else if (i.r <= 1) s.push(i.r === 1 ? '아직 소리로 알릴 만큼은 아니에요. 5분마다 다시 계산해요.' : '지금은 비와 하천 수위가 평소와 같아요.');
    else s.push(u.message);
  }
  $('dWhy').textContent = s.join(' ');
  var TR = {A: '신뢰도 높음', B: '신뢰도 보통', C: '신뢰도 낮음'}, tr = u.trust || 'C';
  $('dTrust').className = 'trust t' + tr;
  $('dTrust').textContent = (TR[tr] || TR.C) + ' ' + tr + '등급. ' + (u.trust_note || '') + (tr === 'C' ? '. 현장 안내를 더 우선하세요' : '');
  $('dNote').textContent = (u.lrp ? '오송 재현용 시범 지점이에요. 넘치는 물은 오송 사고 한 건에 맞춘 제방 값으로 계산해요. ' : '') + (u.reason ? '근거: ' + u.reason + '. ' : '') + (u.linked ? '' : '하천 수위 대신 비의 양으로 판단해요. ') + (u.obs ? '자료 기준 ' + u.obs : '');
  renderNet(u);
  renderInputs(u);
  renderSplit(u);
  renderBuffer(u);
  $('dScn').href = '/scenario.html?id=' + encodeURIComponent(u.id);
  render3d(u0);
  $('dCta2').hidden = !(i.r >= 1);
  DETAIL_AVOID = i.r >= 1 ? u.name : null;
  $('dArtLabel').setAttribute('aria-label', u.name + ' 그림: ' + i.t + ' 단계의 모습(설명용 그림, 실제 화면 아님)');
  var on = favs.indexOf(u.id) >= 0; $('dBell').setAttribute('aria-pressed', on ? 'true' : 'false'); $('dBell').setAttribute('aria-label', on ? '지켜보기 끄기' : '이 지하차도 지켜보기');
}

/* ------------------------------------------------------------ 안전망: 실제 통제 정보·주민 제보·최악 조건(펌프 정지)·하천 감시 */
var REP_T = {water: '물이 고였어요', drain: '배수가 안 돼요', closed: '현장 통제 중', ok: '괜찮아요'};
function devId() { var d = store('jg_dev'); if (!d) { var a = new Uint8Array(12); (window.crypto || {}).getRandomValues ? crypto.getRandomValues(a) : a.forEach(function (_, i) { a[i] = Math.random() * 256; }); d = Array.prototype.map.call(a, function (x) { return ('0' + x.toString(16)).slice(-2); }).join(''); store('jg_dev', d); } return d; }
function renderNet(u) {
  var n = u.net || {}, s = [];
  if (n.control) s.push('국가교통정보센터에 ' + n.control + '부터 통제가 올라왔어요. 들어가지 마세요.');
  if (n.rep) { var r = Object.keys(n.rep).filter(function (k) { return n.rep[k] > 0; }).map(function (k) { return REP_T[k] + ' ' + n.rep[k] + '건'; }); if (r.length) s.push('최근 1시간 제보: ' + r.join(', ') + '.'); }
  if (n.pump_off != null) s.push('배수 펌프가 멈추면 ' + fmtMin(n.pump_off) + ' 뒤 출동 준비 기준에 닿아요.');
  if (n.river) { var rv = n.river; s.push(rv.name + ' 수위 ' + rv.wl + 'm' + (rv.to_wrn != null ? ', 홍수주의보 수위까지 ' + rv.to_wrn.toFixed(2) + 'm' : '') + '.'); }
  if (!s.length) s.push('들어온 통제 정보와 제보가 없어요. 들어오면 예측과 상관없이 바로 단계를 올려요.');
  $('dNetTxt').textContent = s.join(' ');
  $('dNetTxt').className = 'note' + (n.control ? ' net-ctl' : '');
}
Array.prototype.forEach.call(document.querySelectorAll('.rep-btns .rep'), function (b) {
  b.onclick = function () {
    var id = cur.id, k = b.dataset.k; if (!id) return;
    Array.prototype.forEach.call(document.querySelectorAll('.rep-btns .rep'), function (x) { x.disabled = true; });
    postJSON('/api/report', {id: id, k: k, dev: devId()}).then(function (r) {
      var m = $('dRepMsg'); m.hidden = false;
      m.textContent = r && r.ok ? (r.dup ? '이미 알려 주셨어요' : '고마워요. 두 사람 넘게 알리면 단계를 올려요') : '지금은 제보를 받지 못했어요. 잠시 뒤 다시 해 주세요';
    }).catch(function () { var m = $('dRepMsg'); m.hidden = false; m.textContent = '지금은 제보를 받지 못했어요.'; })
      .then(function () { setTimeout(function () { Array.prototype.forEach.call(document.querySelectorAll('.rep-btns .rep'), function (x) { x.disabled = false; }); }, 4000); });
  };
});

/* ------------------------------------------------------------ 알림(지켜보는 곳) */
function toggleFav(id) {
  var k = favs.indexOf(id); if (k >= 0) favs.splice(k, 1); else favs.push(id);
  store('jg_fav', favs); if (pushOn) pushSubscribe(); if (cur.view === 'detail') renderDetail(); if (cur.view === 'bell') renderBell(); renderHome();
}
function renderBell() {
  var rows = withDist().filter(function (u) { return favs.indexOf(u.id) >= 0; }), box = $('favList'); box.textContent = '';
  rows.sort(function (a, b) { return lvOf(b.level).r - lvOf(a.level).r; });
  rows.forEach(function (u) { box.appendChild(itemRow(u, function () { go('/u/' + u.id); })); });
  $('favEmpty').hidden = rows.length > 0;
  var ok = typeof Notification !== 'undefined' && Notification.permission === 'granted';
  $('btnNotify2').textContent = ok && notifyOn ? '알림 끄기' : '알림 켜기'; notifyTexts();
}
/* 앱을 닫아도 오는 알림(웹 푸시): 지켜보는 곳의 id 목록만 서버에 맡김. 위치·이름은 보내지 않음 */
var pushOn = false;
function pushOK() { return 'serviceWorker' in navigator && 'PushManager' in window && typeof Notification !== 'undefined'; }
function b64u(t) { var p = '='.repeat((4 - t.length % 4) % 4), r = atob((t + p).replace(/-/g, '+').replace(/_/g, '/')), o = new Uint8Array(r.length); for (var i = 0; i < r.length; i++) o[i] = r.charCodeAt(i); return o; }
function postJSON(u, o) { return fetch(u, {method: 'POST', cache: 'no-store', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(o)}).then(function (r) { return r.json(); }); }
function pushSubscribe() {
  if (!pushOK()) return Promise.resolve(false);
  return fetch('/api/push/key', {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (k) {
    if (!k || !k.key) return false;
    return navigator.serviceWorker.ready.then(function (reg) {
      return reg.pushManager.getSubscription().then(function (sub) { return sub || reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: b64u(k.key)}); });
    }).then(function (sub) { return postJSON('/api/push/sub', {sub: sub.toJSON(), ids: favs}); }).then(function (r) { return !!(r && r.ok); });
  }).catch(function () { return false; });
}
function pushUnsubscribe() {
  if (!pushOK()) return Promise.resolve();
  return navigator.serviceWorker.ready.then(function (reg) {
    return reg.pushManager.getSubscription().then(function (sub) {
      if (!sub) return;
      var j = sub.toJSON(); return postJSON('/api/push/unsub', {sub: j}).catch(function () {}).then(function () { return sub.unsubscribe(); });
    });
  }).catch(function () {});
}
var IN_APP = /KAKAOTALK|NAVER\(inapp|Instagram|FBAN|FBAV|DaumApps|; wv\)|\bLine\//i.test(navigator.userAgent || '');
function noNotifyMsg() {
  return IN_APP ? '카카오톡·인스타그램 같은 앱 안에서 연 화면에서는 알림을 켤 수 없어요. 메뉴(⋮ 또는 아래 점 세 개)에서 \'다른 브라우저로 열기\'를 눌러 크롬이나 삼성 인터넷으로 열어 주세요.'
    : '이 브라우저는 알림을 지원하지 않아요. 크롬이나 삼성 인터넷으로 열어 주세요. (아이폰은 사파리에서 \'홈 화면에 추가\'한 앱으로 열어야 해요)';
}
function notifyTexts() {
  setTimeout(function () { if (typeof renderNudge === 'function') renderNudge(); }, 0);
  if (typeof Notification === 'undefined') { $('notifyNote').textContent = noNotifyMsg(); return; }
  var on = notifyOn && Notification.permission === 'granted';
  if ($('notifyLbl')) $('notifyLbl').textContent = on ? '알림 켜짐' : '알림 켜기';
  $('notifyNote').textContent = !on ? '알림을 켜면 지켜보는 곳의 단계가 올라갈 때 알려드려요' :
    (pushOn ? '앱을 닫아도 알려드려요. 지켜보는 곳이 우회 고려 이상이 되면 알림이 와요' : '지금은 앱이 열려 있을 때만 알려드려요. 이 브라우저는 닫힌 뒤 알림을 못 받아요');
}
function enableNotify() {
  if (typeof Notification === 'undefined') { notifyTexts(); go('/bell'); return; }
  if (notifyOn && Notification.permission === 'granted') {            // 이미 켜져 있으면 끄기
    notifyOn = false; pushOn = false; store('jg_notify', false); pushUnsubscribe().then(function () { notifyTexts(); renderBell(); }); return;
  }
  Notification.requestPermission().then(function (r) {
    notifyOn = (r === 'granted'); store('jg_notify', notifyOn);
    if (!notifyOn) { if ($('notifyLbl')) $('notifyLbl').textContent = '알림 꺼짐'; $('notifyNote').textContent = '알림이 꺼져 있어요. 브라우저 설정에서 허용할 수 있어요.'; renderBell(); return; }
    pushSubscribe().then(function (ok) { pushOn = ok; if (ok) track('push_on'); notifyTexts(); renderBell(); });
  });
}
function notifyChanges() {
  var watch = {}; favs.forEach(function (id) { watch[id] = 1; });
  if (here) items.forEach(function (u) { if (km(here, u) <= 5) watch[u.id] = 1; });
  items.forEach(function (u) {
    var p = prevLevel[u.id];
    if (notifyOn && typeof Notification !== 'undefined' && Notification.permission === 'granted' && watch[u.id] && p !== undefined && lvOf(u.level).r > lvOf(p).r && lvOf(u.level).r >= 2) {
      try { new Notification(u.name + ', ' + lvOf(u.level).t, {body: u.message}); } catch (e) {}
    }
    prevLevel[u.id] = u.level;
  });
}

/* ------------------------------------------------------------ 지도 (Leaflet 은 처음 열 때 불러옴) */
function loadMapLib() {
  if (mapReady) return mapReady;
  mapReady = new Promise(function (ok, bad) {
    var css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/vendor/leaflet.css'; document.head.appendChild(css);
    var s = document.createElement('script'); s.src = '/vendor/leaflet.js'; s.onload = function () { L = window.L; ok(); }; s.onerror = function () { mapReady = null; bad(); };
    document.head.appendChild(s);
  });
  return mapReady;
}
function mkIcon(u, sel) {
  var i = lvOf(u.level);
  return L.divIcon({className: '', html: '<span class="mk ' + i.c + (sel ? ' sel' : '') + '"><i>' + MK[u.level || ''] + '</i></span>', iconSize: [34, 34], iconAnchor: [17, 17]});
}
function ensureMap() {
  return loadMapLib().then(function () {
    if (map) return;
    map = L.map('map', {zoomControl: false, attributionControl: true, minZoom: 7, maxZoom: 18});
    L.tileLayer('/tiles/{z}/{y}/{x}.png', {maxZoom: 18, attribution: '© VWorld'}).addTo(map);
    map.on('click', function () { selectOnMap(null); });
    var c = here || (pickHero(withDist()).item) || {lat: 36.5, lon: 127.5};
    map.setView([c.lat, c.lon], here || c.id ? 13 : 7);
  });
}
function renderMap() {
  $('mapMsg').hidden = true;
  ensureMap().then(function () {
    map.invalidateSize();
    items.forEach(function (u) {
      var m = markers[u.id];
      if (!m) { m = L.marker([u.lat, u.lon], {icon: mkIcon(u, false), keyboard: true, title: u.name}); m.on('click', function () { selectOnMap(u.id); }); m.addTo(map); markers[u.id] = m; m._lv = u.level; }
      else if (m._lv !== u.level) { m.setIcon(mkIcon(u, mapSel === u.id)); m._lv = u.level; }
    });
    drawMe(); if (mapSel) fillMapCard(mapSel);
    var pref = store('jg_rd'); if (!RD.on && pref !== 0) rdToggle(true); else if (RD.on && Date.now() - RD.loaded > 240000) rdLoad();
  }).catch(function () { $('mapMsg').hidden = false; });
}
function drawMe() {
  if (!map || !here) return;
  if (meMarker) meMarker.setLatLng([here.lat, here.lon]);
  else meMarker = L.marker([here.lat, here.lon], {icon: L.divIcon({className: '', html: '<span class="me"></span>', iconSize: [16, 16], iconAnchor: [8, 8]}), interactive: false, keyboard: false}).addTo(map);
}
function selectOnMap(id) {
  if (mapSel && markers[mapSel]) markers[mapSel].setIcon(mkIcon(byId[mapSel], false));
  mapSel = id;
  if (!id) { $('mCard').hidden = true; return; }
  if (markers[id]) markers[id].setIcon(mkIcon(byId[id], true));
  fillMapCard(id); $('mCard').hidden = false;
}
function fillMapCard(id) {
  var u0 = byId[id]; if (!u0) return;
  var u = Object.create(u0), i = lvOf(u.level);
  setBar(BAR_M, u);
  var lc = $('mLevel'); lc.textContent = i.t; lc.className = 'chip lv-chip ' + i.c;
  var dd = $('mDist'); if (here) { dd.hidden = false; dd.textContent = km(here, u).toFixed(1) + 'km'; } else dd.hidden = true;
  $('mName').textContent = u.name;
  $('mSub').textContent = (u.area || u.group || '') + (u.minutes != null ? ' · ' + fmtMin(u.minutes) + ' 뒤 출동 준비 기준' : ' · ' + u.message);
  $('mOpen').onclick = function () { track('map_pick', {u: id}); go('/u/' + id); };
}
/* ------------------------------------------------------------ 안전 길찾기 (위험한 지하차도를 피하는 길) */
var RT = {from: null, to: null, rmap: null, layer: null, busy: false, timers: {}, seq: {}};
function rtEls(w) { return w === 'from' ? {inp: $('rtFrom'), list: $('rtFromList')} : {inp: $('rtTo'), list: $('rtToList')}; }
function rtReady() { $('rtGo').disabled = !(RT.from && RT.to) || RT.busy; }
function rtSet(w, p) { RT[w] = p; var e = rtEls(w); e.inp.value = p ? p.name : ''; e.list.hidden = true; rtReady(); }
function rtEnter() { if (here && !RT.from) rtSet('from', {lat: here.lat, lon: here.lon, name: '내 위치'}); var a = $('rtAvoid'); if (a) { a.hidden = !RT_AVOID; a.textContent = RT_AVOID ? RT_AVOID + '처럼 지금 위험하거나 곧 위험해질 지하차도를 빼고 길을 찾아요. 도착지를 넣어 주세요.' : ''; } rtReady(); }
function rtSearch(w) {
  var e = rtEls(w), q = e.inp.value.trim(), n = (RT.seq[w] = (RT.seq[w] || 0) + 1);
  if (q.replace(/\s+/g, '').length < 2) { e.list.hidden = true; return; }
  fetch('/api/geocode?q=' + encodeURIComponent(q), {cache: 'no-store'}).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (d) {
    if (n !== RT.seq[w]) return;
    var it = (d.items || []).slice(0, 5); e.list.textContent = '';
    it.forEach(function (x) {
      var li = el('li'), b = el('button', 'rt-opt'); b.type = 'button';
      b.appendChild(el('b', null, x.name)); if (x.sub) b.appendChild(el('span', null, x.sub));
      b.onclick = function () { rtSet(w, {lat: x.lat, lon: x.lon, name: x.name}); }; li.appendChild(b); e.list.appendChild(li);
    });
    if (!it.length) e.list.appendChild(el('li', 'rt-none', '찾는 장소가 없어요. 다른 이름이나 주소로 찾아보세요'));
    e.list.hidden = false;
  }).catch(function () { e.list.textContent = ''; e.list.appendChild(el('li', 'rt-none', '지금은 장소를 찾지 못했어요')); e.list.hidden = false; });
}
function rtMsg(t) { var m = $('rtMsg'); m.hidden = !t; m.textContent = t || ''; }
function eul(n) { var c = (n || '').charCodeAt((n || '').length - 1); return c >= 0xAC00 && c <= 0xD7A3 && (c - 0xAC00) % 28 === 0 ? '를' : '을'; }
function rtMin(r) { return Math.max(1, Math.round(r.duration / 60)); }
function rtKm(r) { return (r.distance / 1000).toFixed(1); }
function rtNames(hs) { return hs.map(function (h) { var l = lvOf(h.level); return h.name + (h.soon ? '(곧 위험)' : '(' + l.t + ')'); }).join(', '); }
function rtMapInit() {
  return loadMapLib().then(function () {
    if (RT.rmap) return;
    RT.rmap = L.map('rtMap', {zoomControl: true, attributionControl: true, minZoom: 6, maxZoom: 18, scrollWheelZoom: false});
    L.tileLayer('/tiles/{z}/{y}/{x}.png', {maxZoom: 18, attribution: '© VWorld'}).addTo(RT.rmap);
    RT.layer = L.layerGroup().addTo(RT.rmap);
  });
}
function rtRender(d) {
  var rs = d.routes || [], fast = null, safe = null;
  rs.forEach(function (r) { if (r.kind === 'fast') fast = r; else if (r.kind === 'safe') safe = r; });
  var main = safe || fast; if (!main) { rtMsg('경로를 찾지 못했어요. 다른 장소로 다시 해보세요.'); return; }
  var sum = $('rtSum'), T = $('rtSumT'), S = $('rtSumS');
  if (safe && !fast) {
    sum.className = 'rt-sum'; T.textContent = '위험한 지하차도를 지나지 않아요';
    S.textContent = '약 ' + rtMin(safe) + '분 · ' + rtKm(safe) + 'km' + (d.danger_n ? ' · 지금 주의가 필요한 지하차도 ' + d.danger_n + '곳을 살펴봤어요' : ' · 지금 단계가 올라간 지하차도는 없어요');
  } else if (safe && fast) {
    var gap = Math.max(0, rtMin(safe) - rtMin(fast));
    sum.className = 'rt-sum warn'; T.textContent = '가장 빠른 길은 ' + fast.hits[0].name + eul(fast.hits[0].name) + ' 지나요. 피해서 가는 길을 찾았어요';
    S.textContent = '피해 가는 길은 약 ' + rtMin(safe) + '분 · ' + rtKm(safe) + 'km (가장 빠른 길보다 ' + (gap > 0 ? gap + '분 더' : '비슷하게') + ' 걸려요)' + (safe.via ? ' · 일부러 돌아가는 경로예요' : '');
  } else {
    sum.className = 'rt-sum bad'; T.textContent = '지금은 피해서 갈 수 있는 길을 찾지 못했어요';
    S.textContent = '가장 빠른 길(약 ' + rtMin(fast) + '분)이 지나는 위험 지하차도: ' + rtNames(fast.hits) + '. 출발을 미루거나 현장 안내를 따르세요.';
  }
  $('rtRes').hidden = false;
  track(!safe ? 'rt_none' : (safe.via ? 'rt_detour' : 'rt_safe'));
  var hitsShown = (fast && fast.hits.length) ? fast.hits : (safe ? [] : main.hits);
  var box = $('rtHits'); box.textContent = ''; $('rtHitsT').hidden = !hitsShown.length;
  hitsShown.forEach(function (h) { var u = byId[h.id]; if (u) box.appendChild(itemRow(Object.assign(Object.create(u), {d: null}), function () { go('/u/' + h.id); })); });
  rtMapInit().then(function () {
    RT.layer.clearLayers(); RT.rmap.invalidateSize();
    var pts = [];
    function line(r, opt) { var ll = r.path; L.polyline(ll, opt).addTo(RT.layer); pts = pts.concat(ll); }
    if (fast && safe) line(fast, {color: '#8A94A8', weight: 5, opacity: .85, dashArray: '8 8'});
    line(main, {color: safe ? '#1FA971' : '#F07A2B', weight: 6, opacity: .95});
    hitsShown.forEach(function (h) { L.circleMarker([h.lat, h.lon], {radius: 9, color: '#fff', weight: 3, fillColor: '#D8452E', fillOpacity: 1}).bindTooltip(h.name).addTo(RT.layer); });
    var p0 = main.path[0], p1 = main.path[main.path.length - 1];
    L.circleMarker(p0, {radius: 7, color: '#fff', weight: 3, fillColor: '#2F6BF0', fillOpacity: 1}).addTo(RT.layer);
    L.circleMarker(p1, {radius: 7, color: '#fff', weight: 3, fillColor: '#0E1D3A', fillOpacity: 1}).addTo(RT.layer);
    RT.rmap.fitBounds(L.latLngBounds(pts), {padding: [20, 20]});
  }).catch(function () { $('rtMap').hidden = true; });
}
function rtGo() {
  if (!(RT.from && RT.to) || RT.busy) return;
  RT.busy = true; rtReady(); rtMsg('안전한 길을 찾고 있어요…'); $('rtRes').hidden = true; track('rt_go');
  var f = RT.from.lon.toFixed(5) + ',' + RT.from.lat.toFixed(5), t = RT.to.lon.toFixed(5) + ',' + RT.to.lat.toFixed(5);
  fetch('/api/saferoute?from=' + f + '&to=' + t, {cache: 'no-store'}).then(function (r) {
    if (r.status === 429) throw new Error('rate');
    if (!r.ok) throw new Error('http');
    return r.json();
  }).then(function (d) {
    if (d.code === 'OK') { rtMsg(''); rtRender(d); }
    else if (d.code === 'TooNear') rtMsg('출발지와 도착지가 너무 가까워요.');
    else if (d.code === 'Cap') rtMsg('오늘 길찾기를 쓸 수 있는 횟수가 다 찼어요. 내일 다시 해보세요.');
    else rtMsg('지금은 길찾기를 쓸 수 없어요. 잠시 뒤에 다시 해보세요.');
  }).catch(function (e) { rtMsg(e && e.message === 'rate' ? '너무 자주 눌렀어요. 잠시 뒤에 다시 해보세요.' : '길을 찾지 못했어요. 인터넷 연결을 확인해 주세요.'); })
    .then(function () { RT.busy = false; rtReady(); });
}
['from', 'to'].forEach(function (w) {
  var e = rtEls(w);
  e.inp.oninput = function () { RT[w] = null; rtReady(); clearTimeout(RT.timers[w]); RT.timers[w] = setTimeout(function () { rtSearch(w); }, 450); };
  e.inp.onkeydown = function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); clearTimeout(RT.timers[w]); rtSearch(w); } };
});
$('rtHere').onclick = function () { locate(function () { if (here) rtSet('from', {lat: here.lat, lon: here.lon, name: '내 위치'}); }); };
$('rtGo').onclick = rtGo;
var RT_AVOID = null, DETAIL_AVOID = null;
$('dCta').onclick = function () { track('rt_from_detail'); RT_AVOID = DETAIL_AVOID; go('/route'); };
$('dCta2').onclick = function () { track('rt_from_warn'); RT_AVOID = DETAIL_AVOID; go('/route'); };
document.querySelectorAll('[data-trust]').forEach(function (b) { b.onclick = function () { track('trust_link'); go('/info'); setTimeout(function () { var g = $('guide'); if (g) g.open = true; var t = $('trust'); if (t) t.scrollIntoView({behavior: 'smooth', block: 'start'}); }, 80); }; });
document.querySelectorAll('.ladder-more,#ladder').forEach(function (b) { b.onclick = function () { track('ladder'); go('/info'); setTimeout(function () { var g = $('guide'); if (g) g.open = true; var t = document.querySelector('#guide .legend'); if (t) t.scrollIntoView({behavior: 'smooth', block: 'center'}); }, 80); }; });
/* 홈 알림 권유: 알림이 꺼져 있고 '다음에'를 누른 지 3일이 안 됐으면 숨김 */
function renderNudge() {
  var n = $('nudge'); if (!n) return;
  var on = notifyOn && typeof Notification !== 'undefined' && Notification.permission === 'granted';
  var snooze = store('jg_nudge') || 0;
  n.hidden = on || typeof Notification === 'undefined' || Notification.permission === 'denied' || Date.now() - snooze < 3 * 864e5;
}
$('ngOn').onclick = function () { track('notify_nudge'); enableNotify(); setTimeout(renderNudge, 1500); };
$('ngX').onclick = function () { store('jg_nudge', Date.now()); renderNudge(); };

/* ------------------------------------------------------------ 라우팅 */
var TITLES = {home: '홈', map: '지도', bell: '알림', info: '안내', detail: '상세', route: '길찾기'};
/* 익명 이용 통계: 이벤트 이름과 지하차도 id·지역 이름만 보냄. 검색어·위치는 보내지 않음. 이용 안내에서 끌 수 있음 */
function track(e, p) {
  if (store('jg_noev')) return;
  var qs = 'e=' + encodeURIComponent(e);
  if (p) Object.keys(p).forEach(function (k) { if (p[k] != null) qs += '&' + k + '=' + encodeURIComponent(p[k]); });
  try { fetch('/api/ev?' + qs, {cache: 'no-store', keepalive: true, credentials: 'same-origin'}).catch(function () {}); } catch (x) {}
}
var lastTracked = '', searchTimer = null;
function go(path) { location.hash = '#' + path; }
function route() {
  var h = (location.hash || '#/').slice(1), m;
  var view = 'home', id = null;
  if ((m = h.match(/^\/u\/([\w\-]+)$/))) { view = 'detail'; id = m[1]; }
  else if (h === '/map') view = 'map'; else if (h === '/bell') view = 'bell'; else if (h === '/info') view = 'info'; else if (h === '/route') view = 'route';
  cur = {view: view, id: id};
  if (view !== 'detail' && D3.v) D3.v.pause(true);
  if (view !== 'map' && RD.on) clearTimeout(RD.timer); else if (view === 'map' && RD.on && RD.play && RD.frames.length) rdSetPlay(true);
  var tk = view + ':' + (id || ''); if (tk !== lastTracked) { lastTracked = tk; if (view === 'detail') track('detail', {u: id}); else track('v_' + view); }
  ['home', 'detail', 'map', 'bell', 'info', 'route'].forEach(function (v) { $('v-' + v).hidden = v !== view; });
  var tab = view === 'detail' ? 'home' : (view === 'route' ? 'map' : view);
  Array.prototype.forEach.call(document.querySelectorAll('.nav a'), function (a) { if (a.dataset.tab === tab) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  document.title = (view === 'detail' && byId[id] ? byId[id].name + ' · ' : '') + '골든타임 AI';
  if (view !== 'map') window.scrollTo(0, 0);
  if (view === 'info' && window.__fbScroll) { window.__fbScroll = 0; setTimeout(function () { var f = $('fb'); if (f) f.scrollIntoView(); }, 50); }
  renderAll();
}
function renderAll() {
  if (cur.view === 'home') renderHome(); else if (cur.view === 'detail') renderDetail(); else if (cur.view === 'bell') renderBell(); else if (cur.view === 'map') renderMap(); else if (cur.view === 'route') rtEnter();
  fresh();
}
function fresh() {
  var f = $('fresh');
  if (!lastGen) { f.textContent = '자료를 불러오지 못했어요'; f.className = 'fresh stale'; return; }
  var min = Math.max(0, Math.round((Date.now() - new Date(lastGen).getTime()) / 60000));
  f.textContent = min >= 30 ? '자료가 ' + min + '분 지났어요. 현장 안내를 따르세요' : '자료 기준 ' + lastGen.slice(11, 16) + ', 5분마다 새로 받아요';
  f.className = 'fresh' + (min >= 30 ? ' stale' : '');
}

/* ------------------------------------------------------------ 불러오기 */
function load() {
  return fetch('/api/citizen', {cache: 'no-store'}).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (d) {
    load.fails = 0; items = d.items || []; lastGen = d.generated; byId = {}; items.forEach(function (u) { byId[u.id] = u; });
    $('offline').hidden = true; notifyChanges(); renderAll();
  }).catch(function () { $('offline').hidden = false; renderAll(); if ((load.fails = (load.fails || 0) + 1) <= 6) setTimeout(load, 10000 * load.fails); });
}
function locate(cb) {
  $('locNote').hidden = false;
  if (!navigator.geolocation) { $('locNote').textContent = '이 기기는 위치 확인을 지원하지 않아요'; return; }
  $('locNote').textContent = '위치를 확인하는 중이에요';
  navigator.geolocation.getCurrentPosition(function (p) {
    here = {lat: p.coords.latitude, lon: p.coords.longitude};
    $('locNote').textContent = '내 위치 기준이에요. 위치는 이 기기 안에서만 써요';
    renderAll(); if (cb) cb();
  }, function () { $('locNote').textContent = '위치를 확인하지 못해 위험한 순서로 보여 드려요'; }, {timeout: 8000, maximumAge: 60000});
}

/* ------------------------------------------------------------ 시작 */
favs = store('jg_fav') || []; if (!Array.isArray(favs)) favs = [];
notifyOn = !!store('jg_notify') && typeof Notification !== 'undefined' && Notification.permission === 'granted';
notifyTexts();
if (notifyOn) pushSubscribe().then(function (ok) { pushOn = ok; notifyTexts(); renderBell(); });
$('btnLoc').onclick = function () { track('locate'); locate(); };
$('btnNotify').onclick = $('btnNotify2').onclick = function () { track('notify'); enableNotify(); };
$('btnBellTop').onclick = function () { go('/bell'); };
$('more').onclick = function () { shown += 20; renderHome(); };
$('q').oninput = function () { query = this.value; shown = 12; renderHome();
  clearTimeout(searchTimer);
  if (query.replace(/\s+/g, '').length >= 2) searchTimer = setTimeout(function () { var r = filtered(items); track('search', {r: r.length ? 1 : 0, g: r.length ? (r[0].group || '') : null}); }, 1500); };
$('dBack').onclick = function () { if (history.length > 1) history.back(); else go('/'); };
$('dBell').onclick = function () { track('fav'); toggleFav(cur.id); };
$('dShare').onclick = function () {
  track('share');
  var u = byId[cur.id]; if (!u) return;
  var data = {title: u.name + ' · 골든타임 AI', text: u.name + ' 지금 상태: ' + lvOf(u.level).t + (u.level === '정상' ? ' (위험이 없다는 뜻은 아니에요)' : ''), url: location.href.split('#')[0]};
  if (navigator.share) navigator.share(data).catch(function () {}); else if (navigator.clipboard) navigator.clipboard.writeText(data.url).catch(function () {});
};
$('mLoc').onclick = function () { locate(function () { if (map && here) map.setView([here.lat, here.lon], 14); }); };
Array.prototype.forEach.call(document.querySelectorAll('[data-go]'), function (b) { b.onclick = function () { go(b.dataset.go === 'home' ? '/' : '/' + b.dataset.go); }; });
window.addEventListener('hashchange', route);
Array.prototype.forEach.call(document.querySelectorAll('[data-replay]'), function (a) { a.onclick = function () { track('replay_' + a.dataset.replay); }; });
(function () { var c = $('evOff'); if (!c) return; c.checked = !!store('jg_noev');
  c.onchange = function () { if (c.checked) { track('optout'); store('jg_noev', true); } else store('jg_noev', false); }; })();
track('open');
document.addEventListener('visibilitychange', function () { if (!document.hidden) { fresh(); load(); } });
/* ------------------------------------------------------------ 비구름(기상청 레이더): 지난 1시간 움직임을 지도 위에 재생 */
var RD = {on: false, ready: false, frames: [], layers: [], k: 0, timer: null, play: true, key: '', loaded: 0};
function rdHM(t) { return t.slice(11, 16); }
function rdShow(k) {
  RD.k = k;
  RD.layers.forEach(function (l, i) { l.setOpacity(i === k ? 0.82 : 0); });
  var f = RD.frames[k]; if (!f) return;
  var last = k === RD.frames.length - 1;
  $('rdTime').textContent = rdHM(f.t) + (last ? ' 최신' : '');
  Array.prototype.forEach.call($('rdTicks').children, function (b, i) { b.className = i <= k ? 'on' : ''; });
}
function rdTick() {
  if (!RD.frames.length) return;
  var k = RD.k + 1; if (k >= RD.frames.length) k = 0;
  rdShow(k);
  clearTimeout(RD.timer); if (RD.play) RD.timer = setTimeout(rdTick, k === RD.frames.length - 1 ? 1800 : 650);
}
function rdSetPlay(on) {
  RD.play = on; clearTimeout(RD.timer);
  $('rdPlayIc').setAttribute('d', on ? 'M6 4h4v16H6zM14 4h4v16h-4z' : 'M7 4v16l13-8z'); $('rdPlay').setAttribute('aria-label', on ? '일시정지' : '재생');
  if (on) RD.timer = setTimeout(rdTick, 650);
}
function rdLoad() {
  if (!RD.on || !map) return;
  RD.loaded = Date.now();
  fetch('/radar/index.json', {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
    if (!RD.on) return;
    if (!d || !d.frames || !d.frames.length) { $('rdTime').textContent = '-'; $('rdNote').textContent = '레이더 자료를 준비하고 있어요'; return; }
    var key = d.frames.map(function (f) { return f.f; }).join(',');
    if (key === RD.key) return;
    RD.key = key;
    RD.layers.forEach(function (l) { map.removeLayer(l); });
    RD.frames = d.frames;
    RD.layers = d.frames.map(function (f) { return L.imageOverlay('/radar/' + f.f, d.bounds, {opacity: 0, interactive: false, className: 'rdl'}).addTo(map); });
    var tk = $('rdTicks'); tk.textContent = ''; d.frames.forEach(function () { tk.appendChild(document.createElement('b')); });
    var wet = d.frames[d.frames.length - 1].wet || 0;
    $('rdNote').textContent = wet > 0.002 ? '파란색이 지금 비 오는 곳' : '지금은 비구름이 거의 없어요';
    rdShow(d.frames.length - 1); rdSetPlay(RD.play);
  }).catch(function () { $('rdNote').textContent = '레이더를 불러오지 못했어요'; });
}
function rdToggle(on) {
  RD.on = on; store('jg_rd', on ? 1 : 0);
  $('rdBtn').setAttribute('aria-pressed', on ? 'true' : 'false'); $('rdBar').hidden = !on;
  if (on) { RD.key = ''; rdLoad(); }
  else { clearTimeout(RD.timer); RD.layers.forEach(function (l) { map.removeLayer(l); }); RD.layers = []; RD.frames = []; }
}
$('rdBtn').onclick = function () { track(RD.on ? 'rd_off' : 'rd_on'); rdToggle(!RD.on); };
$('rdPlay').onclick = function () { rdSetPlay(!RD.play); };
/* ------------------------------------------------------------ 의견 남기기: 항목 선택(횟수만) + 아쉬운 점 글(선택) */
(function () {
  var done = store('jg_fb') || {}; if (typeof done !== 'object' || Array.isArray(done)) done = {};
  var btns = Array.prototype.slice.call(document.querySelectorAll('[data-fb]'));
  function mark(b) { b.setAttribute('aria-pressed', 'true'); b.disabled = true; }
  btns.forEach(function (b) {
    if (done[b.dataset.fb]) mark(b);
    b.onclick = function () {
      var o = b.dataset.fb; if (done[o]) return;
      done[o] = 1; store('jg_fb', done); mark(b);
      postJSON('/api/fb', {o: o}).catch(function () {});
      if (o === 'fb_sad' || o === 'fb_meh') { $('fbText').focus(); }
    };
  });
  $('fbSend').onclick = function () {
    var t = $('fbText').value.trim(), o = done.fb_sad ? 'fb_sad' : done.fb_meh ? 'fb_meh' : 'fb_note';
    if (!t) { $('fbText').focus(); return; }
    postJSON('/api/fb', {o: o, t: t}).catch(function () {});
    $('fbText').value = ''; $('fbThanks').hidden = false;
  };
  $('fbLink').onclick = function () { window.__fbScroll = 1; };
})();
if ('serviceWorker' in navigator) { navigator.serviceWorker.register('/sw.js').catch(function () {}); }
route(); load(); setInterval(load, 300000); setInterval(fresh, 60000);
