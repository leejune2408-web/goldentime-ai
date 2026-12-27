'use strict';
/* 도로대장 등록. 서버 자료는 textContent 로만 넣는다. 등록 코드는 화면에만 두고 저장하지 않는다. */
var items = [], cur = null;
var FIELDS = ['pump_count', 'pump_each_m3min', 'catchment_area', 'slope', 'clearance', 'limit_height', 'total_length', 'box_length', 'width'];
function $(i) { return document.getElementById(i); }
function el(t, c, x) { var e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; }
function msg(t) { var m = $('rmsg'); m.hidden = !t; m.textContent = t || ''; }
function gcls(g) { return g === '공식' ? 'gr-공식' : g === '등록' ? 'gr-등록' : g === '법정 상한 안전값' ? 'gr-법정' : g === '확인 필요' ? 'gr-확인' : 'gr-범위'; }
function fmt(v) { return v == null ? '' : (Math.round(v * 1000) / 1000); }
function valText(v) {
  if (v.value != null) return fmt(v.value) + (v.unit ? ' ' + v.unit : '');
  if (v.low != null && v.high != null) return fmt(Math.min(v.low, v.high)) + ' ~ ' + fmt(Math.max(v.low, v.high)) + (v.unit ? ' ' + v.unit : '');
  return '미확인';
}
function drawInputs(tb, inp) {
  tb.textContent = '';
  Object.keys(inp).forEach(function (k) {
    var v = inp[k], tr = el('tr');
    tr.appendChild(el('td', null, v.label)); tr.appendChild(el('td', null, valText(v)));
    var td = el('td'); td.appendChild(el('span', 'gr ' + gcls(v.grade), v.grade)); tr.appendChild(td);
    tr.appendChild(el('td', 'src', v.source || '')); tb.appendChild(tr);
  });
}
fetch('/api/citizen', {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (d) { items = d.items || []; }).catch(function () {});
$('rq').oninput = function () {
  var q = this.value.replace(/\s+/g, '').toLowerCase(), ul = $('rres'); ul.textContent = '';
  if (q.length < 2) return;
  items.filter(function (u) { return (u.name + (u.area || '')).replace(/\s+/g, '').toLowerCase().indexOf(q) >= 0; }).slice(0, 8).forEach(function (u) {
    var li = el('li'), b = el('button'); b.type = 'button'; b.appendChild(el('b', null, u.name)); b.appendChild(el('span', null, (u.group || '') + ' ' + (u.area || '')));
    b.onclick = function () { pick(u); }; li.appendChild(b); ul.appendChild(li);
  });
};
function pick(u) {
  cur = u.id; $('rres').textContent = ''; $('rform').hidden = false; $('rout').hidden = true; $('rname').textContent = u.name;
  FIELDS.forEach(function (f) { $('r_' + f).value = ''; });
  fetch('/api/inputs?id=' + encodeURIComponent(u.id), {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (c) {
    if (!c) return;
    $('rtier').textContent = (c.calc_label || c.tier_name) + (c.calc_ok ? '' : ' (제원이 확인되지 않아 물 계산은 하지 않아요)') + (c.registered ? ' · 등록: ' + (c.registered.org || '') : '');
    drawInputs($('rtab').tBodies[0], c.inputs);
  }).catch(function () {});
}
function hdr() { return {'Content-Type': 'application/json', 'X-Registry-Token': $('rcode').value}; }
function post(url, body) {
  return fetch(url, {method: 'POST', cache: 'no-store', credentials: 'same-origin', headers: hdr(), body: JSON.stringify(body)}).then(function (r) { return r.json().then(function (j) { j._s = r.status; return j; }); });
}
function btView(host, bt) {
  if (!bt) return;
  var b = el('div', 'box'); b.appendChild(el('b', null, '과거 기록으로 되돌려 본 결과(백테스트)'));
  if (!bt.available) { b.appendChild(el('p', null, bt.note || '과거 기록 없음')); host.appendChild(b); return; }
  Object.keys(bt.models || {}).forEach(function (k) {
    var m = bt.models[k], ls = (m['먼저 알린 분'] || []).join(', ');
    b.appendChild(el('p', null, k + ': 통제 ' + m['통제'] + '건 중 먼저 알린 건 ' + m['먼저 알린 통제'] + (ls ? ' (' + ls + '분 전)' : '') + ', 헛경보 묶음 ' + m['헛경보 묶음'] + '개'));
  });
  b.appendChild(el('p', 'note', bt.note || '')); host.appendChild(b);
}
$('rSend').onclick = function () {
  if (!cur) return;
  var b = {id: cur, org: $('rorg').value, note: $('rnote').value};
  FIELDS.forEach(function (f) { b[f] = $('r_' + f).value.trim().replace(',', '.'); });
  $('rSend').disabled = true; msg('보내는 중…');
  post('/api/registry', b).then(function (j) {
    var o = $('rout'); o.hidden = false; o.textContent = '';
    if (j.ok) {
      msg('');
      o.appendChild(el('p', 'ok', '등록했어요. ' + (j.name || '') + ' · ' + (j.calc_label || j.tier_name || '')));
      (j.warnings || []).forEach(function (w) { o.appendChild(el('p', null, '확인: ' + w)); });
      if (j.now) o.appendChild(el('p', null, '지금 단계: ' + (j.now.level || '계산 대기') + (j.now.lead_control_min != null ? ', 5cm 도달 예측 ' + Math.round(j.now.lead_control_min) + '분 뒤' : '')));
      var t = el('table', 'rtab'); t.appendChild(el('tbody')); drawInputs(t.tBodies[0], j.inputs); o.appendChild(t);
      btView(o, j.backtest);
      drawInputs($('rtab').tBodies[0], j.inputs);
    } else {
      msg(''); (j.errors || [j.error || '등록하지 못했어요']).forEach(function (e) { o.appendChild(el('p', 'bad', e)); });
      (j.warnings || []).forEach(function (w) { o.appendChild(el('p', null, '확인: ' + w)); });
    }
  }).catch(function () { msg('보내지 못했어요. 인터넷 연결을 확인해 주세요.'); }).then(function () { $('rSend').disabled = false; });
};
function readFile(cb) {
  var f = $('rfile').files[0];
  if (!f) { msg('엑셀 파일을 먼저 골라 주세요'); return; }
  if (f.size > 2000000) { msg('파일이 2MB를 넘어요'); return; }
  var r = new FileReader();
  r.onload = function () { var s = new Uint8Array(r.result), bin = ''; for (var i = 0; i < s.length; i += 8192) bin += String.fromCharCode.apply(null, s.subarray(i, i + 8192)); cb(btoa(bin)); };
  r.readAsArrayBuffer(f);
}
function xl(apply) {
  readFile(function (b64) {
    msg('보내는 중…');
    post('/api/registry/xlsx', {file: b64, org: $('rorg').value, apply: apply}).then(function (j) {
      msg(''); var o = $('xout'); o.textContent = '';
      if (!j.ok) { (j.errors || ['읽지 못했어요']).forEach(function (e) { o.appendChild(el('p', 'bad', e)); }); return; }
      o.appendChild(el('p', null, (apply ? '등록 ' + j.saved + '곳' : '검사만 함') + ', 오류 있는 행 ' + j.errors + '곳'));
      j.rows.forEach(function (r) {
        var b = el('div', 'box'); b.appendChild(el('b', null, r.row + '행 ' + (r.name || '(이름 없음)')));
        if (r.saved) b.appendChild(el('p', 'ok', '등록됨'));
        (r.errors || []).forEach(function (e) { b.appendChild(el('p', 'bad', e)); });
        (r.warnings || []).forEach(function (w) { b.appendChild(el('p', null, '확인: ' + w)); });
        if (r.backtest) btView(b, r.backtest);
        o.appendChild(b);
      });
    }).catch(function () { msg('보내지 못했어요.'); });
  });
}
$('rPrev').onclick = function () { xl(false); };
$('rApply').onclick = function () { xl(true); };
