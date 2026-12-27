'use strict';
/* 운영 현황 화면. 서버 자료는 textContent 로만 넣는다. */
function $(i) { return document.getElementById(i); }
function el(t, c, x) { var e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; }
function kpi(b, s) { var k = el('div', 'kpi'); k.appendChild(el('b', null, b)); k.appendChild(el('span', null, s)); $('kpis').appendChild(k); }
var CL = {'정상': '#3FBF86', '관심': '#F2C14E', '주의': '#F07A2B', '통제준비': '#D8452E', '즉시통제': '#7A1B10', '자료없음': '#B8C0CF'};
var UI = {'정상': '특이 신호 없음', '관심': '지켜보기', '주의': '우회 고려', '통제준비': '우회 권장', '즉시통제': '진입 자제 권고', '자료없음': '확인 불가'};
try { fetch('/api/ev?e=status', {cache: 'no-store', keepalive: true, credentials: 'same-origin'}).catch(function () {}); } catch (x) {}
fetch('/api/status', {cache: 'no-store', credentials: 'same-origin'}).then(function (r) { return r.json(); }).then(function (d) {
  $('stTime').textContent = d.time + ' 기준'; $('kpis').textContent = '';   /* 서버가 미리 채운 값(자바스크립트 없이 보는 용)은 지우고 새 값으로 */
  var a = d.availability || {};
  kpi(a.pct != null ? a.pct + '%' : '-', '최근 7일 가동률' + (a.since ? ' (' + a.since.slice(0, 10) + '부터)' : ''));
  kpi(d.uptime_h + '시간', '서버 연속 가동');
  kpi(String(d.data.underpasses), '감시 중인 지하차도');
  kpi(d.data.calc_age_min != null ? d.data.calc_age_min + '분 전' : '-', '마지막 계산 (5분마다 갱신)');
  var U = d.use || {};
  if (U.people_total) kpi(U.people_total.toLocaleString() + '명', '누적 사용자 (' + U.people_since.slice(5).replace('-', '/') + '부터, 하루 최대 ' + U.people_max_day + '명)');
  if (U.app_opens) kpi(U.app_opens.toLocaleString() + '회', '앱 실행 횟수');
  if (U.fb_notes) kpi(U.fb_notes + '개', '남긴 의견 글');
  kpi(String((d.totals || {}).mcp || 0), 'MCP 도구 호출(누적)');
  kpi(String((d.totals || {}).feed || 0), '표준 피드 조회(누적)');
  var lv = d.data.levels || {}, tot = d.data.underpasses || 1, bar = el('div', 'bar'), lg = el('div', 'lvl');
  Object.keys(CL).forEach(function (k) { if (!lv[k]) return; var i = el('i'); i.style.flexGrow = lv[k]; i.style.background = CL[k]; bar.appendChild(i); lg.appendChild(el('span', null, UI[k] + ' ' + lv[k])); });
  $('lvBox').appendChild(bar); $('lvBox').appendChild(lg);
  $('lvBox').appendChild(el('p', 'note', '자료를 못 받은 곳 ' + (d.data.no_data || 0) + '곳은 안전하다고 하지 않고 "확인 불가"로 표시해요. 가장 최근 관측 ' + (d.data.newest_obs || '-')));
  var tb = $('usage').querySelector('tbody');
  (d.usage || []).slice().reverse().forEach(function (r) {
    var tr = el('tr'); [r.day.slice(5), r.people == null ? '-' : r.people, r.mcp, r.feed, r.survey].forEach(function (v) { tr.appendChild(el('td', null, String(v))); }); tb.appendChild(tr);
  });
  var s = d.survey || {}, sb = $('svBox');
  if (s.ready) {
    var N = {use: '출발 전 판단에 도움이 돼요', clear: '한눈에 이해돼요', trust: '믿을 만해요', intent: '계속 쓰고 싶어요', detour: '알림이 뜨면 돌아가겠어요'};
    sb.appendChild(el('p', 'note', '응답 ' + s.n + '명 · 5점 만점 평균 (4~5점 준 비율)'));
    Object.keys(N).forEach(function (k) { if (s.mean[k] == null) return; var r = el('div', 'sv'); r.appendChild(el('span', null, N[k])); r.appendChild(el('b', null, s.mean[k] + '점 (' + s.top2_pct[k] + '%)')); sb.appendChild(r); });
    sb.appendChild(el('p', 'note', '자발적으로 답한 사람들이라 전체 국민을 대표하지는 않아요. 직접 설문에 참여해 보세요: '));
  } else sb.appendChild(el('p', 'note', '지금까지 응답 ' + (s.n || 0) + '명. 5명이 모이면 평균을 공개해요.'));
  var a2 = el('a', 'rlink', '1분 설문 하러 가기'); a2.href = '/survey.html'; sb.appendChild(a2);
  var t = d.tests, tbx = $('testBox');
  if (t && t.total) { tbx.appendChild(el('div', 'big', t.passed + ' / ' + t.total + '개 통과')); tbx.appendChild(el('p', 'note', (t.time || '') + ' 배포 전 점검 결과예요.' + (t.failed && t.failed.length ? ' 실패: ' + t.failed.join(', ') : ''))); }
  else tbx.appendChild(el('p', 'note', '배포 전 점검(자동 시험)을 돌리면 결과가 여기에 표시돼요.'));
  var c = d.control_log || {}, cb = $('ctlBox');
  if (c.n > 0) cb.appendChild(el('div', 'big', c.n + '건 중 ' + c.caught + '건을 통제보다 먼저 알렸어요' + (c.median != null ? ' (중앙값 ' + c.median + '분)' : '')));
  else cb.appendChild(el('p', 'note', '국가교통정보센터의 실제 지하차도 통제 기록을 서버가 모으는 중이에요. 비가 와서 통제가 생기면 우리 알림과 자동으로 비교해 여기에 올라와요.'));
  var sf = d.seoul_fill || {}, sx = $('seoulBox');
  if (sx) {
    if (sf.seeds) {
      var ss = sf.seed_state || {};
      sx.appendChild(el('div', 'big', '새로 넣은 서울 지하차도 ' + (sf.new_sites || 0) + '곳'));
      sx.appendChild(el('p', 'note', '국토부 시설물안전법 현황·행안부 자료에서 목록에 없던 ' + sf.seeds + '곳을 찾는 중: 위치 찾음 ' + (ss.found || 0) + ' · 이미 있던 곳과 같은 곳 ' + (sf.seed_same_as_existing || 0) + ' · 못 찾음 ' + (ss.notfound || 0) +
        ' · 차도 아님 ' + (ss.not_road || 0) + '. OpenStreetMap 지하 차도 ' + (sf.osm_groups || 0) + '곳 대조(새로 ' + (sf.new_from_osm || 0) + '곳, 이름 없는 곳 포함). 공식 이름으로 바꾼 곳 ' + (sf.renamed || 0) + ' · 하천 수위 연결 ' + (sf.river_linked || 0) + '곳. (' + (sf.checked || '') + ')'));
      if (sf.not_found_names && sf.not_found_names.length) sx.appendChild(el('p', 'note', '아직 못 찾은 곳: ' + sf.not_found_names.join(', ')));
    } else sx.appendChild(el('p', 'note', sf.skip ? ('대기 중: ' + sf.skip) : '서버가 서울 지하차도 위치를 찾고 있어요(시작 후 몇 분 걸려요).'));
  }
  var sw = d.sewer || {}, wx = $('sewerBox');
  if (wx) {
    if (sw.enabled) {
      wx.appendChild(el('div', 'big', '수위계 ' + (sw.sensors || 0) + '곳 · 지하차도 ' + (sw.linked_underpasses || 0) + '곳 연결'));
      var c2 = sw.collect || {};
      wx.appendChild(el('p', 'note', '위치 확인 ' + (sw.located || 0) + '곳, 지금 오르는 곳 ' + (sw.rising || 0) + ' · 거의 찬 곳 ' + (sw.high || 0) + ' · 평소 수위 학습 중 ' + (sw.learning || 0) + '. 마지막 수집 ' + (c2.at || '-') + (c2.err ? ' (실패 ' + c2.err + '개 구)' : '') + '. ' + (sw.note || '')));
    } else wx.appendChild(el('p', 'note', '서울 열린데이터광장 인증키를 넣으면 켜져요(맨홀 하수관 수위 약 430곳, 1분 간격).'));
  }
}).catch(function () { $('stTime').textContent = '자료를 불러오지 못했어요'; });
