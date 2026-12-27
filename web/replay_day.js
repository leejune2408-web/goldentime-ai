'use strict';
/* 그날 다시 보기: 2026년 여름 실제 폭우 날을 앱과 같은 규칙으로 10분마다 다시 계산한 결과(/replay_days.json)를 재생.
   서버 자료는 textContent 로만 넣는다(HTML 해석 금지). 인라인 style 대신 CSSOM 만 쓴다(CSP). */
var LVN = [['올라간 단계 없음', 'lv-none', '#9AA6B8'], ['지켜보기', 'lv-info', '#F2C14E'], ['우회 고려', 'lv-watch', '#F07A2B'], ['우회 권장', 'lv-danger', '#D8452E'], ['진입 자제 권고', 'lv-stop', '#7A1B10']];
var D = null, day = null, sl = document.getElementById('sl'), map = null, dots = [], feat = 0, timer = null, playing = false;
function $(i) { return document.getElementById(i); }
function el(t, c, x) { var e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; }
function pad(n) { return (n < 10 ? '0' : '') + n; }
function tOf(k) { var a = day.t0.split(' ')[1].split(':'), m = +a[0] * 60 + +a[1] + k * 10; return pad(Math.floor(m / 60) % 24) + ':' + pad(m % 60); }
function dayOf(k) { var a = day.t0.split(' ')[1].split(':'); return (+a[0] * 60 + +a[1] + k * 10) >= 1440 ? '' : '전날 '; }
function kOf(hm) { var a = day.t0.split(' ')[1].split(':'), b = hm.split(':'), m = +b[0] * 60 + +b[1] - (+a[0] * 60 + +a[1]); if (m < 0) m += 1440; return Math.round(m / 10); }
function lv(k, j) { return +day.levels[k].charAt(j); }
function track(e) { try { fetch('/api/ev?e=' + e, {cache: 'no-store', keepalive: true, credentials: 'same-origin'}).catch(function () {}); } catch (x) {} }
function fmtMin(m) { return m >= 60 ? Math.floor(m / 60) + '시간' + (m % 60 ? ' ' + (m % 60) + '분' : '') : m + '분'; }

function firstAt(j, minLv, from) { for (var k = from || 0; k < day.n; k++) if (lv(k, j) >= minLv) return k; return -1; }
function stableFirst(j, minLv) {                      // 30분 이상 이어진 첫 신호(잠깐 켜졌다 꺼진 것은 제외)
  for (var k = 0; k + 2 < day.n; k++) if (lv(k, j) >= minLv && lv(k + 1, j) >= minLv && lv(k + 2, j) >= minLv) return k;
  return -1;
}

function initMap() {
  map = L.map('rmap', {zoomControl: true, attributionControl: true, minZoom: 6, maxZoom: 14});
  L.tileLayer('/tiles/{z}/{y}/{x}.png', {maxZoom: 18, attribution: '© VWorld'}).addTo(map);
  D.ids.forEach(function (id, j) {
    var c = L.circleMarker([D.lat[j], D.lon[j]], {radius: 5, weight: 1, color: '#fff', fillOpacity: 0.95, fillColor: LVN[0][2]});
    c.bindTooltip(D.names[j]); c.on('click', function () { feat = j; renderFeat(); track('replay_day'); });
    c.addTo(map); dots.push(c);
  });
}

function pickDay(i) {
  day = D.days[i]; feat = Math.max(0, D.ids.indexOf(day.featured.id));
  Array.prototype.forEach.call($('days').children, function (b, k) { b.setAttribute('aria-selected', String(k === i)); });
  $('dTitle').textContent = day.title;
  sl.max = day.n - 1;
  var start = kOf('00:00');
  sl.value = start;
  // 공식 경보 목록
  var ol = $('offi'); ol.textContent = '';
  day.official.forEach(function (o) {
    var li = el('li'); li.appendChild(el('b', null, o[0])); li.appendChild(document.createTextNode(' ' + o[1] + ' 경보'));
    if (o[2] != null) li.appendChild(el('span', 'ahead', o[2] >= 360 ? ', 이 앱이 6시간 넘게 먼저' : ', 이 앱이 ' + fmtMin(o[2]) + ' 먼저'));
    li.dataset.k = kOf(o[0]); ol.appendChild(li);
  });
  // 시간 막대 표시
  var mk = $('marks'); mk.textContent = '';
  var kr = kOf(day.featured.real); var s = el('span', 'r', day.featured.real + ' 실제 차단'); s.style.left = Math.min(94, Math.max(6, kr / (day.n - 1) * 100)) + '%'; mk.appendChild(s);
  var kf = firstAt(feat, 1, Math.max(0, kr - 36)); if (kf >= 0 && kf <= kr) { var g = el('span', 'g', tOf(kf) + ' 이 앱 신호, ' + fmtMin((kr - kf) * 10) + ' 먼저'); g.style.left = Math.min(94, Math.max(6, kf / (day.n - 1) * 100)) + '%'; mk.appendChild(g); }
  show();
}

function renderFeat() {
  var k = +sl.value, j = feat, L_ = lv(k, j), i = LVN[L_];
  $('fName').textContent = D.names[j];
  $('fArea').textContent = D.area[j] + ', 우량계 ' + D.gkm[j] + 'km';
  $('fChip').textContent = i[0]; $('fChip').className = 'chip lv-chip ' + i[1];
  var t = tOf(k), lead = (day.leads[D.ids[j]] || {})[t];
  $('fMin').textContent = L_ >= 2 && lead != null ? fmtMin(lead) + ' 뒤 출동 준비 기준 예상' : '';
  var r = day.rain[D.gauge[j]] || {r1: [], p60: []}, r1 = r.r1[k], p60 = r.p60[k], w = [];
  if (r1 != null) w.push('지난 1시간 비 ' + r1 + 'mm');
  var po = (day.worst_pump_off[D.ids[j]] || {})[t];
  if (po != null) w.push('펌프가 멈추면 ' + fmtMin(po) + ' 뒤 출동 준비 기준');
  $('fWhy').textContent = w.join('. ') || '비 없음';
  $('fReal').textContent = feat === D.ids.indexOf(day.featured.id) ? '실제: ' + day.featured.real_note : '';
  // 알림 기록(이 지하차도를 지켜봤다면)
  var ol = $('notes'); ol.textContent = ''; var prev = 0, n = 0, last = -99;
  for (var q = 0; q <= k; q++) {
    var v = lv(q, j);
    if (v >= 1 && v > prev && q - last >= 3) {
      var li = el('li', v >= 2 ? 'loud' : 'quiet');
      li.appendChild(el('b', null, dayOf(q) + tOf(q) + (v >= 2 ? ' 소리 알림' : ' 조용한 알림')));
      li.appendChild(el('span', null, (v >= 4 ? '' : '') + (v >= 4 ? '들어가지 않기를 권해요' : v === 3 ? '다른 길을 권해요' : v === 2 ? '물이 찰 수 있어요' : '비와 하천 수위를 지켜보고 있어요')));
      ol.insertBefore(li, ol.firstChild); n++; last = q;
    }
    prev = v;
  }
  if (!n) ol.appendChild(el('li', 'empty', '아직 알림 없음'));
}

function show() {
  var k = +sl.value, c = [0, 0, 0, 0, 0];
  $('now').textContent = dayOf(k) + tOf(k);
  for (var j = 0; j < D.ids.length; j++) {
    var v = lv(k, j); c[v]++;
    dots[j].setStyle({fillColor: LVN[v][2], radius: v >= 2 ? 7 : 5});
    if (v >= 2) dots[j].bringToFront();
  }
  $('cnt').textContent = '지켜보기 이상 ' + (c[1] + c[2] + c[3] + c[4]) + '곳, 우회 고려 이상 ' + (c[2] + c[3] + c[4]) + '곳';
  var bars = $('bars'); bars.textContent = '';
  for (var v = 1; v <= 4; v++) { var b = el('span', 'bar s' + v, LVN[v][0] + ' ' + c[v]); bars.appendChild(b); }
  Array.prototype.forEach.call($('offi').children, function (li) { li.classList.toggle('past', +li.dataset.k <= k); });
  renderFeat();
}

function play() {
  playing = !playing; $('playIc').setAttribute('d', playing ? 'M6 4h4v16H6zM14 4h4v16h-4z' : 'M7 4v16l13-8z');
  $('play').setAttribute('aria-label', playing ? '멈춤' : '재생');
  if (playing) { track('replay_day_play'); if (+sl.value >= day.n - 1) sl.value = 0; timer = setInterval(function () { if (+sl.value >= day.n - 1) { play(); return; } sl.value = +sl.value + 1; show(); }, 450); }
  else clearInterval(timer);
}

fetch('/replay_days.json', {credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (d) {
  D = d; $('note').textContent = d.note;
  d.days.forEach(function (x, i) { var b = el('button', 'fchip', x.day.slice(5).replace('-', '월 ') + '일'); b.type = 'button'; b.setAttribute('role', 'tab'); b.onclick = function () { pickDay(i); }; $('days').appendChild(b); });
  initMap();
  pickDay(0);
  var g = D.ids.indexOf(day.featured.id); if (g >= 0) map.setView([D.lat[g], D.lon[g]], 9); else map.setView([36.5, 127.5], 7);
  $('days').addEventListener('click', function () { var g2 = D.ids.indexOf(day.featured.id); if (g2 >= 0) map.setView([D.lat[g2], D.lon[g2]], 9); });
  sl.oninput = show; $('play').onclick = play;
  track('replay_day');
}).catch(function () { $('dTitle').textContent = '재현 자료를 불러오지 못했어요'; });
