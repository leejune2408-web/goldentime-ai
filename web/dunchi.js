'use strict';
/* 둔치·하상 주차장 확장 시범: /api/dunchi 결과를 지도와 목록으로 보여준다. 서버 자료는 textContent 로만 넣는다. */
var LV = {0: ['정상', '#2F8F62'], 1: ['옮길 준비', '#D9A21B'], 2: ['차를 옮기세요', '#E06A2A'], 3: ['잠기기 시작', '#D23A26'], 4: ['진입 자제 권고', '#B42A18']};
function $(i) { return document.getElementById(i); }
function el(t, c, x) { var e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; }
function fmt(m) { return m >= 60 ? Math.floor(m / 60) + '시간' + (m % 60 ? ' ' + Math.round(m % 60) + '분' : '') : Math.round(m) + '분'; }
try { fetch('/api/ev?e=dunchi', {cache: 'no-store', keepalive: true, credentials: 'same-origin'}).catch(function () {}); } catch (x) {}

fetch('/api/dunchi', {credentials: 'same-origin', cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (d) {
  $('dTime').textContent = d.time + ' 기준, 5분마다 새로 받아요';
  if (d.note) $('dNote').textContent = d.note;
  var map = L.map('dmap', {minZoom: 6, maxZoom: 16});
  L.tileLayer('/tiles/{z}/{y}/{x}.png', {maxZoom: 18, attribution: '© VWorld'}).addTo(map);
  var pts = [], ol = $('dList'); ol.textContent = '';
  d.lots.sort(function (a, b) { return (b.level || 0) - (a.level || 0); });
  d.lots.forEach(function (p) {
    var lv = LV[p.level == null ? 0 : p.level] || LV[0];
    var c = L.circleMarker([p.lat, p.lon], {radius: 7, weight: 1, color: '#fff', fillOpacity: 0.95, fillColor: lv[1]});
    c.bindTooltip(p.name + ', ' + lv[0]); c.addTo(map); pts.push([p.lat, p.lon]);
    var li = el('li', p.level >= 2 ? 'loud' : 'quiet');
    li.appendChild(el('b', null, p.name + ', ' + (p.level == null ? '자료 없음' : lv[0])));
    li.appendChild(el('span', null, (p.area ? p.area + ', ' : '') + (p.spaces ? p.spaces + '면. ' : '') + (p.why || (p.station + ' 관측소 ' + p.km + 'km'))));
    ol.appendChild(li);
  });
  if (pts.length) map.fitBounds(pts, {padding: [20, 20]});
  var E = d.eval, box = $('dEval');
  if (E) {                                            // 숫자 세 개만 크게, 나머지는 '자세히'에 접어 둔다
    var D = E.detail || {}, t1 = (D.tier1_clf || {}).test, t2 = (D.tier2_ai || {}).test;
    if (t1 && t2) {
      var g = el('div', 'dk');
      [[Math.round(t1.caught / t1.events * 100) + '%', '조용한 알림이 먼저 울림'], [Math.round(t2.caught / t2.events * 100) + '%', '소리 알림이 먼저 울림'], [Math.round(t2.false_rate * 100) + '%', '소리 알림 중 헛알림']]
        .forEach(function (k) { var c = el('div', 'dk-c'); c.appendChild(el('b', null, k[0])); c.appendChild(el('span', null, k[1])); g.appendChild(c); });
      box.appendChild(g);
      box.appendChild(el('p', 'dk-s', '과거 ' + t1.events + '번의 수위 상승 사건으로 채점(맞히는 해는 학습에서 뺌)'));
    }
    var det = document.createElement('details'); det.className = 'dk-d'; det.appendChild(el('summary', null, '자세히 보기'));
    E.lines.forEach(function (t) { det.appendChild(el('p', null, t)); });
    box.appendChild(det);
  }
}).catch(function () { $('dTime').textContent = '자료를 불러오지 못했어요. 잠시 뒤 다시 시도해요…'; if (!window.__dr) { window.__dr = 1; setTimeout(function () { location.reload(); }, 15000); } });
