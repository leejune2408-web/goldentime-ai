'use strict';
/* 운전 모드·노선 감시 계산부(화면과 분리 — node 로도 시험한다).
   · 위치는 이 기기 안에서만 계산한다. 서버로 보내지 않는다.
   · 말하는 문장은 '예보·특보·경보' 같은 공식 용어를 쓰지 않고 '위험 신호'로 쓴다(참고용 정보). */
(function (root) {
  var RANK = {'정상': 0, '관심': 1, '주의': 2, '통제준비': 3, '즉시통제': 4, '자료없음': -1};
  var D2R = Math.PI / 180;

  function dist(a, b) {                       // 두 점 사이 거리(m)
    var x = (b.lon - a.lon) * D2R * Math.cos((a.lat + b.lat) / 2 * D2R), y = (b.lat - a.lat) * D2R;
    return Math.sqrt(x * x + y * y) * 6371000;
  }
  function bearing(a, b) {                     // a → b 방향(도, 북쪽 0, 시계방향)
    var y = Math.sin((b.lon - a.lon) * D2R) * Math.cos(b.lat * D2R);
    var x = Math.cos(a.lat * D2R) * Math.sin(b.lat * D2R) - Math.sin(a.lat * D2R) * Math.cos(b.lat * D2R) * Math.cos((b.lon - a.lon) * D2R);
    return (Math.atan2(y, x) / D2R + 360) % 360;
  }
  function angdiff(a, b) { var d = Math.abs(a - b) % 360; return d > 180 ? 360 - d : d; }

  function segDist(p, a, b) {                  // 점 p 와 선분 ab 사이 거리(m)
    var k = Math.cos(p.lat * D2R), ax = (a[1] - p.lon) * k, ay = a[0] - p.lat, bx = (b[1] - p.lon) * k, by = b[0] - p.lat;
    var dx = bx - ax, dy = by - ay, L = dx * dx + dy * dy, t = L ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / L)) : 0;
    var px = ax + t * dx, py = ay + t * dy;
    return Math.sqrt(px * px + py * py) * D2R * 6371000;
  }
  function pathDist(p, path) {                 // 경로(점 목록 [lat,lon])와 p 사이 가장 가까운 거리(m)와 순서
    var best = Infinity, at = 0;
    for (var i = 0; i + 1 < path.length; i++) { var d = segDist(p, path[i], path[i + 1]); if (d < best) { best = d; at = i; } }
    return {m: best, i: at};
  }
  function onRoute(items, path, r) {           // 경로에서 r(m) 안에 있는 지하차도, 경로 순서대로
    var out = [];
    items.forEach(function (u) { var q = pathDist(u, path); if (q.m <= r) out.push({u: u, m: q.m, i: q.i}); });
    out.sort(function (a, b) { return a.i - b.i; });
    return out;
  }

  /* 운전 중 경고 대상 고르기 — 주의 이상만. 진행 방향 앞쪽(±60°)만 본다.
     속도가 낮거나 방향을 모르면 반경을 절반으로 줄여 사방을 본다. */
  function pickAlerts(items, pos, heading, speed) {
    var known = heading != null && speed != null && speed >= 3, out = [];
    items.forEach(function (u) {
      var r = RANK[u.level]; if (r == null || r < 2) return;
      var d = dist(pos, u), lim = r >= 3 ? 3000 : 1500;
      if (known) { if (angdiff(bearing(pos, u), heading) > 60 || d > lim) return; }
      else if (d > lim / 2) return;
      out.push({u: u, r: r, d: d});
    });
    out.sort(function (a, b) { return b.r - a.r || a.d - b.d; });
    return out;
  }

  /* 같은 경고를 반복해서 말하지 않게: 단계가 올랐거나, 5분이 지났고 500m 넘게 가까워졌을 때만 다시 말한다. */
  function shouldSpeak(mem, a, now) {
    var m = mem[a.u.id];
    if (!m || a.r > m.r || (now - m.t > 300000 && m.d - a.d > 500)) { mem[a.u.id] = {r: a.r, d: a.d, t: now}; return true; }
    if (a.d < m.d) m.d = a.d;
    return false;
  }

  function fmtDist(m, lang, speech) {
    var v = Math.max(100, Math.round(m / 100) * 100), ko = speech && lang === 'ko';
    if (v >= 1000) { var k = (v / 1000).toFixed(1).replace(/\.0$/, ''); return k + (lang === 'zh' ? '公里' : ko ? '킬로미터' : ' km'); }
    return v + (lang === 'zh' ? '米' : ko ? '미터' : ' m');
  }
  function nm(n) { return n ? (/차도|지하도|굴다리|터널/.test(n) ? n : n + ' 지하차도') : '지하차도'; }

  var T = {
    ko: {
      name: '한국어', voice: 'ko-KR', lv: ['올라간 단계 없음', '지켜보기', '우회 고려', '우회 권장', '진입 자제 권고'],
      say: [null, null,
        function (n, d) { return '앞 ' + d + ' ' + nm(n) + ', 물이 찰 수 있어요. 우회를 생각해 두세요.'; },
        function (n, d) { return '앞 ' + d + ' ' + nm(n) + ', 다른 길을 권해요.'; },
        function (n, d) { return '앞 ' + d + ' ' + nm(n) + ', 들어가지 않기를 권해요.'; }],
      none: '앞쪽에 단계가 올라간 곳이 없어요. 위험이 없다는 뜻은 아니에요', stale: '자료가 오래됐어요. 현장 안내를 따르세요', test: '소리가 들리면 준비 끝이에요. 운전 중에는 화면을 만지지 마세요.', start: '운전 모드를 시작해요'
    },
    en: {
      name: 'English', voice: 'en-US', lv: ['No raised level', 'Watch', 'Consider detour', 'Detour advised', 'Avoid entering'],
      say: [null, null,
        function (n, d) { return 'Underpass ahead in ' + d + '. It may flood. Consider a detour.'; },
        function (n, d) { return 'Underpass ahead in ' + d + '. Another road is advised.'; },
        function (n, d) { return 'Underpass ahead in ' + d + '. We advise not entering.'; }],
      none: 'No raised level ahead. This does not mean it is safe', stale: 'Data is old. Follow on-site instructions', test: 'If you hear this, you are ready. Do not touch the screen while driving.', start: 'Driving mode started'
    },
    vi: {
      name: 'Tiếng Việt', voice: 'vi-VN', lv: ['Chưa tăng mức', 'Theo dõi', 'Cân nhắc đường khác', 'Nên đi đường khác', 'Khuyên không đi vào'],
      say: [null, null,
        function (n, d) { return 'Phía trước ' + d + ' có hầm chui. Hãy cẩn thận và giảm tốc độ.'; },
        function (n, d) { return 'Phía trước ' + d + ' hầm chui đang nguy hiểm. Hãy đi đường khác.'; },
        function (n, d) { return 'Phía trước ' + d + ' hầm chui. Khuyên bạn không đi vào.'; }],
      none: 'Phía trước chưa tăng mức. Không có nghĩa là an toàn', stale: 'Dữ liệu đã cũ. Hãy làm theo hướng dẫn tại chỗ', test: 'Nếu nghe thấy âm thanh này là đã sẵn sàng. Khi lái xe, đừng chạm vào màn hình.', start: 'Đã bật chế độ lái xe'
    },
    zh: {
      name: '中文', voice: 'zh-CN', lv: ['级别未上升', '关注', '考虑绕行', '建议绕行', '建议不要进入'],
      say: [null, null,
        function (n, d) { return '前方' + d + '有下穿隧道，请注意并减速。'; },
        function (n, d) { return '前方' + d + '的下穿隧道很危险，请换一条路。'; },
        function (n, d) { return '前方' + d + '的下穿隧道，建议不要进入。'; }],
      none: '前方没有级别上升的地点。不代表安全', stale: '数据已过期，请听从现场指示', test: '听到这个声音就准备好了。开车时请不要触摸屏幕。', start: '已开启驾驶模式'
    }
  };

  function sentence(lang, a) {                 // 말할 문장. 한국어만 지하차도 이름을 말한다(다른 말은 이름 발음이 어색함)
    var t = T[lang] || T.ko, f = t.say[a.r >= 4 ? 4 : a.r];
    return f ? f(lang === 'ko' ? a.u.name : '', fmtDist(a.d, lang, true)).replace(/\s{2,}/g, ' ') : '';
  }

  var api = {RANK: RANK, T: T, dist: dist, bearing: bearing, angdiff: angdiff, segDist: segDist, pathDist: pathDist, onRoute: onRoute,
    pickAlerts: pickAlerts, shouldSpeak: shouldSpeak, fmtDist: fmtDist, sentence: sentence};
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.DC = api;
})(typeof window !== 'undefined' ? window : this);
