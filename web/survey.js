'use strict';
/* 1분 설문. 점수 5개(1~5) + 하는 일 + (선택) 나이대·한 줄. 한 번 보내면 이 기기에서는 다시 묻지 않는다. */
var Qs = [['use', '출발 전에 판단하는 데 도움이 돼요'], ['clear', '한눈에 이해하기 쉬워요'], ['trust', '믿을 만해요'], ['intent', '비 오는 날 계속 쓰고 싶어요'], ['detour', '위험 알림이 뜨면 다른 길로 돌아가겠어요']];
var ROLES = [['driver', '운전하는 사람'], ['dispatcher', '배차·운행 관리'], ['muni', '지자체·공공 담당'], ['resident', '지나다니는 주민'], ['other', '기타']];
var AGES = [['u19', '10대 이하'], ['20s', '20대'], ['30s', '30대'], ['40s', '40대'], ['50s', '50대'], ['60p', '60대 이상']];
var ans = {role: 'other', age: ''};
function $(i) { return document.getElementById(i); }
function el(t, c, x) { var e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; }
function done() { try { return !!localStorage.getItem('jg_survey'); } catch (e) { return false; } }
function ready() { $('send').disabled = !Qs.every(function (q) { return ans[q[0]]; }); }
function group(box, list, key, single) {
  list.forEach(function (o) {
    var b = el('button', null, o[1]); b.type = 'button'; b.setAttribute('aria-pressed', 'false');
    b.onclick = function () { ans[key] = ans[key] === o[0] && key === 'age' ? '' : o[0]; Array.prototype.forEach.call(box.children, function (c, i) { c.setAttribute('aria-pressed', String(ans[key] === list[i][0])); }); };
    box.appendChild(b);
  });
}
Qs.forEach(function (q) {
  var w = el('div', 'q'), r = el('div', 'sc'); w.appendChild(el('b', null, q[1]));
  for (var i = 1; i <= 5; i++) (function (n) { var b = el('button', null, String(n)); b.type = 'button'; b.setAttribute('aria-pressed', 'false'); b.onclick = function () { ans[q[0]] = n; Array.prototype.forEach.call(r.children, function (c, k) { c.setAttribute('aria-pressed', String(k + 1 === n)); }); ready(); }; r.appendChild(b); })(i);
  w.appendChild(r); var l = el('div', 'sc-l'); l.appendChild(el('span', null, '전혀 아니에요')); l.appendChild(el('span', null, '매우 그래요')); w.appendChild(l); $('qs').appendChild(w);
});
group($('roleOpts'), ROLES, 'role'); group($('ageOpts'), AGES, 'age');
try { fetch('/api/ev?e=survey', {cache: 'no-store', keepalive: true, credentials: 'same-origin'}).catch(function () {}); } catch (x) {}
if (done()) { $('send').disabled = true; $('msg').hidden = false; $('msg').textContent = '이미 답해 주셨어요. 고맙습니다!'; }
$('send').onclick = function () {
  $('send').disabled = true;
  var b = {use: ans.use, clear: ans.clear, trust: ans.trust, intent: ans.intent, detour: ans.detour, role: ans.role, age: ans.age, text: $('txt').value};
  fetch('/api/survey', {method: 'POST', cache: 'no-store', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(function (r) { return r.json(); }).then(function (j) {
    $('msg').hidden = false;
    if (j.ok) { try { localStorage.setItem('jg_survey', '1'); } catch (e) {} $('msg').textContent = '고맙습니다! 큰 도움이 돼요.'; }
    else { $('msg').textContent = j.error || '보내지 못했어요. 잠시 뒤에 다시 해 주세요.'; $('send').disabled = false; }
  }).catch(function () { $('msg').hidden = false; $('msg').textContent = '보내지 못했어요. 인터넷 연결을 확인해 주세요.'; $('send').disabled = false; });
};
