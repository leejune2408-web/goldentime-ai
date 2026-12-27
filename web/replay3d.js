'use strict';
/* 오송 사고 재현 3D(jg3d.js): 시각 슬라이더(#now)를 따라 물이 부드럽게 차오름. 공개 데이터(/replay3d.json)만 사용 */
(function () {
  function $(i) { return document.getElementById(i); }
  var card = $('card3d'), cv = $('three');
  if (!card || !cv) return;
  function off() { card.hidden = true; }
  if (!window.THREE || !window.JG3D) return off();
  var jeonju = document.body.classList.contains('rj');       /* 전주 후향 시뮬레이션: 수심은 0(침수 없음), 비의 세기·하천 수위만 따라감 */
  fetch(jeonju ? '/replay_jeonju.json' : '/replay3d.json').then(function (r) { return r.json(); }).then(function (d) {
    if (!d.geom) return off();
    var nm = ((d.title || '').match(/[가-힣0-9]+지하차도/) || [''])[0];
    var v; try { v = JG3D(cv, Object.assign({ name: nm }, d.geom)); } catch (e) { return off(); }
    if (jeonju) d = {geom: d.geom, wl: d.wl, frames: d.frames.map(function (f) { return {t: f.t, depth: 0, rain: (f.rain10 || 0) * 6, wl: f.wl}; })};
    var idx = {}; d.frames.forEach(function (f, i) { idx[f.t] = i; });
    var last = null;
    function tick() {
      requestAnimationFrame(tick);
      var t = ($('now').textContent || '').trim();
      if (t === last || !(t in idx)) return;
      var k = idx[t], scrub = last === null || Math.abs(k - (idx[last] == null ? -9 : idx[last])) > 2; last = t; var f = d.frames[k];
      if (scrub) v.jump(f.depth); v.set(f.depth, f.rain);   /* 슬라이더로 건너뛰면 바로 그 수심으로(표시와 글자가 어긋나지 않게) */
      $('c3d').textContent = jeonju ? t + ' 지하차도 안 수심 0cm, 하천 수위 ' + (f.wl == null ? '-' : f.wl.toFixed(2)) + 'm (' + d.wl.station + ', 경보수위 ' + d.wl.wrn + 'm)'
        : t + ' 지하차도 안 수심 ' + (f.depth < 1 ? Math.round(f.depth * 100) + 'cm' : f.depth.toFixed(2) + 'm') + ', 하천 수위 EL.' + f.stage.toFixed(2) + 'm (임시제방 마루 EL.' + d.crest + 'm)';
    }
    tick();
  }).catch(off);
})();
