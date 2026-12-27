'use strict';
/* 지자체 상황판: 시민 화면과 같은 자료(/api/citizen)를 지역별로, 위험한 순서로 보여 준다. 읽기 전용. */
var LV = {'즉시통제': ['진입 자제 권고', 4], '통제준비': ['우회 권장', 3], '주의': ['우회 고려', 2], '관심': ['지켜보기', 1], '정상': ['올라간 단계 없음', 0], '자료없음': ['확인 불가', 0]};
var items = [], showAll = false, shownN = 20;
function $(i) { return document.getElementById(i); }
function el(t, c, x) { var e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; }
var LVC = ['lv-none', 'lv-info', 'lv-watch', 'lv-danger', 'lv-stop'];
function chip(u) { var x = lv(u); return el('span', 'chip lv-chip ' + (u.level === '자료없음' ? 'lv-none' : LVC[x[1]]), x[0]); }
function tags(arr, cls) { var d = el('div', 'gtags'); arr.forEach(function (t) { var k = typeof t === 'string' ? [t, ''] : t; d.appendChild(el('span', 'gtag' + (k[1] ? ' ' + k[1] : ''), k[0])); }); return d; }
function lv(u) { return LV[u.ol || u.level] || ['확인 중', 0]; }   // 담당자 화면은 시민용으로 낮춰 보인 단계(ol)가 아니라 실제 계산 단계를 쓴다
function drawCctv(rows) {                                    // 'CCTV 먼저 볼 곳': 확인 요청(cc) 지점을 실제 계산 단계가 높은 순 → 비 확인 약한 순 → 이름 순
  var c = rows.filter(function (u) { return u.cc; });
  c.sort(function (a, b) { return lv(b)[1] - lv(a)[1] || (a.rg === 'C' ? 0 : 1) - (b.rg === 'C' ? 0 : 1) || a.name.localeCompare(b.name); });
  var ol = $('gCctv'); ol.textContent = ''; $('gCctvCard').hidden = !c.length;
  c.slice(0, 30).forEach(function (u, i) {
    var li = el('li', 'L' + lv(u)[1]), h = el('div', 'gr-h');
    h.appendChild(el('span', 'rk' + (i === 0 ? ' r1' : ''), String(i + 1))); h.appendChild(el('b', 'nm', u.name)); h.appendChild(chip(u));
    li.appendChild(h);
    var t = [u.area || u.group || ''];
    if (u.cam) t.push('CCTV ' + (u.cam.n != null ? u.cam.n + '대' : '있음') + (u.cam.o ? ', ' + u.cam.o : ''));
    if (u.rg) t.push('비 확인 ' + u.rg);
    li.appendChild(el('div', 'ar', t.join(', ')));
    li.appendChild(el('p', 'ms', (u.ccw || '확인이 필요해요') + (u.ev ? '. 근거: ' + u.ev : '')));
    ol.appendChild(li);
  });
}
function pscore(u) { if (u.ai != null) return lv(u)[1] * 10 + 9 * Math.max(0, Math.min(1, (Math.log(Math.max(u.ai, 1e-5)) / Math.LN10 + 4) / 4)); var p = u.pri || {}; return lv(u)[1] * 10 + (p.hy || 0) * 3 + (p.tr ? 1 : 0) + (p.pol ? 1 : 0) + (p.big ? 1.5 : 0) + (p.rv ? 1 : 0) + (p.fz === 0 ? 1 : p.fz != null ? 0.5 : 0) + (u.rg === 'A' ? 1 : u.rg === 'B' ? 0.5 : 0) + (u.kw === '호우경보' ? 1 : 0); }
function badges(u) {
  var p = u.pri || {}, b = [];
  if (u.kw) b.push([u.kw, 'w']);
  if (p.big) b.push((p.L ? Math.round(p.L) + 'm' : '100m 넘음') + ', 중대시민재해 대상');
  else if (p.L) b.push(Math.round(p.L) + 'm');
  if (p.rv) b.push('하천 옆');
  if (p.fz != null) b.push('홍수위험지도 ' + (p.fz === 0 ? '구역 안' : p.fz + 'm 안'));
  if (p.hy) b.push(['과거 통제 ' + p.hn + '번', 'k']);
  if (p.tr) b.push('침수 흔적 ' + p.tr + '개 해');
  if (p.pol) b.push('경찰청 침수 지점');
  if (u.duty === 1) b.push('차단시설 의무 대상'); else if (u.duty === 0) b.push(['차단시설 없음, 사람이 막아야 함', 'w']);
  return b;
}
function sgg(u) { var a = (u.area || '').split(' '); return a.slice(0, 2).join(' ') || u.group || ''; }
var topAll = false;
function drawTop(rows) {
  var by = {}; rows.forEach(function (u) { if (lv(u)[1] >= 1 || u.cc || u.kw) (by[sgg(u)] = by[sgg(u)] || []).push(u); });
  var box = $('gTop'); box.textContent = ''; var ks = Object.keys(by);
  ks.sort(function (a, b) { return Math.max.apply(null, by[b].map(pscore)) - Math.max.apply(null, by[a].map(pscore)); });
  $('gTopCard').hidden = !ks.length;
  var lim = topAll ? 40 : 5; $('gTopMore').hidden = topAll || ks.length <= lim;
  ks.slice(0, lim).forEach(function (k) {
    var t = by[k].sort(function (a, b) { return pscore(b) - pscore(a); }).slice(0, 3), d = el('div', 'gtop');
    var nd = by[k].filter(function (u) { return u.duty === 0; }).length, h = el('div', 'gtop-h');
    h.appendChild(el('b', null, k)); h.appendChild(el('span', 'c', '확인 ' + by[k].length + '곳')); if (nd) h.appendChild(el('span', null, '차단시설 없는 곳 ' + nd));
    d.appendChild(h);
    var ol = el('ol');
    t.forEach(function (u, i) {
      var li = el('li'); li.appendChild(el('span', 'rk' + (i === 0 ? ' r1' : ''), String(i + 1)));
      var tt = el('span', 't'); tt.appendChild(el('span', null, u.name)); tt.appendChild(chip(u)); li.appendChild(tt);
      var bg = badges(u).slice(0, 3); if (bg.length) li.appendChild(tags(bg));
      ol.appendChild(li);
    });
    d.appendChild(ol); box.appendChild(d);
  });
}
var LOGK = 'jg_gov_log';
function logs() { try { return JSON.parse(localStorage.getItem(LOGK) || '[]'); } catch (e) { return []; } }
function saveLogs(a) { try { localStorage.setItem(LOGK, JSON.stringify(a.slice(-300))); } catch (e) {} }
function hm(d) { return d.toLocaleString('ko-KR', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'}); }
function addLog(u, kind) {
  var a = logs(); a.push({t: Date.now(), id: u.id, name: u.name, area: u.area || u.group || '', kind: kind, level: lv(u)[0], ev: u.ev || '', kw: u.kw || '', rg: u.rg || ''});
  saveLogs(a); drawLog(); draft(u, kind);
  try { fetch('/api/ctrl', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: u.id, kind: kind})}).catch(function () {}); } catch (e) {}
}
function b64u(s) { var p = '='.repeat((4 - s.length % 4) % 4), b = atob((s + p).replace(/-/g, '+').replace(/_/g, '/')), o = new Uint8Array(b.length); for (var i = 0; i < b.length; i++) o[i] = b.charCodeAt(i); return o; }
function fillTeam() {
  var sel = $('tSgg'); if (sel.options.length) return; var gs = {};
  items.forEach(function (u) { var g = sgg(u); if (g) gs[g] = 1; });
  Object.keys(gs).sort().forEach(function (g) { var o = el('option', null, g); o.value = g; sel.appendChild(o); });
  try { var k = localStorage.getItem('jg_gov_team'); if (k) { var t = JSON.parse(k); sel.value = t.sgg; $('tRole').value = t.role; $('tMsg').textContent = '켜져 있어요. ' + t.sgg + ', ' + t.role; } } catch (e) {}
}
$('tOn').onclick = function () {
  var team = {sgg: $('tSgg').value, role: $('tRole').value}, m = $('tMsg');
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) { m.textContent = '이 브라우저는 알림을 지원하지 않아요.'; return; }
  m.textContent = '알림 권한을 확인하고 있어요…';
  fetch('/api/push/key', {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (k) {
    if (!k || !k.key) throw new Error('off');
    return navigator.serviceWorker.register('/sw.js').then(function () { return navigator.serviceWorker.ready; }).then(function (reg) {
      return reg.pushManager.getSubscription().then(function (s) { return s || reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: b64u(k.key)}); });
    });
  }).then(function (s) {
    return fetch('/api/push/sub', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({sub: s.toJSON(), ids: [], team: team})}).then(function (r) { return r.json(); });
  }).then(function (r) {
    if (r && r.ok) { try { localStorage.setItem('jg_gov_team', JSON.stringify(team)); } catch (e) {} m.textContent = '켜졌어요. ' + team.sgg + ', ' + team.role; }
    else m.textContent = '켜지 못했어요. 잠시 뒤 다시 해 주세요.';
  }).catch(function () { m.textContent = '알림을 켜지 못했어요(권한 거부 또는 서버 알림 꺼짐).'; });
};
function draft(u, kind) {
  var place = (u.area || '').split(' ').slice(0, 2).join(' '), nm = u.name;
  var sms = kind === '통제' ? '[' + place + '] 호우로 ' + nm + ' 차량 진입을 통제하고 있습니다. 우회해 주시고 저지대·하천변 접근을 삼가 주시기 바랍니다.'
                            : '[' + place + '] ' + nm + ' 차량 통제를 해제했습니다. 노면 물고임에 주의해 운행해 주시기 바랍니다.';
  var vms = kind === '통제' ? [nm.replace('지하차도', ' 지하차도'), '침수 우려 진입 통제', '우회 바랍니다'] : [nm.replace('지하차도', ' 지하차도'), '통제 해제', '물고임 주의'];
  var x = $('gDraft'); x.hidden = false; x.textContent = '';
  x.appendChild(el('h3', null, nm + ' ' + (kind === '통제' ? '통제 시작' : '해제') + ' 문안 초안'));
  x.appendChild(el('p', 'note', '재난문자 ' + sms.length + '자 (90자 안 권장)')); var p1 = el('p', null, sms); x.appendChild(p1);
  x.appendChild(el('p', 'note', '도로 전광판 (줄당 12자 안팎)')); var p2 = el('p', null, vms.join(' / ')); x.appendChild(p2);
  var c = el('button', 'btn ghost', '재난문자 문안 복사'); c.type = 'button'; c.onclick = function () { try { navigator.clipboard.writeText(sms); c.textContent = '복사했어요'; } catch (e) {} };
  x.appendChild(c);
  var now = new Date(), ts = now.getFullYear() + '-' + ('0' + (now.getMonth() + 1)).slice(-2) + '-' + ('0' + now.getDate()).slice(-2) + ' ' + ('0' + now.getHours()).slice(-2) + ':' + ('0' + now.getMinutes()).slice(-2);
  var nav = ['시설구분: 지하차도', '시설명: ' + nm, '위치(위도,경도): ' + u.lat + ',' + u.lon, '관할: ' + (u.area || ''),
             '구분: ' + (kind === '통제' ? '전면 통제(침수 우려)' : '통제 해제'), (kind === '통제' ? '시작' : '해제') + ' 시각: ' + ts, '사유: 호우' + (u.kw ? '(' + u.kw + ')' : '') + ' 침수 우려', '안내: ' + (kind === '통제' ? '우회 바람' : '물고임 주의')];
  x.appendChild(el('p', 'note', '내비게이션 반영용 입력값. 국가교통정보센터 돌발정보나 재난안전데이터 공유플랫폼에 등록해야 길안내 앱에 통제가 떠요'));
  var p3 = el('p', null, nav.join(' / ')); x.appendChild(p3);
  var c2 = el('button', 'btn ghost', '입력값 복사'); c2.type = 'button'; c2.onclick = function () { try { navigator.clipboard.writeText(nav.join('\n')); c2.textContent = '복사했어요'; } catch (e) {} };
  x.appendChild(c2);
  x.appendChild(el('p', 'note', '발송과 등록은 기관 시스템에서 담당자가 직접 해요. 이 화면은 문안만 만들어요'));
}
function drawLog() {
  var ol = $('gLog'); ol.textContent = ''; var a = logs().slice().reverse();
  a.slice(0, 30).forEach(function (r) { ol.appendChild(el('li', null, hm(new Date(r.t)) + '  ' + r.name + ' ' + (r.kind === '통제' ? '통제 시작' : '해제') + ', 당시 ' + r.level + (r.kw ? ', ' + r.kw : ''))); });
  if (!a.length) ol.appendChild(el('li', 'note', '아직 기록이 없어요'));
}
function report() {
  var a = logs(); var w = window.open('', '_blank'); if (!w) return;
  var d = w.document; d.title = '지하차도 통제 상황 보고';
  var h = d.createElement('h1'); h.textContent = '지하차도 통제 상황 보고 (' + hm(new Date()) + ')'; d.body.appendChild(h);
  var p = d.createElement('p'); p.textContent = '작성: 골든타임 AI 지자체 상황판 기록(담당자 입력). 판단 근거는 당시 화면에 표시된 값'; d.body.appendChild(p);
  var tb = d.createElement('table'); tb.border = '1'; tb.cellPadding = '4'; tb.style.borderCollapse = 'collapse';
  var hr = tb.insertRow(); ['시각', '지하차도', '지역', '조치', '당시 단계', '특보', '비 확인', '근거'].forEach(function (x) { var c = hr.insertCell(); c.textContent = x; c.style.fontWeight = 'bold'; });
  a.forEach(function (r) { var tr = tb.insertRow(); [hm(new Date(r.t)), r.name, r.area, r.kind === '통제' ? '통제 시작' : '해제', r.level, r.kw, r.rg, r.ev].forEach(function (x) { tr.insertCell().textContent = x || ''; }); });
  d.body.appendChild(tb);
  var on = {}; a.forEach(function (r) { if (r.kind === '통제') on[r.id] = r; else delete on[r.id]; });
  var q = d.createElement('p'); q.textContent = '보고 시각 기준 통제 중: ' + (Object.keys(on).map(function (k) { return on[k].name; }).join(', ') || '없음'); d.body.appendChild(q);
  w.print();
}
function row(u, rank) {
  var L = lv(u)[1], li = el('li', 'L' + (u.level === '자료없음' ? 'n' : L)), h = el('div', 'gr-h');
  if (rank) h.appendChild(el('span', 'rk' + (rank === 1 ? ' r1' : ''), String(rank)));
  if (!(rank && L === 0)) h.appendChild(chip(u)); h.appendChild(el('b', 'nm', u.name));
  if (u.minutes > 0 && L >= 2 && L < 4) h.appendChild(el('span', 'mn', u.minutes + '분 뒤 출동 준비 기준'));
  else if (u.minutes > 0 && L === 4) h.appendChild(el('span', 'mn', u.minutes + '분 뒤 출동 준비 기준'));
  li.appendChild(h);
  li.appendChild(el('div', 'ar', (u.area || u.group || '') + (u.obs ? ', 관측 ' + u.obs : '')));
  if (L >= 1 || u.level === '자료없음') li.appendChild(el('p', 'ms', (u.message || '') + (u.reason ? '. ' + u.reason : '')));
  var bg = badges(u), key = bg.filter(function (t) { return typeof t !== 'string'; });     // 호우특보·과거 통제·차단시설 없음은 바로 보이게
  if (key.length) li.appendChild(tags(key));
  var rest = bg.filter(function (t) { return typeof t === 'string'; });
  if (u.rg || u.ev || rest.length) {                                  // 비 확인 등급의 긴 근거와 나머지 특징은 접어 둔다(목록을 훑기 쉽게)
    var dd = el('details', 'gmore'), sm = el('summary', null, '근거와 특징' + (u.rg ? ' · 비 확인 ' + u.rg : ''));
    dd.appendChild(sm);
    if (u.rg || u.ev) dd.appendChild(el('div', 'ev', (u.rg ? '비 확인 ' + u.rg + (u.rgw ? ', ' + u.rgw : '') : '') + (u.ev ? (u.rg ? '. ' : '') + '근거: ' + u.ev : '')));
    if (rest.length) dd.appendChild(tags(rest));
    li.appendChild(dd);
  }
  if (u.duty === 1 && L >= 3 && !(u.net && u.net.control)) li.appendChild(el('p', 'gwarn', '자동 차단시설이 작동했는지 확인하세요. 아직 통제 정보가 들어오지 않았어요'));
  if (u.net && u.net.pump_off != null && L >= 1) li.appendChild(el('p', 'gwarn', '펌프가 멈추면 ' + u.net.pump_off + '분 뒤 출동 준비 기준이에요(만약의 계산, 예보 아님). 펌프실과 전원을 먼저 확인하세요'));
  return li;
}
function draw() {
  var g = $('gSel').value, rows = items.filter(function (u) { return g === '*' || u.group === g; });
  rows.sort(function (a, b) { return lv(b)[1] - lv(a)[1] || (a.minutes == null ? 1e9 : a.minutes) - (b.minutes == null ? 1e9 : b.minutes) || a.name.localeCompare(b.name); });
  var cnt = [0, 0, 0, 0, 0], nod = 0;
  rows.forEach(function (u) { if (u.level === '자료없음') nod++; else cnt[lv(u)[1]]++; });
  var s = $('gSum'); s.textContent = ''; var hotN = cnt[1] + cnt[2] + cnt[3] + cnt[4];
  var tt = el('div', 'gs gtot'); tt.appendChild(el('span', null, '확인할 곳')); var tb = el('b', null, hotN.toLocaleString()); tb.appendChild(el('small', null, '곳')); tt.appendChild(tb); s.appendChild(tt);
  [[4, '진입 자제 권고'], [3, '우회 권장'], [2, '우회 고려'], [1, '지켜보기'], [0, '올라간 단계 없음']].forEach(function (p) {
    var d = el('div', 'gs g' + p[0] + (cnt[p[0]] ? '' : ' z')); d.appendChild(el('span', null, p[1])); d.appendChild(el('b', null, cnt[p[0]].toLocaleString())); s.appendChild(d); });
  if (nod) s.appendChild(el('div', 'gs gnod', '자료를 받지 못한 곳 ' + nod + '곳'));
  drawCctv(rows); drawTop(rows);
  var hot = rows.filter(function (u) { return lv(u)[1] >= 1; }), list = showAll ? rows : hot, ol = $('gList'); ol.textContent = '';
  list.slice(0, shownN).forEach(function (u) {
    var li = row(u);
    var bx = el('div', 'gact');
    [['통제', '통제 시작', 'p'], ['해제', '해제', '']].forEach(function (k) { var bt = el('button', k[2], k[1]); bt.type = 'button'; bt.onclick = function () { addLog(u, k[0]); bt.classList.add('on'); bt.textContent = '기록했어요'; setTimeout(function () { bt.classList.remove('on'); bt.textContent = k[1]; }, 1500); }; bx.appendChild(bt); });
    li.appendChild(bx); ol.appendChild(li);
  });
  $('gCnt').textContent = hot.length ? '지켜보기 이상 ' + hot.length + '곳' : ''; $('gCnt').hidden = !hot.length;
  $('gMore').hidden = list.length <= shownN; $('gMore').textContent = '더 보기 (' + Math.max(0, list.length - shownN) + '곳)';
  var calm = !hot.length && !showAll; $('gEmpty').hidden = !calm; $('gCalm').hidden = !calm; $('gAll').hidden = showAll || rows.length === hot.length;
  var cl = $('gCalm'); cl.textContent = '';
  if (calm) rows.slice().sort(function (a, b) { return pscore(b) - pscore(a); }).slice(0, 5).forEach(function (u, i) { cl.appendChild(row(u, i + 1)); });
}
function load() {
  fetch('/api/citizen', {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (j) {
    items = j.items || [];
    var sel = $('gSel'), cur = sel.value || (function () { try { return localStorage.getItem('jg_gov_g'); } catch (e) { return ''; } })() || '*';
    var gs = {}; items.forEach(function (u) { if (u.group) gs[u.group] = (gs[u.group] || 0) + 1; });
    sel.textContent = ''; var o = el('option', null, '전국 ' + items.length.toLocaleString() + '곳'); o.value = '*'; sel.appendChild(o);
    Object.keys(gs).sort().forEach(function (k) { var p = el('option', null, k + ' ' + gs[k] + '곳'); p.value = k; sel.appendChild(p); });
    sel.value = gs[cur] || cur === '*' ? cur : '*';
    $('gTime').textContent = '자료 기준 ' + (j.generated ? j.generated.slice(11, 16) : new Date().toLocaleTimeString('ko-KR', {hour: '2-digit', minute: '2-digit'})) + ', 1분마다 새로 받아요';
    draw(); fillTeam();
  }).catch(function () { $('gTime').textContent = '자료를 받지 못했어요. 잠시 뒤 다시 시도해요.'; });
}
$('gSel').onchange = function () { try { localStorage.setItem('jg_gov_g', $('gSel').value); } catch (e) {} showAll = false; shownN = 20; draw(); };
$('gMore').onclick = function () { shownN += 40; draw(); };
$('gAll').onclick = function () { showAll = true; draw(); };
$('gTopMore').onclick = function () { topAll = true; draw(); };
$('gPrint').onclick = function () { showAll = false; draw(); window.print(); };
try { fetch('/api/ev?e=muni', {cache: 'no-store', keepalive: true, credentials: 'same-origin'}).catch(function () {}); } catch (x) {}
$('gRep').onclick = report;
$('gClr').onclick = function () { if (logs().length) { saveLogs([]); drawLog(); } };
drawLog(); load(); setInterval(load, 60000);
