'use strict';
/* 오송 사고 재현: 같은 시각, 지금 방식과 골든타임 AI 를 나란히. 서버 자료는 textContent 로만. */
var LV = {'정상': ['올라간 단계 없음', 'lv-none', 0], '관심': ['지켜보기', 'lv-info', 1], '주의': ['우회 고려', 'lv-watch', 2], '통제준비': ['우회 권장', 'lv-danger', 3], '즉시통제': ['진입 자제 권고', 'lv-stop', 4]};
function $(i) { return document.getElementById(i); }
function hm(s) { var a = s.split(':'); return +a[0] * 60 + +a[1]; }
function mm(n) { return n >= 60 ? Math.floor(n / 60) + '시간' + (n % 60 ? ' ' + (n % 60) + '분' : '') : n + '분'; }
function hhmm(m) { m = ((m % 1440) + 1440) % 1440; return (m < 600 ? '0' : '') + Math.floor(m / 60) + ':' + ((m % 60) < 10 ? '0' : '') + (m % 60); }
fetch('/replay.json').then(function (r) { return r.json(); }).then(function (d) {
  var f = d.frames, sl = $('sl'), playing = false, timer = null;
  var flood = hm(d.floodStart), t0 = hm(f[0].t), t1 = hm(f[f.length - 1].t);
  $('title').textContent = d.title + ', 실제 기록으로 다시 계산';
  // 그날의 주요 시각: 침수 몇 분 전에 무엇이 나왔는지 한 줄로
  var tl = $('tline'); tl.textContent = '';
  var rows = [[d.marks.ready, '우회 권장', '이 앱', d.minutesBefore.ready, 'o'], [d.marks.ours, '진입 자제 권고', '이 앱', d.minutesBefore.ours, 'o'],
   [d.marks.current, '통제', '지금 방식', d.minutesBefore.current, 'c'], [d.floodStart, '지하차도 유입 시작', '감찰', 0, 'f']];
  (d.official || []).forEach(function (o) { rows.push([o[0], o[1], '감찰', 0, 'f']); });
  rows.sort(function (a, b) { return hm(a[0]) - hm(b[0]); });
  rows.forEach(function (r) {
    var li = document.createElement('li'); li.className = r[4];
    var a = document.createElement('b'); a.textContent = r[0]; li.appendChild(a);
    var w = document.createElement('span'); w.className = 'w'; w.textContent = r[2]; li.appendChild(w);
    var t = document.createElement('span'); t.className = 't'; t.textContent = r[1]; li.appendChild(t);
    var m = document.createElement('span'); m.className = 'm'; m.textContent = r[3] > 0 ? '유입 ' + mm(r[3]) + ' 전' : r[3] < 0 ? '유입 ' + mm(-r[3]) + ' 뒤' : ''; li.appendChild(m);
    tl.appendChild(li);
  });
  $('note').textContent = d.note.replace('충청북도 정보공개 회신 값', '충청북도에서 받은 값');
  sl.max = f.length - 1;
  // 시간 막대 아래 표시(우회 권장 / 지금 방식 통제)
  var mk = $('marks'); mk.textContent = '';
  function mark(t, cls, txt) { var p = (hm(t) - t0) / (t1 - t0) * 100, s = document.createElement('span'); s.className = cls; s.style.left = Math.min(Math.max(p, 6), 94) + '%'; s.textContent = txt; mk.appendChild(s); }
  mark(d.marks.ready, 'g', '우회 권장 ' + d.marks.ready); mark(d.marks.current, 'r', '지금 방식 ' + d.marks.current);
  var start = 0; for (var i = 0; i < f.length; i++) { if (f[i].t >= d.marks.ready) { start = i; break; } } sl.value = Math.max(start - 3, 0);
  function show() {
    var x = f[+sl.value], o = LV[x.ours] || LV['정상'], cNow = x.current === '통제', tm = hm(x.t);
    $('now').textContent = x.t;
    $('toFlood').textContent = x.toFlood > 0 ? '유입까지 ' + mm(x.toFlood) : '유입이 시작된 뒤';
    // 지금 방식
    $('cCard').className = 'big gray' + (cNow ? ' on' : '');
    $('cBig').textContent = cNow ? '통제됨, 수심 5cm 넘음' : '아무 알림도 없어요';
    $('cSub').textContent = cNow ? '물이 찬 뒤에야 통제 신호가 나가요' : '센서에 물이 닿기 전까지는 정상으로 보여요';
    $('cPhone').textContent = cNow ? '지하차도 통제 중' : '알림 없음'; $('cPhone').className = 'ph-b' + (cNow ? ' alert' : '');
    // 골든타임 AI
    $('oCard').className = 'big ' + o[1]; $('oChip').textContent = o[0]; $('oChip').className = 'chip lv-chip ' + o[1];
    var lead = x.lead, n = $('oNum');
    if (lead != null && lead > 0 && o[2] >= 2) { n.hidden = false; n.textContent = lead; $('oBig').textContent = '분 뒤 출동 준비 기준(5cm)'; $('oSub').textContent = hhmm(tm + lead) + '쯤 도달, ' + (o[2] >= 3 ? '다른 길을 권해요' : '비와 수위를 지켜보세요'); }
    else if (x.toFlood <= 0 || x.current === '통제') { n.hidden = true; $('oBig').textContent = '진입 자제 권고'; $('oSub').textContent = '이미 출동 준비 기준(5cm)을 넘었어요'; }
    else { n.hidden = true; $('oBig').textContent = o[2] >= 1 ? '비 소식이 있어요' : '올라간 단계가 없어요'; $('oSub').textContent = '5분마다 다시 계산해요'; }
    // 시간 막대
    var g = $('oG'), y = $('oY'), ob = $('oO'), lg = $('olG'), ly = $('olY'), lo = $('olO'), big = $('oTb');
    function grow(a, b, c) { [a, b, c].forEach(function (v, k) { var s = [g, y, ob][k], l = [lg, ly, lo][k]; s.style.flexGrow = v; s.hidden = !v; l.style.flexGrow = v; l.hidden = !v; l.textContent = ''; }); }
    if (o[2] >= 4) { big.textContent = '들어가지 않기를 권해요'; grow(0, 0, 1); lo.textContent = lead != null && lead > 0 ? hhmm(tm + lead) + ' 출동 준비 기준(5cm)' : '진입 자제 권고'; }
    else if (lead != null && lead > 0 && o[2] >= 2) {
      var safe = Math.max(lead - 20, 0), tot = Math.max(lead / 0.75, 40); grow(safe, Math.min(20, lead), tot - lead);
      big.textContent = safe > 0 ? hhmm(tm + lead) + '쯤 출동 준비 기준(5cm)에 닿는 것으로 계산돼요' : '서두르세요. ' + hhmm(tm + lead) + ' 출동 준비 기준';
      if (safe > 0) lg.textContent = '지금'; ly.textContent = '서둘러요'; lo.textContent = hhmm(tm + lead) + ' 5cm';
    } else if (o[2] >= 3 || x.current === '통제') { big.textContent = '지금은 지나가지 마세요'; grow(0, 0, 1); lo.textContent = '통제 구간'; }
    else { big.textContent = '올라간 단계가 없어요. 위험이 없다는 뜻은 아니에요'; grow(1, 0, 0); lg.textContent = '올라간 단계 없음'; }
    $('oTime').setAttribute('aria-label', big.textContent);
    $('oWhy').textContent = /위험 신호 없음/.test(x.reason || '') ? '' : x.reason;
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
