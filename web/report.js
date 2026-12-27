'use strict';
/* 공개 성적표·모델 설명서. 서버 자료는 textContent 로만 넣는다. */
function $(i) { return document.getElementById(i); }
function el(t, c, x) { var e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; }
function list(arr, cls) { var u = el('ul', cls); [].concat(arr || []).forEach(function (t) { u.appendChild(el('li', null, t)); }); return u; }
try { fetch('/api/ev?e=report', {cache: 'no-store', keepalive: true, credentials: 'same-origin'}).catch(function () {}); } catch (x) {}
fetch('/api/scorecard', {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (d) {
  $('intro').textContent = (d.intro || '') + (d.updated ? ' (정리: ' + d.updated + ')' : '');
  var L = d.live || {};
  if (L.n > 0 || L.other > 0) {
    var b = $('liveBody'); $('liveBox').hidden = false;
    var cmp = L.comparable != null ? L.comparable : L.n;
    b.appendChild(el('div', 'big', cmp > 0 ? '비가 와서 생긴 통제 ' + cmp + '건 중 ' + L.caught + '건을 먼저 알렸어요' + (L.median != null ? ' (중앙값 ' + L.median + '분 앞)' : '')
                                          : '비 때문에 생긴 통제는 아직 없어요(비교 대기 중)'));
    b.appendChild(el('p', 'note', (L.first || '') + ' 부터 국가교통정보센터의 지하차도 침수·통제 정보 ' + L.n + '건을 서버가 받아, 우리 앱이 그 전에 처음 낸 알림과 자동으로 비교해요. 놓친 것도 그대로 적어요.'));
    var oth = [];
    if (L.nolog) oth.push('그 시각 우리 서버 기록이 없어 비교할 수 없는 것 ' + L.nolog + '건(서버 운영 전·점검 중)');
    if (L.other) oth.push('공사·사고 등 물과 무관한 통제 ' + L.other + '건(비교에서 뺐어요)');
    if (L.dry) oth.push('통제 전 6시간 동안 비가 시간당 1mm도 안 온 것 ' + L.dry + '건(점검·공사 등 비 이외의 이유일 수 있어요)');
    if (oth.length) { b.appendChild(el('p', 'note', '비교에서 따로 센 것:')); b.appendChild(list(oth)); }
    if (L.misses && L.misses.length) { b.appendChild(el('p', 'note', '비가 왔는데 먼저 알리지 못한 것:')); b.appendChild(list(L.misses.map(function (m) { return m.start.replace('T', ' ') + ' ' + m.name; }))); }
  }
  var box = $('checks');
  (d.checks || []).forEach(function (c) {
    var s = el('details', 'fold ck'), sm = el('summary'), lt = el('span', 'lt');
    lt.appendChild(el('b', null, c.title)); lt.appendChild(el('span', null, [].concat(c.result || [])[0] || ''));
    sm.appendChild(lt); sm.appendChild(el('span', 'ck-tag', c.tag)); s.appendChild(sm);
    var bd = el('div', 'fold-b');
    bd.appendChild(el('h3', null, '어떻게 확인했나')); bd.appendChild(el('p', null, c.method));
    bd.appendChild(el('h3', null, '결과')); bd.appendChild(list(c.result));
    bd.appendChild(el('h3', null, '한계와 약점')); bd.appendChild(list(c.limit, 'lim'));
    if (c.id === 'days') { var a = el('a', 'rlink', '그날 다시 보기'); a.href = '/replay_day.html'; bd.appendChild(a); }
    s.appendChild(bd); box.appendChild(s);
  });
  var f = $('fails'); (d.fails || []).forEach(function (t) { f.appendChild(el('li', null, t)); });
  var cd = $('card'); (d.card || []).forEach(function (c) { cd.appendChild(el('h3', null, c.h)); cd.appendChild(el('p', null, c.p)); });
}).catch(function () { $('intro').textContent = '자료를 불러오지 못했어요. 잠시 뒤에 다시 열어 주세요.'; });
