'use strict';
/* '만약 ~라면' 화면. 예보가 아니다. 서버 /api/scenario 의 값만 textContent 로 보여 준다. 단계·알림 화면과 값을 주고받지 않는다. */
(function () {
  function $(i) { return document.getElementById(i); }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  var items = [], cur = null, facts = null, rains = [];
  function get(u) { return fetch(u, {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }); }
  function lines(ul, arr) { ul.textContent = ''; (arr || []).forEach(function (t) { ul.appendChild(el('li', null, t)); }); }
  function what() { var r = document.querySelector('input[name="what"]:checked'); return r ? r.value : 'breach'; }
  function drawWhat() {
    if (!facts) return;
    var x = facts[what()]; if (!x) return;
    $('wTitle').textContent = '만약 ' + x.title + '가 생기면';
    if (x.title === '제방 붕괴') $('wTitle').textContent = '만약 제방이 무너지면';
    if (x.title === '하천 월류') $('wTitle').textContent = '만약 하천이 넘치면';
    if (x.title === '펌프 정지') $('wTitle').textContent = '만약 펌프가 멈추면';
    if (x.title === '수문 폐쇄') $('wTitle').textContent = '만약 수문이 닫히면';
    $('wWhy').textContent = x.why;
    lines($('wHere'), x.here);
    $('wRec').hidden = !x.record;
    if (x.record) { $('wRecT').textContent = x.record.title; lines($('wRecL'), x.record.lines); }
  }
  function fmtRange(a, b) {
    if (a == null && b == null) return '닿지 않아요';
    if (a != null && b == null) return a + ' (느린 쪽은 닿지 않아요)';
    if (a == null) return b + ' (빠른 쪽은 닿지 않아요)';
    return a === b ? a : a + ' ~ ' + b;
  }
  function drawRows(d) {
    var box = $('rRes'); box.textContent = '';
    d.rows.forEach(function (row) {
      var c = el('div', 'scn-row' + (row.name === '펌프 정지' ? ' off' : ''));
      c.appendChild(el('b', null, row.name));
      var t = el('table'), tb = el('tbody');
      [['5cm (출동 준비 기준)', '5cm'], ['15cm', '15cm'], ['30cm', '30cm']].forEach(function (k) {
        var tr = el('tr'); tr.appendChild(el('th', null, k[0])); tr.appendChild(el('td', null, fmtRange(row.fast.when[k[1]], row.slow.when[k[1]]))); tb.appendChild(tr);
      });
      var tr2 = el('tr'); tr2.appendChild(el('th', null, '가장 깊을 때'));
      tr2.appendChild(el('td', null, row.slow.max_cm === row.fast.max_cm ? row.fast.max_cm + 'cm' : row.slow.max_cm + ' ~ ' + row.fast.max_cm + 'cm'));
      tb.appendChild(tr2); t.appendChild(tb); c.appendChild(t);
      c.appendChild(el('p', 'note', row.note));
      box.appendChild(c);
    });
    box.hidden = false;
  }
  function num(v) { return Math.round(v * 1000) / 1000; }
  function drawInputs(inputs, label) {
    var box = $('rIn'); box.textContent = '';
    if (!inputs) { box.hidden = true; return; }
    box.appendChild(el('p', 'ginp-h', (label || '참고용') + ' · 입력 값 출처 등급'));
    inputs.forEach(function (v) {
      var row = el('div', 'ginp-r'); row.appendChild(el('span', 'ginp-k', v.label));
      var val = v.unit === '비율' && v.value != null ? num(v.value * 100) + '%' : v.value != null ? num(v.value) + ' ' + (v.unit || '') : (v.low != null ? num(Math.min(v.low, v.high)) + '~' + num(Math.max(v.low, v.high)) + ' ' + (v.unit || '') : '미확인');
      row.appendChild(el('span', 'ginp-v', val)); row.appendChild(el('span', 'ginp-g g4', v.grade)); box.appendChild(row);
    });
    box.hidden = false;
  }
  /* 3D: 지점 상세와 같은 장면(jg3d.js). 물 높이는 서버가 이 비로 계산한 값만 쓴다. 단계·알림과 값을 주고받지 않는다 */
  var D = {lib: null, v: null, id: null, data: null, c: 'off', i: 0, note: ''};
  function script(src, n) { n = n || 0; return new Promise(function (ok, bad) { var s = document.createElement('script'); s.src = src; s.onload = ok; s.onerror = function (e) { s.remove(); bad(e); }; document.head.appendChild(s); }).catch(function (e) { if (n >= 2) throw e; return new Promise(function (r) { setTimeout(r, 1500 * (n + 1)); }).then(function () { return script(src, n + 1); }); }); }   // 서버가 잠깐 바쁘면 두 번 더 받아 본다
  function lib() {
    if (!D.lib) D.lib = script('/vendor/three.min.js').then(function () { return script('/vendor/OrbitControls.js'); }).then(function () { return script('/jg3d.js'); }).catch(function (e) { D.lib = null; throw e; });
    return D.lib;
  }
  function cm(m) { return m < 0.01 ? '0cm' : m < 1 ? Math.round(m * 100) + 'cm' : m.toFixed(2) + 'm'; }
  function rowOf(off) { return D.data.rows.filter(function (r) { return (r.name === '펌프 정지') === off; })[0]; }
  function span(row, i) { var a = row.frames.slow[i], b = row.frames.fast[i]; return {lo: Math.min(a, b), hi: Math.max(a, b), pic: a}; }
  function rng(s) { return cm(s.lo) === cm(s.hi) ? cm(s.lo) : cm(s.lo) + '~' + cm(s.hi); }
  function frameNow() {
    var s = span(rowOf(D.c === 'off'), D.i);
    return {depth: s.pic, lo: s.lo, hi: s.hi, rain: D.data.frame.rain_mmh[D.i]};
  }
  function say(lo, hi) {                      // 큰 숫자 아래 한 줄. 5cm 기준, 15cm와 비교만 한다
    if (hi < 0.005) return '물이 차지 않아요';
    if (lo >= 0.15) return '물 깊이 15cm를 넘어요';
    if (hi >= 0.15) return '물 깊이 15cm를 넘을 수 있어요';
    if (lo >= 0.05) return '출동 준비 기준(5cm)을 넘어요';
    if (hi >= 0.05) return '출동 준비 기준(5cm)을 넘을 수 있어요';
    return '물이 조금 고여요';
  }
  function apply3d(instant) {
    if (!D.data) return;
    var f = frameNow(), d = D.data, lab = d.frame.labels[D.i];
    $('r3dWhen').textContent = (D.i ? lab + ' 뒤' : lab) + (d.frame.clock ? ' (' + d.frame.clock[D.i] + ')' : '') + (D.c === 'off' ? ' · 펌프가 멈추면' : ' · 펌프가 돌면');
    $('r3dCm').textContent = rng(f);
    $('r3dSay').textContent = say(f.lo, f.hi);
    $('r3dOn').textContent = rng(span(rowOf(false), D.i)); $('r3dOff').textContent = rng(span(rowOf(true), D.i));
    $('r3dCap').textContent = '그림은 낮은 쪽 값(' + cm(f.depth) + ')이에요. ' + d.frame.start_note;
    Array.prototype.forEach.call($('r3dCase').children, function (b) { b.setAttribute('aria-pressed', String(b.dataset.c === D.c)); });
    Array.prototype.forEach.call($('r3dTime').children, function (b) { b.setAttribute('aria-pressed', String(+b.dataset.i === D.i)); });
    if (D.v) { if (instant) D.v.jump(f.depth); D.v.set(f.depth, f.rain); }
  }
  function drop3d() { if (D.v) { D.v.dispose(); D.v = null; var o = $('r3dCv'), c = document.createElement('canvas'); c.id = 'r3dCv'; c.setAttribute('aria-label', o.getAttribute('aria-label')); o.parentNode.replaceChild(c, o); } D.id = null; D.data = null; $('r3d').hidden = true; }
  function show3d(d, id, r) {
    D.data = d; D.i = 0; $('r3d').hidden = false; $('r3dBox').hidden = false; $('r3dMsg').hidden = false; $('r3dMsg').textContent = '3D 불러오는 중';
    $('r3dRain').textContent = '계산에 쓴 비: ' + r.label + '. 출처: ' + r.source + (d.shape_note ? '. ' + d.shape_note : '');
    apply3d(false);
    if (D.v && D.id === id) { $('r3dMsg').hidden = true; apply3d(true); return; }
    lib().then(function () { return get('/api/u3d?id=' + encodeURIComponent(id)); }).then(function (info) {
      if (!cur || cur.id !== id || !D.data) return;
      if (D.v) { D.v.dispose(); D.v = null; }
      var o = $('r3dCv'), c = document.createElement('canvas'); c.id = 'r3dCv'; c.setAttribute('aria-label', o.getAttribute('aria-label')); o.parentNode.replaceChild(c, o);
      D.v = window.JG3D(c, Object.assign({name: cur.name}, info.geom)); D.id = id; $('r3dMsg').hidden = true;
      if (info.note && !D.data.shape_note) $('r3dRain').textContent += '. ' + info.note;
      D.v.jump(0); apply3d(false);
    }).catch(function () { $('r3dMsg').textContent = '이 지점은 3D 를 그릴 모양 값이 없거나 이 기기에서 3D 를 볼 수 없어요. 아래 표를 보세요'; });
  }
  Array.prototype.forEach.call($('r3dCase').children, function (b) { b.onclick = function () { D.c = b.dataset.c; apply3d(false); }; });
  Array.prototype.forEach.call($('r3dTime').children, function (b) { b.onclick = function () { D.i = +b.dataset.i; apply3d(false); }; });
  function runRain() {
    var k = $('rain').value, r = rains.filter(function (x) { return x.key === k; })[0];
    $('rRes').hidden = true; $('rMore').hidden = true; $('rMsg').hidden = true; lines($('rLim'), []); drawInputs(null); $('r3d').hidden = true;
    if (!cur || D.id !== cur.id) drop3d();
    $('rSrc').hidden = !r; if (r) $('rSrc').textContent = '자료: ' + r.source;
    if (!r || !cur) return;
    var id = cur.id;
    $('rMsg').hidden = false; $('rMsg').textContent = '계산하고 있어요';
    get('/api/scenario?id=' + encodeURIComponent(id) + '&rain=' + encodeURIComponent(k)).then(function (d) {
      if (!cur || cur.id !== id || $('rain').value !== k) return;
      if (!d.calc) { $('rMsg').textContent = d.why || '계산하지 않아요'; return; }
      $('rMsg').hidden = true; $('rMore').hidden = false; show3d(d, id, r); drawRows(d); lines($('rLim'), d.limits); drawInputs(d.inputs, d.calc_label);
    }).catch(function () { $('rMsg').textContent = '지금은 계산하지 못했어요. 잠시 뒤 다시 해 주세요'; });
  }
  function pick(u) {
    cur = u; $('qlist').hidden = true; $('qmore').hidden = true; $('q').value = '';
    $('site').textContent = u.name + (u.area ? ', ' + u.area : '');
    $('body').hidden = true;
    try { history.replaceState(null, '', '/scenario.html?id=' + encodeURIComponent(u.id)); } catch (e) {}
    get('/api/scenario?id=' + encodeURIComponent(u.id)).then(function (d) {
      if (!cur || cur.id !== u.id) return;
      facts = d.facts; rains = d.rains || [];
      var keep = $('rain').value, sel = $('rain'); sel.textContent = '';
      var o0 = el('option', null, '고르세요'); o0.value = ''; sel.appendChild(o0);
      ['설계강우', '실제 기록 호우'].forEach(function (kind) {
        var g = document.createElement('optgroup'); g.label = kind;
        rains.filter(function (x) { return x.kind === kind; }).forEach(function (x) { var o = el('option', null, x.label); o.value = x.key; g.appendChild(o); });
        sel.appendChild(g);
      });
      if (rains.some(function (x) { return x.key === keep; })) sel.value = keep;
      $('body').hidden = false; drawWhat(); runRain();
    }).catch(function () { $('site').textContent = '이 지점 자료를 불러오지 못했어요'; });
  }
  Array.prototype.forEach.call(document.querySelectorAll('input[name="what"]'), function (r) { r.onchange = drawWhat; });
  $('rain').onchange = runRain;
  var GM = {'전주 시범지역': '전북', '사고 재현 지점': '충북'}, qg = '', qn = 30;
  function gOf(u) { return GM[u.group] || u.group || '그 밖'; }
  function norm(s) { return String(s || '').replace(/\s+/g, '').toLowerCase(); }
  function drawChips() {                       // 지역 단추: 누르면 그 지역 지하차도를 가나다순으로(전체는 지역순)
    var box = $('qchips'), have = {}; box.textContent = '';
    items.forEach(function (u) { have[gOf(u)] = (have[gOf(u)] || 0) + 1; });
    var order = ['서울', '경기', '인천'].filter(function (g) { return have[g]; });
    Object.keys(have).sort().forEach(function (g) { if (order.indexOf(g) < 0) order.push(g); });
    ['전체'].concat(order).forEach(function (g) {
      var b = el('button', 'fchip', g === '전체' ? '전체 ' + items.length.toLocaleString() : g + ' ' + have[g]); b.type = 'button';
      b.setAttribute('aria-pressed', g === qg ? 'true' : 'false');
      b.onclick = function () { qg = qg === g ? '' : g; qn = 30; $('q').value = ''; drawChips(); drawList(); };
      box.appendChild(b);
    });
  }
  function drawList() {
    var q = norm($('q').value), ul = $('qlist'); ul.textContent = '';
    var rows = items.filter(function (u) {
      if (qg && qg !== '전체' && gOf(u) !== qg) return false;
      return !q || norm(u.name + (u.area || '') + (u.group || '')).indexOf(q) >= 0;
    });
    if (!q && !qg) { ul.hidden = true; $('qmore').hidden = true; return; }
    rows.sort(function (a, b) { return gOf(a).localeCompare(gOf(b), 'ko') || String(a.area || '').localeCompare(String(b.area || ''), 'ko') || a.name.localeCompare(b.name, 'ko'); });
    rows.slice(0, qn).forEach(function (u) {
      var li = el('li'), b = el('button'); b.type = 'button'; b.appendChild(el('b', null, u.name)); b.appendChild(el('span', null, gOf(u) + ' · ' + (u.area || u.group || '')));
      b.onclick = function () { qg = ''; drawChips(); pick(u); $('site').scrollIntoView({block: 'start'}); }; li.appendChild(b); ul.appendChild(li);
    });
    if (!rows.length) ul.appendChild(el('li', 'empty', '찾는 지하차도가 없어요'));
    ul.hidden = false;
    $('qmore').hidden = rows.length <= qn; $('qmore').textContent = '더 보기 (' + Math.max(0, rows.length - qn).toLocaleString() + '곳)';
  }
  $('qmore').onclick = function () { qn += 60; drawList(); };
  $('q').oninput = function () { qn = 30; drawList(); };
  $('q').addEventListener('compositionend', function () { qn = 30; drawList(); });     // 한글 입력이 끝났을 때도 바로 찾기
  get('/api/citizen').then(function (d) {
    items = d.items || []; drawChips();
    var m = /[?&]id=([^&]+)/.exec(location.search), id = m ? decodeURIComponent(m[1]) : '';
    var u = items.filter(function (x) { return x.id === id; })[0];
    if (u) pick(u);
  }).catch(function () { $('site').textContent = '지점 목록을 불러오지 못했어요'; });
})();
