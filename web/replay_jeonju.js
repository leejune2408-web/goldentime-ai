'use strict';
/* 2025 전주 호우 후향 시뮬레이션: 같은 시각, 지금 방식과 골든타임 AI 를 나란히. 서버 자료는 textContent 로만. */
var LV = {'정상': ['특이 신호 없음', 'lv-safe', 0], '관심': ['관심', 'lv-info', 1], '주의': ['주의', 'lv-watch', 2], '통제준비': ['위험', 'lv-danger', 3], '즉시통제': ['진입 금지', 'lv-stop', 4]};
function $(i) { return document.getElementById(i); }
function hm(s) { var a = s.split(':'); return +a[0] * 60 + +a[1]; }
function mm(n) { return n >= 60 ? Math.floor(n / 60) + '시간' + (n % 60 ? ' ' + (n % 60) + '분' : '') : n + '분'; }
function hhmm(m) { m = ((m % 1440) + 1440) % 1440; return (m < 600 ? '0' : '') + Math.floor(m / 60) + ':' + ((m % 60) < 10 ? '0' : '') + (m % 60); }
fetch('/replay_jeonju.json').then(function (r) { return r.json(); }).then(function (d) {
  var f = d.frames, sl = $('sl'), playing = false, timer = null;
  var flood = hm(d.floodStart), t0 = hm(f[0].t), t1 = hm(f[f.length - 1].t);
  $('title').textContent = d.title;
  var h = $('headline'); h.textContent = '';
  var mb = d.minutesBefore;
  h.appendChild(document.createTextNode('하천이 경보수위에 닿기 '));
  var em = document.createElement('em'); em.textContent = mb.ready == null ? '전에 통제 준비 단계는 없었어요' : mm(mb.ready) + ' 전'; h.appendChild(em); h.appendChild(document.createTextNode(mb.ready == null ? '' : '에 통제 준비를 권고했어요'));
  $('mOurs').textContent = d.marks.ready || '없음'; $('mCur').textContent = d.marks.current; $('mFlood').textContent = d.wl.peak.toFixed(2) + 'm (' + d.wl.peak_at + ')';
  $('note').textContent = d.note;
  sl.max = f.length - 1;
  // 시간 막대 아래 표시(통제 준비 / 지금 방식 통제 / 침수 시작)
  var mk = $('marks'); mk.textContent = '';
  function rel(t) { return (hm(t) - t0 + 1440) % 1440; }                    // 자정을 넘기는 호우(23:30 → 05:00)도 올바른 위치에 표시
  var span = rel(f[f.length - 1].t) || 1, lastP = null;
  function mark(t, cls, txt) {
    var p = Math.min(Math.max(rel(t) / span * 100, 8), 92), s = document.createElement('span'); s.className = cls; s.style.left = p + '%'; s.textContent = txt;
    if (lastP !== null && Math.abs(p - lastP) < 36) { s.style.top = '15px'; mk.style.height = '36px'; }   // 가까우면 아래 줄에 따로 표시
    lastP = p; mk.appendChild(s);
  }
  if (d.marks.ready) mark(d.marks.ready, 'g', '▲ 통제 준비 ' + d.marks.ready); mark(d.marks.current, 'r', '▲ 경보수위 ' + d.marks.current);
  var start = 0, rr = rel(d.marks.ready || f[0].t); for (var i = 0; i < f.length; i++) { if (rel(f[i].t) >= rr) { start = i; break; } } sl.value = Math.max(start - 3, 0);
  function show() {
    var x = f[+sl.value], o = LV[x.ours] || LV['정상'], cNow = x.current === '통제', tm = hm(x.t);
    $('now').textContent = x.t;
    $('toFlood').textContent = x.toFlood > 0 ? '하천 경보수위까지 ' + mm(x.toFlood) : '경보수위에 닿은 뒤';
    // 지금 방식
    $('cCard').className = 'big gray' + (cNow ? ' on' : '');
    $('cBig').textContent = (x.wl == null ? '-' : x.wl.toFixed(2)) + 'm';
    $('cSub').textContent = cNow ? '경보수위(' + d.wl.wrn + 'm)에 닿았어요 · 10분 강수 ' + x.rain10 + 'mm' : '경보수위(' + d.wl.wrn + 'm)까지 여유 · 10분 강수 ' + x.rain10 + 'mm';
    $('cPhone').textContent = cNow ? '⚠ 하천 수위 경보' : '알림 없음'; $('cPhone').className = 'ph-b' + (cNow ? ' alert' : '');
    // 골든타임 AI
    $('oCard').className = 'big ' + o[1]; $('oChip').textContent = o[0]; $('oChip').className = 'chip lv-chip ' + o[1];
    var lead = x.lead, n = $('oNum');
    if (lead != null && lead > 0 && o[2] >= 2) { n.hidden = false; n.textContent = lead; $('oBig').textContent = '분 뒤 통제 기준 도달'; $('oSub').textContent = hhmm(tm + lead) + ' 쯤 · ' + (o[2] >= 3 ? '통제를 준비하세요' : '비·수위를 지켜보세요'); }
    else if (o[2] >= 3) { n.hidden = true; $('oBig').textContent = '통제를 준비하세요'; $('oSub').textContent = '위험 단계가 유지되고 있어요'; }
    else { n.hidden = true; $('oBig').textContent = o[2] >= 1 ? '비 소식이 있어요' : '지금은 위험 신호가 없어요'; $('oSub').textContent = '5분마다 다시 계산해요'; }
    // 시간 막대
    var g = $('oG'), y = $('oY'), ob = $('oO'), lg = $('olG'), ly = $('olY'), lo = $('olO'), big = $('oTb');
    function grow(a, b, c) { [a, b, c].forEach(function (v, k) { var s = [g, y, ob][k], l = [lg, ly, lo][k]; s.style.flexGrow = v; s.hidden = !v; l.style.flexGrow = v; l.hidden = !v; l.textContent = ''; }); }
    if (lead != null && lead > 0 && o[2] >= 2) {
      var safe = Math.max(lead - 20, 0), tot = Math.max(lead / 0.75, 40); grow(safe, Math.min(20, lead), tot - lead);
      big.textContent = safe > 0 ? hhmm(tm + lead) + '쯤 통제 기준에 닿는 것으로 계산돼요' : '서둘러야 해요 · ' + hhmm(tm + lead) + ' 통제 예상';
      if (safe > 0) lg.textContent = '지금'; ly.textContent = '서둘러요'; lo.textContent = hhmm(tm + lead) + ' 통제';
    } else if (o[2] >= 3 || x.current === '통제') { big.textContent = '지금은 지나가지 마세요'; grow(0, 0, 1); lo.textContent = '통제 구간'; }
    else { big.textContent = '올라간 단계 없음'; grow(1, 0, 0); lg.textContent = '올라간 단계 없음'; }
    $('oTime').setAttribute('aria-label', big.textContent);
    $('oWhy').textContent = x.reason;
  }
  function stop() { playing = false; clearInterval(timer); $('playIc').setAttribute('d', 'M7 4v16l13-8z'); $('play').setAttribute('aria-label', '재생'); }
  $('play').onclick = function () {
    if (playing) { stop(); return; }
    if (+sl.value >= f.length - 1) sl.value = 0;
    playing = true; $('playIc').setAttribute('d', 'M6 4h4v16H6zM14 4h4v16h-4z'); $('play').setAttribute('aria-label', '일시정지');
    timer = setInterval(function () { if (+sl.value >= f.length - 1) { stop(); return; } sl.value = +sl.value + 1; show(); }, 700);
  };
  sl.oninput = function () { stop(); show(); };
  show();
}).catch(function () { $('title').textContent = '자료를 불러오지 못했어요'; });
