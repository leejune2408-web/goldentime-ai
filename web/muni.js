'use strict';
/* 지자체 담당자 제원 입력. 서버 자료는 textContent 로만 넣는다. */
var items = [], cur = null;
function $(i) { return document.getElementById(i); }
function el(t, c, x) { var e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; }
function msg(t, bad) { var m = $('mMsg'); m.hidden = !t; m.textContent = t || ''; }
fetch('/api/citizen', {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (d) { items = d.items || []; }).catch(function () {});
function find() {
  var q = $('mq').value.replace(/\s+/g, '').toLowerCase(), ul = $('mres'); ul.textContent = '';
  if (q.length < 2) return;
  items.filter(function (u) { return (u.name + (u.area || '')).replace(/\s+/g, '').toLowerCase().indexOf(q) >= 0; }).slice(0, 8).forEach(function (u) {
    var li = el('li'), b = el('button'); b.type = 'button'; b.appendChild(el('b', null, u.name)); b.appendChild(el('span', null, (u.group || '') + ' ' + (u.area || '')));
    b.onclick = function () { pick(u); }; li.appendChild(b); ul.appendChild(li);
  });
}
$('mq').oninput = find;
function pick(u) {
  $('mres').textContent = ''; $('mform').hidden = false; $('mname').textContent = u.name; cur = u.id; msg('');
  ['fDepth', 'fPn', 'fPc', 'fLen', 'fW', 'fH', 'fNote'].forEach(function (i) { $(i).value = ''; });
  $('mcur').textContent = '지금 앱이 쓰는 값을 불러오는 중…';
  fetch('/api/muni/cur?id=' + encodeURIComponent(u.id), {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (c) {
    var s = [];
    if (c.box_length_m != null) s.push('박스 길이 ' + c.box_length_m + 'm');
    if (c.width_m != null) s.push('폭 ' + c.width_m + 'm');
    if (c.clearance_m != null) s.push('높이 ' + c.clearance_m + 'm');
    if (c.pump_total_m3min != null) s.push('펌프 합계 ' + c.pump_total_m3min + '㎥/분');
    $('mcur').textContent = '지금 앱이 쓰는 값: ' + (s.join(' · ') || '없음') + (c.unconfirmed ? ' (일부는 미확인(범위)이에요)' : '') + (c.pump_source ? ' · 펌프 출처: ' + c.pump_source : '');
  }).catch(function () { $('mcur').textContent = ''; });
}
function nv(i) { var v = $(i).value.trim().replace(',', '.'); return v === '' ? '' : v; }
$('mSend').onclick = function () {
  if (!cur) return;
  var b = {id: cur, control_depth_cm: nv('fDepth'), pump_count: nv('fPn'), pump_each_m3min: nv('fPc'), box_length_m: nv('fLen'), width_m: nv('fW'), clearance_m: nv('fH'),
           note: $('fNote').value, org: $('fOrg').value, contact: $('fCt').value};
  $('mSend').disabled = true; msg('보내는 중…');
  fetch('/api/muni', {method: 'POST', cache: 'no-store', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(function (r) { return r.json().then(function (j) { j._s = r.status; return j; }); }).then(function (j) {
    if (j.ok) { msg('접수됐어요. 확인한 뒤 반영할게요. 고맙습니다.'); $('mform').hidden = true; cur = null; }
    else msg(j._s === 429 ? '잠시 뒤에 다시 해 주세요.' : (j.error || '보내지 못했어요.'));
  }).catch(function () { msg('보내지 못했어요. 인터넷 연결을 확인해 주세요.'); }).then(function () { $('mSend').disabled = false; });
};
