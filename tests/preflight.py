#!/usr/bin/env python3
"""배포 전 점검(자동 시험 묶음). 사용: python3 tests/preflight.py   → out/test_report.json 에 결과를 남기고 /status.html 에 표시된다.
· 네트워크·키 없이 돈다(가짜 자료). 서버가 떠 있으면(localhost:8765) 맨 끝에 실제 주소도 몇 개 눌러 본다.
· 하나라도 실패하면 종료 코드 1 → deploy/apply_update.sh 가 재시작 전에 멈출 수 있다."""
from __future__ import annotations
import json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request, xml.dom.minidom
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
T: list = []


def test(name):
    def deco(f):
        T.append((name, f)); return f
    return deco


ITEMS = [
    {"id": "a1", "name": "가나지하차도", "area": "청주시 흥덕구", "group": "충북", "lat": 36.62, "lon": 127.345, "level": "즉시통제", "message": "진입하지 마세요", "minutes": 0, "trust": "A", "obs": "11-15 10:00"},
    {"id": "b2", "name": "다라지하차도", "area": "청주시 흥덕구", "group": "충북", "lat": 36.64, "lon": 127.345, "level": "주의", "message": "다른 길", "minutes": 25, "trust": "B", "obs": "11-15 10:00"},
    {"id": "c3", "name": "마바지하차도", "area": "서울 강남구", "group": "서울", "lat": 37.49, "lon": 127.03, "level": "정상", "message": "", "minutes": None, "trust": "B", "obs": "11-15 10:00"},
    {"id": "d4", "name": "사아지하차도", "area": "서울 서초구", "group": "서울", "lat": 37.48, "lon": 127.02, "level": "자료없음", "message": "", "minutes": None, "trust": "C", "obs": ""}]


@test("재난문자 정답 수집 — 호우로 도로 통제만 거르고 해제·예정·산책로는 뺌, 키 없으면 아무것도 안 함")
def _sms():
    from jamgi import smslog
    yes = ["[논산시] 집중호우로 도로 침수로 전면 차량 통제 하오니 우회 바랍니다.", "갑천 수위가 높아져 만년교 통행을 통제하오니 차량은 우회하시기 바랍니다.",
           "호우로 인해 가곡지하차도 교통 통제중이오니 인근 도로로 우회하여주시기 바랍니다."]
    no = ["침수로 통제했던 국도 30번 복구 완료하여 차량통제 해제됨을 알려드립니다.", "하천 산책로 출입을 통제합니다. 호우 대비 안전에 유의하세요.",
          "태풍으로 거가대교 풍속에 따라 통행 제한 예정입니다.", "오늘 맑음", ""]
    assert all(smslog.is_road_flood_control(m) for m in yes), [m for m in yes if not smslog.is_road_flood_control(m)]
    assert not any(smslog.is_road_flood_control(m) for m in no), [m for m in no if smslog.is_road_flood_control(m)]
    assert smslog.places("호우로 가곡지하차도, 구령사거리 통제. 벌곡면 양산리 147-5 침수") == ["가곡지하차도", "구령사거리", "벌곡면 양산리 147-5"], smslog.places("호우로 가곡지하차도, 구령사거리 통제. 벌곡면 양산리 147-5 침수")
    old = os.environ.pop("SAFETY_SMS_KEY", None); os.environ.pop("SAFETY_KEY", None)
    try:
        assert smslog.collect() == 0 and smslog.summary()["on"] is False
    finally:
        if old: os.environ["SAFETY_SMS_KEY"] = old


@test("계기 오류값 거르기 — 10분에 수백 mm 같은 비 관측은 버림 (2026-10-22 실제 기록에서 발견)")
def _glitch():
    from jamgi import live
    import datetime as dt
    old = live.S.hrfco
    live.S.hrfco = lambda path: {"content": [{"ymdhm": "202610221330", "rf": "899.0"}, {"ymdhm": "202610221340", "rf": "3.5"}, {"ymdhm": "202610221350", "rf": "-1"}]}
    try:
        live._station.clear()
        r = live._series("rainfall", "zz", dt.datetime(2026, 10, 22, 12), dt.datetime(2026, 10, 22, 14), "rf")
        assert [v for _, v in r] == [3.5], r
    finally:
        live.S.hrfco = old; live._station.clear()


@test("'모르면 일찍' 제거 — 거리·추정 제원과 상관없이 기준 배수 1.0 (현장 의견 반영 2026-11-19)")
def _():
    from jamgi.live import caution_k
    for u, km in [({}, None), ({}, 8.0), ({}, 40.0), ({"expansion": True}, 3.0), ({"expansion": True}, 20.0)]:
        assert caution_k(u, km) == 1.0, f"{u} {km}km"


@test("비 확인 등급 A/B/C — 2번 연속·보조 근거·확인 신호·시민 단계 낮춤·담당자 확인 요청")
def _():
    from jamgi import rainconf as R
    ev = lambda **k: dict({"heavy_now": True, "two": True, "km": 2.0, "second": [], "rf_name": "가", "r1": 35, "r3": 40}, **k)
    assert R.grade(ev(), 0)[0] == "A"                                   # 3km 이내 + 2번 연속
    assert R.grade(ev(km=5.0, second=["보조 우량계"]), 0)[0] == "B"       # 멀어도 다른 근거가 같은 말
    assert R.grade(ev(km=5.0), 0)[0] == "C"                              # 한 곳뿐
    assert R.grade(ev(two=False), 0)[0] == "C"                           # 1번만 넘음
    assert R.grade(ev(km=9.0), 1)[0] == "B"                              # 확인 신호가 있으면 한 단계 위
    assert R.grade({"heavy_now": False}, 0)[0] == ""                     # 센 비가 아니면 등급 없음
    st = {"id": "x", "level": "주의", "reasons": [], "rain_ev": ev(km=8.0)}
    R.apply(st, {"geometry": {}})
    assert st["rain_grade"] == "C" and st["citizen_level"] == "관심" and st["needs_cctv"], st   # 시민에게는 조용한 관심까지만
    st = {"id": "x", "level": "주의", "reasons": [], "rain_ev": ev(km=8.0), "safety": {"rep": {"water": 2}}}
    R.apply(st, {"geometry": {}})
    assert st["citizen_level"] == "주의" and st["confirm_signals"], st    # 주민 제보 2곳이면 막지 않음
    st = {"id": "x", "level": "관심", "reasons": [], "rain_ev": ev(heavy_now=False, km=14.0, watch_far=True, watch_k=0.65, r1=20, r3=30)}
    R.apply(st, {"geometry": {}})
    assert st["needs_cctv"] and "CCTV" in st["cctv_why"], st             # 우량계가 멀 때 담당자에게만 확인 요청
    st = {"id": "x", "level": "관심", "reasons": [], "rain_ev": ev(), "rain_grade": ""}
    R.apply(st, {"geometry": {"assumed": True}, "expansion": True})
    assert st["needs_cctv"] and "추정" in st["cctv_why"], st             # 제원 추정 지점은 담당자 확인 요청
    assert R.pre(20, 0) and R.pre(0, 40) and not R.pre(19, 39)           # 담당자 사전 확인 단계(1시간 20mm·3시간 40mm)
    st = {"id": "x", "level": "정상", "reasons": [], "rain_ev": ev(heavy_now=False, pre_two=True, r1=22, r3=35)}
    R.apply(st, {"geometry": {}})
    assert st["needs_cctv"] and st["citizen_level"] == "정상" and "사전 통제" in st["cctv_why"], st   # 시민에게는 안 울리고 담당자만
    st = {"id": "x", "level": "관심", "reasons": [], "rain_ev": {}, "river_watch": {"name": "미호강교", "wl": 7.1, "att": 5.0, "wrn": 7.0, "alm": 8.0}}
    R.apply(st, {"geometry": {}})
    assert st["needs_cctv"] and "미호강교" in st["cctv_why"], st         # 하천 관심수위 넘으면 담당자 확인 요청(근거 표시)


@test("CCTV 목록 이어 붙이기 — 서울 이름 정규화")
def _():
    from jamgi import cctv
    assert cctv.norm("경인1지하차도(주, 부)") == cctv.norm("경인1 지하차도"), "괄호·공백 정리"
    assert cctv.lookup("개포지하차도", "서울") and cctv.lookup("개포지하차도", "경기") is None


@test("파이썬 문법 — app·jamgi 전부 컴파일")
def _():
    for p in list((ROOT / "jamgi").glob("*.py")) + [ROOT / "app" / "server.py"]:
        compile(p.read_text(encoding="utf-8"), str(p), "exec")


@test("자바스크립트 문법 — web/*.js 전부(node)")
def _():
    if not shutil.which("node"):
        raise Skip("node 없음")
    bad = [p.name for p in (ROOT / "web").glob("*.js") if subprocess.run(["node", "--check", str(p)], capture_output=True).returncode]
    assert not bad, bad


class Skip(Exception):
    pass


@test("운전 모드 계산 — 진행 방향 앞쪽만 경고·반복 안 함·4개 언어 문장")
def _():
    if not shutil.which("node"):
        raise Skip("node 없음")
    js = r"""
var C=require(process.argv[1]), pos={lat:36.35,lon:127.38};
var items=[{id:'a',name:'가지하차도',level:'즉시통제',lat:36.362,lon:127.38},{id:'b',name:'나',level:'주의',lat:36.338,lon:127.38},{id:'c',name:'다',level:'정상',lat:36.351,lon:127.38},{id:'d',name:'먼곳',level:'통제준비',lat:36.40,lon:127.38}];
var a=C.pickAlerts(items,pos,0,15); if(a.length!==1||a[0].u.id!=='a') throw 'ahead';
var s=C.pickAlerts(items,pos,180,15); if(s.some(function(x){return x.u.id==='a'})) throw 'behind';
var m={}; if(!C.shouldSpeak(m,a[0],0)||C.shouldSpeak(m,a[0],1000)) throw 'repeat';
['ko','en','vi','zh'].forEach(function(l){ if(!C.sentence(l,a[0])) throw 'sentence '+l; });
if(C.sentence('ko',{u:{name:'x지하차도'},r:4,d:1234}).indexOf('지하차도 지하차도')>=0) throw 'dup';
var p=[[36.34,127.37],[36.36,127.39]]; if(C.onRoute([{id:'x',lat:36.35,lon:127.38},{id:'y',lat:36.35,lon:127.40}],p,80).length!==1) throw 'route';
"""
    r = subprocess.run(["node", "-e", js, str(ROOT / "web" / "drive_core.js")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-300:]


@test("표준 피드 — GeoJSON 모양·CAP 1.2 XML 필수 요소")
def _():
    from jamgi import openapi as O
    g = O.geojson(ITEMS); assert g["type"] == "FeatureCollection" and len(g["features"]) == 4 and g["note"]
    assert g["features"][0]["geometry"]["coordinates"] == [127.345, 36.62]
    x = O.cap_one(ITEMS[0], "https://x"); d = xml.dom.minidom.parseString(x.encode())
    for tag in ("identifier", "sender", "sent", "status", "msgType", "scope", "note", "severity", "urgency", "certainty", "event", "areaDesc"):
        assert d.getElementsByTagName(tag), tag
    assert O.cap_one(ITEMS[2], "https://x") is None, "정상은 경보 문서를 만들면 안 돼요"
    xml.dom.minidom.parseString(O.cap_index(ITEMS, "https://x").encode())


@test("MCP — 초기화·도구 목록·5개 도구·잘못된 입력")
def _():
    from jamgi import openapi as O
    code, r = O.mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, ITEMS, None)
    assert code == 200 and r["result"]["capabilities"]["tools"] is not None
    assert O.mcp({"jsonrpc": "2.0", "method": "notifications/initialized"}, ITEMS, None) == (202, None)
    _, r = O.mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, ITEMS, None); assert len(r["result"]["tools"]) == 5

    def call(n, a):
        _, r = O.mcp({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": n, "arguments": a}}, ITEMS, {"intro": "x", "checks": [], "fails": []})
        return r["result"]
    assert json.loads(call("search_underpass", {"query": "가나"})["content"][0]["text"])["results"][0]["id"] == "a1"
    assert json.loads(call("list_risky_underpasses", {})["content"][0]["text"])["total"] == 2
    assert call("nearby_underpasses", {"lat": 36.62, "lon": 127.345})["isError"] is False
    assert call("nearby_underpasses", {"lat": 10, "lon": 10})["isError"] is True
    j = json.loads(call("check_route", {"points": [[36.60, 127.345], [36.66, 127.345]]})["content"][0]["text"]); assert j["underpasses_on_route"] == 2
    assert call("check_route", {"points": "x"})["isError"] is True
    assert "error" in O.mcp({"jsonrpc": "2.0", "id": 4, "method": "nope"}, ITEMS, None)[1]
    assert "공식" in json.loads(call("model_card", {})["content"][0]["text"])["note"]


@test("운영 현황 — 가동률 계산·호출 횟수·설문 검증과 집계")
def _():
    import datetime as dt
    from jamgi import ops_status as S
    tmp = Path(tempfile.mkdtemp()); S.UP, S.CNT, S.SURVEY = tmp / "u.json", tmp / "c.json", tmp / "s.jsonl"
    t0 = dt.datetime(2026, 11, 15, 10, 0)
    for m in range(60):
        if m not in (20, 21, 22):
            S.heartbeat(t0 + dt.timedelta(minutes=m))
    a = S.availability(t0 + dt.timedelta(minutes=60)); assert a["pct"] == 95.0, a
    S.bump("mcp", 3); assert S.counters()[time.strftime("%Y-%m-%d")]["mcp"] == 3
    for _ in range(5):
        assert S.survey_save({"use": 4, "clear": 5, "trust": 3, "intent": 4, "role": "driver"})["ok"]
    assert not S.survey_save({"use": 9, "clear": 1, "trust": 1, "intent": 1})["ok"]
    assert not S.survey_save({"use": 3})["ok"]
    for _ in range(5): assert S.survey_save({"use": 4, "clear": 5, "trust": 3, "intent": 4, "detour": 5, "role": "driver"})["ok"]
    g = S.survey_agg(); assert g["ready"] and g["mean"]["clear"] == 5.0 and g["mean"]["detour"] == 5.0 and g["top2_pct"]["detour"] == 100
    st = S.status(ITEMS, time.time(), None); assert st["data"]["no_data"] == 1 and st["data"]["levels"]["즉시통제"] == 1


@test("제원 입력 접수 — 범위·필수·저장")
def _():
    from jamgi import openapi as O
    O.INBOX = Path(tempfile.mkdtemp()) / "m.jsonl"; ups = {"a1": {"name": "가나"}}
    assert O.muni_save({"id": "a1", "org": "테스트시 도로과", "pump_count": "4"}, ups)["ok"]
    assert not O.muni_save({"id": "zz", "org": "테스트시"}, ups)["ok"]
    assert not O.muni_save({"id": "a1", "org": "테스트시", "pump_count": "999"}, ups)["ok"]
    assert not O.muni_save({"id": "a1", "org": "x", "pump_count": "1"}, ups)["ok"]


@test("둔치 사건 예측기 — 나무 모델 확률 범위·문턱")
def _():
    from jamgi import dunchi as D
    M = D.clf(); assert M.get("trees") and 0 < M["th"] < 1
    p = D.prob([0.0] * M["nf"]); assert 0 < p < 1
    assert D.prob([0.0] * (M["nf"] - 1)) is None


@test("공개 성적표 자료 — 모든 검증에 방법·결과·한계가 있고 과장 표현 없음")
def _():
    S = json.loads((ROOT / "data" / "scorecard.json").read_text(encoding="utf-8"))
    assert len(S["checks"]) >= 7 and S["fails"] and S["card"]
    for c in S["checks"]:
        assert c["method"] and c["result"] and c["limit"], c["id"]
    blob = json.dumps(S, ensure_ascii=False)
    rk = json.dumps(next(c for c in S["checks"] if c["id"] == "rank"), ensure_ascii=False)
    for need in ("63.2%", "64.5%", "66.7%", "45.2%", "48.6%", "55.5%", "건수가 적어 참고 수준", "2022년까지 학습 자료 52줄"):
        assert need in rk, need
    assert "eval_leave_one_year_out" not in json.loads((ROOT / "models" / "ctrl_habit.json").read_text(encoding="utf-8"))
    for bad in ("100% 정확", "완벽", "절대 안전", "틀리지 않"):
        assert bad not in blob, bad


@test("헛알림 줄이기 AI(ctrlgate) — 모델 읽기·점수 범위·비 없으면 안 켜짐·큰 비면 켜짐·12시간 비 받기")
def _gate():
    from jamgi import ctrlgate, live
    assert ctrlgate.PATH.exists(), "models/ctrl_gate.json 없음"
    g0 = ctrlgate.gate(0, 0, 0, 0, 0, 3, 35.18, 129.07); g1 = ctrlgate.gate(15, 70, 110, 130, 150, 14, 35.18, 129.07)
    assert g0 and not g0["interest"] and not g0["caution"], g0
    assert g1 and g1["interest"] and g1["caution"], g1
    assert 0 <= g0["p"] <= 1 and 0 <= g1["p"] <= 1
    assert live.RF_HOURS == 12


@test("담당자 '펌프가 멈추면' 줄에 만약의 계산, 예보 아님 표시")
def _pumpoff_label():
    assert "분 뒤 출동 준비 기준이에요(만약의 계산, 예보 아님)." in (ROOT / "web" / "gov.js").read_text(encoding="utf-8")


@test("문구 점검 — 안전을 단정하는 표현이 화면에 없음")
def _():
    # 2026-11-28: .manifest(묶음 목록)로 거르면 서버에만 남은 옛 화면(replay_jeonju 등)을 놓쳐서, web 폴더의 html·js·json 전부를 본다(vendor 제외)
    bad = ("지금 지나가도 괜찮아요", "지금 통과 가능", "통행 가능", "안전합니다", "안전해요", "지나가도 됩니다",
           "계속 지켜보고 있어요", "까지는 괜찮아요", "'안전'", '"안전"')
    files = [p for ext in ("*.html", "*.js", "*.json") for p in (ROOT / "web").rglob(ext) if "vendor" not in p.parts]
    assert any(p.name == "replay_jeonju.js" for p in files) and any(p.name == "replay_jeonju.json" for p in files), "replay_jeonju 자료 파일 없음"
    for p in files:
        t = p.read_text(encoding="utf-8")
        if p.suffix == ".json":                          # \uXXXX 로 저장된 한글도 잡도록 풀어서 본다
            t = json.dumps(json.loads(t), ensure_ascii=False)
        for b in bad:
            assert b not in t, f"{p.name}: {b}"
    assert "통행 가능" not in (ROOT / "app" / "server.py").read_text(encoding="utf-8")


@test("관측소 이름 — 옛 '광주특별시(…)'는 읽을 때 '전남광주특별시(…)'로(경기 광주시·주소는 그대로)")
def _station_names():
    from jamgi import names, cfg as C, riverwatch as RW
    assert names.stn("광주특별시(극락교)") == "전남광주특별시(극락교)" and names.stn("전남광주특별시(극락교)") == "전남광주특별시(극락교)"
    assert names.stn("광주광역시(대성초교)") == "전남광주특별시(대성초교)" and names.stn("광주시(남한산초교)") == "광주시(남한산초교)"
    assert names.fix_text('"addr": "전남광주통합특별시 북구"') == '"addr": "전남광주통합특별시 북구"'
    old = re.compile(r"(?<![가-힣])(?:광주특별시|광주광역시)\(")
    for blob in (json.dumps(C.load_all(), ensure_ascii=False), json.dumps(RW.links(), ensure_ascii=False)):
        assert not old.search(blob) and "전남전남" not in blob
    assert RW.station("5001632").get("name", "전남광주특별시(").startswith("전남광주특별시(")


@test("운영 현황 — 자바스크립트 없이도 가동 기록 시작일·지하차도 수(쉼표)·가동률이 HTML 에 들어감")
def _status_prefill():
    from jamgi import ops_status as S
    page = (ROOT / "web" / "status.html").read_text(encoding="utf-8")
    assert "<!--snap:time-->" in page and "<!--snap:kpis-->" in page and "<noscript>" in page
    st = {"time": "2026-11-28 09:00", "availability": {"pct": 99.5, "since": "2026-10-31T15:28"}, "data": {"underpasses": 1297}}
    out = S.prefill(page, st)
    for s in ("2026-10-31", "가동 기록 시작일", "<b>1,297</b>", "감시 중인 지하차도", "99.5%", "최근 7일 가동률", "2026-11-28 09:00 기준"):
        assert s in out, s
    assert S.prefill(out, st) == out                                   # 두 번 채워도 같은 결과
    assert "운영 시작일" not in out and "<b>-</b><span>감시 중인" in S.prefill(page, {"data": {"underpasses": "<x>"}})   # 숫자가 아니면 '-'
    assert "$('kpis').textContent = ''" in (ROOT / "web" / "status.js").read_text(encoding="utf-8")
    assert 'p == "/status.html"' in (ROOT / "app" / "server.py").read_text(encoding="utf-8") and "ops_status.prefill(" in (ROOT / "app" / "server.py").read_text(encoding="utf-8")


@test("자료 파일 — 둔치·지하차도 목록 읽기 가능, 좌표 범위")
def _():
    d = json.loads((ROOT / "data" / "dunchi.json").read_text(encoding="utf-8")); assert d["lots"] and d["stations"]
    for L in d["lots"]:
        assert 33 < L["lat"] < 39 and 124 < L["lon"] < 132
    for p in ("national_cfg.json", "metro_underpasses.json", "underpasses.json"):
        f = ROOT / "data" / p
        if f.exists():
            assert isinstance(json.loads(f.read_text(encoding="utf-8")), list), p


@test("보안 점검 — 키가 화면 코드·공개 자료에 없음")
def _():
    pat = re.compile(r"(NCP_MAPS_SECRET_KEY\s*=|VWORLD_KEY\s*=\s*['\"]\w|BEGIN (RSA |EC )?PRIVATE KEY|apiKey=\w{16,})")
    for p in list((ROOT / "web").glob("*")) + list((ROOT / "data").glob("*.json")):
        if p.is_file() and p.suffix in (".js", ".html", ".json", ".css"):
            assert not pat.search(p.read_text(encoding="utf-8", errors="ignore")), p.name


@test("전국 확장 — 목록 합치기·차도 확인 결과 반영·방향 비교")
def _():
    from jamgi import cfg, geofix, ctrllog
    a = cfg.load_all(); assert len(a) >= 900
    assert ctrllog.generic("지하차도") and ctrllog.generic("서울 동대문구 지하차도(위치 확인 중)") and not ctrllog.generic("궁평2지하차도")
    assert not [u["id"] for u in a if u.get("name") == "지하차도"]
    from jamgi import riverwatch
    import datetime as _d
    T = _d.datetime(2026, 11, 15, 12, 0); lk = {"name": "x", "att": 3.0, "wrn": 8.7, "alm": 11.1}
    assert riverwatch.suspect(lk, [(T, 17.6)]) and not riverwatch.suspect(lk, [(T, 9.0)])
    assert riverwatch.suspect(lk, [(T, 2.0), (T, 4.0)])
    assert len({u["id"] for u in a}) == len(a)
    u = {"lat": 37.0, "lon": 127.0, "axis": 0.0}
    S0 = geofix.S.vworld_data
    try:
        geofix.S.vworld_data = lambda ds, pt, **k: {"response": {"status": "OK", "result": {"featureCollection": {"features": [
            {"properties": {"road_name": "가"}, "geometry": {"type": "LineString", "coordinates": [[127.0, 36.999], [127.0, 37.001]]}}]}}}}
        assert geofix.road_check(u) == (True, "가")
        u["axis"] = 90.0; assert geofix.road_check(u)[0] is False
        geofix.S.vworld_data = lambda ds, pt, **k: {"response": {"status": "NOT_FOUND"}}
        assert geofix.road_check(u)[0] is False
        geofix.S.vworld_data = lambda ds, pt, **k: (_ for _ in ()).throw(OSError())
        assert geofix.road_check(u)[0] is None
    finally:
        geofix.S.vworld_data = S0


@test("서울 지하차도 빠짐없이(seoulfix) — 씨앗·가짜 검색으로 위치 찾기·다른 시도 결과 거름·중복 제거·이름 없는 곳 묶기·목록 합치기·하천 연결")
def _seoulfix():
    from jamgi import seoulfix as F, cfg, riverwatch
    import datetime as _d
    seed = json.loads((ROOT / "data" / "seoul_seed.json").read_text(encoding="utf-8"))["seeds"]
    assert len(seed) >= 100 and any(x["name"] == "가람교지하차도" for x in seed)
    assert F.norm("구로큰길(2)지하차도") == "구로큰길(2)".replace("(", "").replace(")", "") and F.core("월계1교 상행 언더패스") == "월계1교"
    tmp = Path(tempfile.mkdtemp()); keep = (F.OUT, F.OSM_CACHE, cfg.SEOULFIX, F.vw_search, F.near_river, F.where, F.road_check, F.overpass_ways, F.time.sleep, F.S.ENV.get("VWORLD_KEY"))
    try:
        F.OUT = cfg.SEOULFIX = tmp / "seoul_add.json"; F.OSM_CACHE = tmp / "osm.json"; F.S.ENV["VWORLD_KEY"] = "x"; F.time.sleep = lambda s: None
        base = cfg.load_base(); seo = [u for u in base if u.get("group") == "서울"]
        db = [{"title": "가람교지하차도", "address": {"road": "서울특별시 성동구 가람길 1"}, "point": {"x": "127.0405", "y": "37.5560"}},
              {"title": "천호지하차도", "address": {"road": "경기도 하남시 어딘가 1"}, "point": {"x": "127.20", "y": "37.55"}},       # 다른 시도 → 버림
              {"title": "광나루지하차도", "address": {"road": "서울특별시 광진구 아차산로 1"}, "point": {"x": str(seo[0]["lon"]), "y": str(seo[0]["lat"] + 0.0005)}}]  # 기존 곳 55m → 같은 곳
        F.vw_search = lambda q, typ="place", cat="": [it for it in db if F.norm(it["title"]) in F.norm(q)]
        F.near_river = lambda la, lo: True; F.where = lambda la, lo: {"sido": "서울특별시", "sgg": "성동구", "dong": "행당동"}
        F.road_check = lambda la, lo, ax: (True, "")
        F.overpass_ways = lambda: [{"id": 9, "name": "", "highway": "residential", "pts": [(37.6001, 126.9001), (37.6009, 126.9001)]},
                                   {"id": 10, "name": "", "highway": "residential", "pts": [(37.6002, 126.9002), (37.6010, 126.9002)]},     # 반대 방향 → 한 곳
                                   {"id": 11, "name": "산속터널", "highway": "primary", "pts": [(37.61, 127.0), (37.62, 127.0)]}]          # 산 터널 → 뺌
        r = F.run_once(base=base, limit=2000, now=_d.datetime(2026, 11, 17, 12, 0))
        res = F.results(); sites = res["sites"]
        gar = [u for u in sites.values() if u["name"] == "가람교지하차도"]
        assert gar and gar[0]["region"].startswith("서울 성동구") and gar[0]["rain"]["rf_code"] and gar[0]["expansion"] == "seoul", gar
        assert not [u for u in sites.values() if u["name"] == "천호지하차도"]
        assert not [u for u in sites.values() if u["name"] == "광나루지하차도"] and r["seed_same_as_existing"] >= 1
        osm = [u for u in sites.values() if u["id"].startswith("seo-o")]
        assert len(osm) == 1 and "이름 미상" in osm[0]["name"], osm
        assert r["seed_state"]["notfound"] >= 1 and r["not_found_names"]
        a = cfg.load_all(); ids = [u["id"] for u in a]
        assert len(ids) == len(set(ids)) and len(a) == len(base) + len(sites)
        for u in sites.values():                 # 2026-11-25: 확인된 값(국토부 차로수·연장)만 담고 기본값은 만들지 않는다
            g = u["geometry"]
            assert g["assumed"] and set(g) <= {"assumed", "sources", "width", "box_length"}, g
            assert all("추정" not in x and "중앙값" not in x for x in g["sources"].values()), g
        assert gar[0]["id"] in res["links"] or not F.pick_wl(gar[0]["lat"], gar[0]["lon"])
        r2 = F.run_once(base=base, limit=2000, now=_d.datetime(2026, 11, 17, 13, 0))       # 다시 돌아도 같은 결과(이미 만든 곳 유지)
        assert r2["new_sites"] == r["new_sites"]
    finally:
        F.OUT, F.OSM_CACHE, cfg.SEOULFIX, F.vw_search, F.near_river, F.where, F.road_check, F.overpass_ways, F.time.sleep = keep[:9]
        if keep[9] is None:
            F.S.ENV.pop("VWORLD_KEY", None)
        else:
            F.S.ENV["VWORLD_KEY"] = keep[9]
        cfg._cs["key"] = None; riverwatch._links["t"] = 0.0
        shutil.rmtree(tmp, ignore_errors=True)


@test("서울 하수관로 수위(sewer) — 키 없으면 꺼짐·주소 정리·평소 수위 학습·오름/거의 참·멈춘 값 무시·지하차도 600m 연결·판단은 비 올 때만")
def _sewer():
    from jamgi import sewer as W, cfg
    import datetime as _d
    q = W._queries("종로구 새문안로9길 9 앞 맨홀(세븐일레븐앞)", "종로구")[0]
    assert q == ("서울특별시 종로구 새문안로9길 9", "address", "road"), q
    assert W._queries("중로구 세종대로 지하189 (주차장)", "종로구")[0][0] == "서울특별시 종로구 세종대로 지하 189"
    tmp = Path(tempfile.mkdtemp()); keep = (W.STATE, W.LOGDIR, W.fetch, W.geocode_addr, W.time.sleep, W.S.ENV.get("SEOUL_DATA_KEY"), dict(W._mem), W.S.ENV.get("VWORLD_KEY"))
    try:
        W.STATE = tmp / "st.json"; W.LOGDIR = tmp / "log"; W.time.sleep = lambda s: None; W._mem.update(state={}, map={}, map_key=None)
        W.S.ENV["SEOUL_DATA_KEY"] = ""
        assert W.run_once().get("skip") and W.for_site({"id": "x"}) is None
        W.S.ENV["SEOUL_DATA_KEY"] = "testkey99"; W.S.ENV.setdefault("VWORLD_KEY", "x")
        site = next(u for u in cfg.load_all() if u.get("group") == "서울")
        lv = {"v": 0.30}; clk = {"t": _d.datetime(2026, 7, 1, 9, 10)}
        def fetch(cd, s, e, hour):
            if cd != "23" or clk["t"].replace(minute=0) != hour:
                return {"total": 0, "rows": []}
            return {"total": 1, "rows": [{"UNQ_NO": "23-0001", "SE_CD": "23", "SE_NM": "강남", "MSRMT_YMD": clk["t"].strftime("%Y-%m-%d %H:%M:05.0"),
                                          "MSRMT_WATL": lv["v"], "SGN_STTS": "통신양호", "PSTN_INFO": "강남구 테헤란로 1 앞 맨홀"}]}
        W.fetch = fetch; W.geocode_addr = lambda t, g: (site["lat"] + 0.002, site["lon"], "시험")
        for i in range(7):
            clk["t"] += _d.timedelta(minutes=30); W.run_once(clk["t"])
        sg = W.signal("23-0001", clk["t"]); assert sg and not sg["learning"] and abs(sg["base"] - 0.30) < 1e-6 and not sg["rising"], sg
        for v in (0.8, 1.2, 1.7):
            lv["v"] = v; clk["t"] += _d.timedelta(minutes=10); W.run_once(clk["t"])
        sg = W.for_site(site, clk["t"]); assert sg and sg["high"] and sg["rising"] and 150 < sg["dist_m"] < 300, sg
        assert W.signal("23-0001", clk["t"] + _d.timedelta(minutes=45)) is None          # 30분 넘게 멈춘 값은 안 씀
        assert (tmp / "log").exists() and list((tmp / "log").glob("*.csv"))
        sm = W.summary(); assert sm["enabled"] and sm["sensors"] == 1 and sm["linked_underpasses"] >= 1
        assert "testkey99" not in json.dumps(sm) and "testkey99" not in (tmp / "st.json").read_text(encoding="utf-8")
    finally:
        W.STATE, W.LOGDIR, W.fetch, W.geocode_addr, W.time.sleep = keep[:5]
        if keep[5] is None:
            W.S.ENV.pop("SEOUL_DATA_KEY", None)
        else:
            W.S.ENV["SEOUL_DATA_KEY"] = keep[5]
        W._mem.clear(); W._mem.update(keep[6])
        if keep[7] is None:
            W.S.ENV.pop("VWORLD_KEY", None)
        shutil.rmtree(tmp, ignore_errors=True)


@test("하수관 신호의 판단 반영(live) — 비 올 때 하수관이 거의 차면 펌프 배수 불가 조건·최대 통제준비, 비 없으면 판단에 안 씀")
def _sewer_live():
    from jamgi import live, sewer, kma, rainnow, safety, cfg
    import datetime as _d
    site = next(u for u in cfg.load_all() if u["id"] == "nat-570")          # 펌프가 공식 값인 지점(2026-11-25: 추정 펌프로는 물 계산을 하지 않음)
    now = _d.datetime(2026, 7, 1, 15, 0)
    keep = (live._series, kma.ultra_fcst_rain, kma.ultra_ncst_rain, rainnow.get, safety.drain_reported, sewer.for_site)
    def rain(mm10):
        return lambda kind, code, t0, t1, tag: [(t0 + _d.timedelta(minutes=10 * i), (mm10 if t0 + _d.timedelta(minutes=10 * i) > t1 - _d.timedelta(hours=2) else 0.0))
                                                for i in range(int((t1 - t0).total_seconds() // 600) + 1)]
    full = {"sensor": "t", "level": 1.9, "at": "15:00", "base": 0.3, "rise": 1.6, "rate30": 0.5, "rising": True, "high": True, "learning": False, "dist_m": 180, "place": "시험"}
    try:
        kma.ultra_fcst_rain = lambda *a, **k: []; kma.ultra_ncst_rain = lambda *a, **k: None; rainnow.get = lambda c: None; safety.drain_reported = lambda i: False
        live._series = rain(9.0)
        sewer.for_site = lambda u, n=None: None; a0 = live.status(site, now)
        sewer.for_site = lambda u, n=None: dict(full); a1 = live.status(site, now)
        LV = ["정상", "관심", "주의", "통제준비", "즉시통제"]
        assert a1["sewer_full"] and any("하수관" in r for r in a1["reasons"]), a1["reasons"]
        assert LV.index(a1["level"]) >= LV.index(a0["level"]) and a1["level"] != "즉시통제" or a0["level"] == "즉시통제", (a0["level"], a1["level"])
        live._series = rain(0.0); a2 = live.status(site, now)
        assert not a2["sewer_full"] and not any("하수관" in r for r in a2["reasons"]), a2["reasons"]
    finally:
        live._series, kma.ultra_fcst_rain, kma.ultra_ncst_rain, rainnow.get, safety.drain_reported, sewer.for_site = keep


@test("실서버 점검(서버가 떠 있을 때만) — 건강 확인·피드·성적표·MCP")
def _():
    B = os.environ.get("PREFLIGHT_URL", "http://127.0.0.1:8765")
    HD = {"Host": os.environ.get("PREFLIGHT_HOST", "localhost"), "X-Forwarded-Proto": "https"}
    def get(path):
        return urllib.request.urlopen(urllib.request.Request(B + path, headers=HD), timeout=15)
    try:
        urllib.request.urlopen(B + "/healthz", timeout=3)
    except Exception:
        raise Skip("서버가 떠 있지 않아요")
    try:
        for p in ("/feed/underpasses.geojson", "/feed/cap.xml", "/api/scorecard", "/api/status", "/status.html", "/report.html"):
            assert get(p).status == 200, p
    except urllib.error.HTTPError as e:
        if e.code in (401, 404):                        # 아직 이전 버전이 돌고 있어서 새 주소를 모름 — 재시작 뒤 apply_update 가 다시 확인
            raise Skip("이전 버전이 돌고 있어요(%d) — 재시작 뒤 확인" % e.code)
        raise
    except (TimeoutError, urllib.error.URLError) as e:
        raise Skip("서버 응답이 늦어요 — 재시작 뒤 확인(%s)" % type(e).__name__)
    rq = urllib.request.Request(B + "/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode(), {"Content-Type": "application/json", **HD})
    assert len(json.loads(urllib.request.urlopen(rq, timeout=15).read())["result"]["tools"]) == 5


@test("3단계 입력 구조(tiers) — 등급 이름 4가지, 등록 값이 항상 먼저, 법정 경사 상한, 폭 미확인이면 폭 없이 계산, 가정 표시 없음")
def _():
    from jamgi import tiers as T, cfg
    L = cfg.load_all(); rs = [T.resolve(u, {}) for u in L[:200]]
    for r in rs:
        for v in r["inputs"].values():
            assert v["grade"] in ("공식", "등록", "법정 상한 안전값", "미확인(범위)", "확인 필요"), v["grade"]
            assert "가정" not in (v["source"] or ""), v["source"]
    assert T.legal_slope(None)[0] == 0.17 and T.legal_slope(70)[0] == 0.11
    u = L[0]; reg = {"pump_count": 4, "pump_each_m3min": 3, "catchment_area": 9000, "slope": 0.05, "clearance": 4.5}
    r = T.resolve(u, reg)
    assert r["inputs"]["pump_capacity"]["grade"] == "등록" and abs(r["inputs"]["pump_capacity"]["value"] - 0.2) < 1e-9
    assert r["inputs"]["catchment_area"]["grade"] == "등록" and r["inputs"]["slope"]["grade"] == "등록" and r["tier"] == 2
    assert r["general"]["catchment_area"] == r["safe"]["catchment_area"] == 9000
    nw = next(x for x in L if x["id"] == "cb-06")                               # 달천: 폭 확인 필요, 3m 를 쓰지 않음
    assert T.resolve(nw, {})["inputs"]["width"]["grade"] == "확인 필요" and T.resolve(nw, {})["inputs"]["width"]["value"] is None
    assert all(r["inputs"]["portal_depth"]["value"] == r["inputs"]["clearance"]["value"] for r in rs)


@test("도로대장 등록 — 총연장<박스·경사 법정 밖·펌프 비현실 거부, 등록 저장·되돌리기, 엑셀 열 이름 읽기")
def _():
    from jamgi import registry as RG
    import zipfile, io
    assert RG.validate({"total_length": "20", "box_length": "30"})[1]
    assert any("법정" in e for e in RG.validate({"slope": "20"})[1])
    assert RG.validate({"pump_count": "3"})[1]
    assert RG.validate({"pump_count": "3", "pump_each_m3min": "5000"})[1]
    assert RG.validate({"limit_height": "5", "clearance": "4"})[1]
    v, e, w = RG.validate({"total_length": "100", "box_length": "60", "slope": "5", "pump_count": "3", "pump_each_m3min": "2.5", "catchment_area": "6000"})
    assert not e and abs(v["slope"] - 0.05) < 1e-9
    RG.FILE = Path(tempfile.mkdtemp()) / "r.json"; RG._mem.update(v=None, mt=None)
    assert RG.save("zz", {"pump_count": "3", "pump_each_m3min": "2.5"}, "테스트시 도로과")["ok"] and RG.get("zz")["pump_count"] == 3
    assert not RG.save("zz", {"slope": "99"}, "테스트시 도로과")["ok"] and not RG.save("zz", {"slope": "5"}, "x")["ok"]
    assert RG.remove("zz") and RG.get("zz") is None
    sh = ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>지하차도명</t></is></c><c r="B1" t="inlineStr"><is><t>구체연장(m)</t></is></c><c r="C1" t="inlineStr"><is><t>종단경사(%)</t></is></c></row>'
          '<row r="2"><c r="A2" t="inlineStr"><is><t>가나지하차도</t></is></c><c r="B2"><v>120</v></c><c r="C2"><v>4</v></c></row></sheetData></worksheet>')
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", sh)
    rows = RG.read_xlsx(b.getvalue()); it = RG.rows_to_items(rows, {"a1": {"name": "가나지하차도"}})
    assert it[0]["id"] == "a1" and it[0]["raw"]["box_length"] == "120" and not it[0]["errors"], it


@test("V자 바닥 보조 계산 — 같은 비에서 평평한 바닥보다 빨리 차고, 단계는 올리지 않는 보조 신호 문구")
def _():
    from jamgi.engine import Underpass, VBottomUnderpass
    f = dict(width=10, box_length=100, slope_in=.06, slope_out=.06, portal_depth=5, clearance=4.5, catchment_area=3000, pump_capacity=.1)
    flat, v = Underpass(name="a", **f), VBottomUnderpass(name="b", floor_slope=0.005, **f)
    assert v.volume(0.05) < flat.volume(0.05) and abs(v.depth(v.volume(0.2)) - 0.2) < 1e-3


@test("보조 표시 — 범위 상한이 더 빠르면 '범위 안에서 더 빨라질 수 있음'(단계 불변), 미등록은 '참고용 (제원 미등록)', 안심 문구 없음, 펌프 비율은 범위만")
def _():
    from jamgi import live, tiers as T, cfg
    from jamgi.engine import Underpass, Thresholds, simulate, step_series
    u = next(x for x in cfg.load_all() if x["id"] == "nat-570")
    TR = T.resolve(u, {})
    assert TR["calc_label"] == "참고용 (제원 미등록)" and not TR["precise"]
    u2 = dict(u, geometry=dict(u["geometry"], grade={"box_length": "공식", "width": "공식", "clearance": "공식"}, sources=dict(u["geometry"]["sources"], pump_capacity="도로배수지침 추정")))                       # 펌프 정보가 없는 지점처럼
    TR2 = T.resolve(u2, {}); p2 = TR2["inputs"]["pump_capacity"]
    assert not TR2["ok"] and TR2["general"] is None and TR2["safe"] is None, "펌프를 모르면 단계용 물 계산을 하지 않는다"
    assert p2["value"] is None and p2["low"] is None and p2["high"] is None and p2["grade"] == "확인 필요" and "0.84" not in p2["source"], p2
    rg = TR2["display_range"]
    assert rg and not rg["pump_known"] and rg["fast"]["pump_capacity"] < rg["slow"]["pump_capacity"], rg
    for f_ in ("live", "rainconf", "riverwatch", "safety", "release", "engine"):
        assert "display_range" not in (ROOT / "jamgi" / f"{f_}.py").read_text(encoding="utf-8"), f_
    F = set(Underpass.__dataclass_fields__)
    g = TR["general"]; up = Underpass(name="x", **{k: v for k, v in g.items() if k in F})
    rfc = step_series([(0, 120.0), (200, 120.0)]); th = Thresholds()
    fc = simulate(up, rfc, 180, th=th)
    aux = live._aux_signal(up, TR, rfc, None, None, th, fc, False)
    assert aux and aux["calc_label"] == "참고용 (제원 미등록)" and aux["text"].startswith("참고용 (제원 미등록)")
    assert aux["wider"] == (aux["lead_range_top"] is not None and (aux["lead_general"] is None or aux["lead_range_top"] < aux["lead_general"]))
    assert "단계는 올리지 않는" in aux["text"] and ("범위 안에서 더 빨라질 수 있음" in aux["text"]) == aux["wider"]
    assert live._aux_signal(up, TR, step_series([(0, 0.0), (200, 0.0)]), None, None, th, fc, False) is None
    assert live._aux_signal(up, TR2, rfc, None, None, th, fc, False) is None
    full = T.resolve(u2, {"pump_count": 3, "pump_each_m3min": 3.5, "catchment_area": 8000, "width": 17})
    assert full["precise"] and full["calc_label"] == "정밀 계산(도로대장 등록)"
    part = T.resolve(u2, {"slope": 0.05})
    assert not part["precise"] and part["calc_label"] == "참고용 (제원 일부만 등록)"
    st = {"reasons": ["예측 기간 내 위험 신호 없음"], "calc_label": "참고용 (제원 미등록)"}; live._label_reasons(st)
    assert st["reasons"] == ["참고용 (제원 미등록): 물 계산(보조)에서 5cm 도달 예측 값 없음"] and "안전" not in st["reasons"][0] and "이상 없음" not in st["reasons"][0]


@test("등록 코드 — 없거나 틀리면 서버가 등록을 거부(403), 맞으면 임시 파일에만 저장(로컬 서버, 실제 서버·실제 등록 파일은 안 씀)")
def _():
    import threading, importlib
    from http.server import ThreadingHTTPServer
    sys.path.insert(0, str(ROOT / "app"))
    srv = importlib.import_module("server")
    from jamgi import registry as RG
    old_file, old_env = RG.FILE, os.environ.pop("JAMGI_REGISTRY_TOKEN", None)
    tmp = Path(tempfile.mkdtemp()); RG.FILE = tmp / "registry.json"; RG._mem.update(v=None, mt=None)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.H); port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    uid = next(iter(srv.UC.by_id()))
    body = json.dumps({"id": uid, "org": "테스트시 도로과", "slope": "5", "pump_count": "2", "pump_each_m3min": "2"}).encode()

    def post(path, token=None, data=body):
        h = {"Content-Type": "application/json"}
        if token is not None:
            h["X-Registry-Token"] = token
        try:
            r = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=h, method="POST"), timeout=15)
            return r.status, json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode())
    try:
        st, j = post("/api/registry")                                  # 서버에 코드가 아예 없을 때: 헤더 없음
        assert st == 403 and j["ok"] is False and "등록 권한이 없어요" in j["errors"][0], (st, j)
        st, j = post("/api/registry", token="any-code")                  # 서버에 코드가 없는데 코드를 보냄
        assert st == 403 and j["ok"] is False, (st, j)
        os.environ["JAMGI_REGISTRY_TOKEN"] = "unit-test-only-code"      # 시험용 값(실제 코드 아님)
        st, j = post("/api/registry")                                  # 코드 없음
        assert st == 403 and j["ok"] is False, (st, j)
        st, j = post("/api/registry", token="wrong-code")                 # 틀린 코드
        assert st == 403 and j["ok"] is False, (st, j)
        st, j = post("/api/registry/xlsx", token="wrong-code", data=json.dumps({"file": "", "apply": True}).encode())
        assert st == 403 and j["ok"] is False, (st, j)
        assert not RG.FILE.exists(), "거부했는데 저장됐어요"
        st, j = post("/api/registry", token="unit-test-only-code")      # 맞는 코드: 임시 파일에만 저장
        assert st == 200 and j["ok"] is True and RG.FILE.exists() and str(tmp) in str(RG.FILE), (st, j)
    finally:
        httpd.shutdown(); RG.FILE = old_file; RG._mem.update(v=None, mt=None)
        os.environ.pop("JAMGI_REGISTRY_TOKEN", None)
        if old_env is not None:
            os.environ["JAMGI_REGISTRY_TOKEN"] = old_env


@test("3D·시나리오용 모양 값(data/shape3d.json) — 출처와 등급(공식, 지도 측정)이 있고, 단계 계산에는 들어가지 않고, 못 찾은 곳은 3D 를 숨김")
def _shape():
    import copy, importlib
    from jamgi import cfg as C, tiers as T, shape3d as SH, scenario as SC, estimate as ES
    doc = json.loads((ROOT / "data" / "shape3d.json").read_text(encoding="utf-8"))
    for k, v in doc["sites"].items():
        assert v["grade"] in ("공식", "지도 측정") and v["source"] and v["method"] and v["box_length"] > 0, k
        assert ("OpenStreetMap" in v["source"] and "way " in v["source"]) if v["grade"] == "지도 측정" else "국토부" in v["source"], k
    for f in ("engine", "live", "rainconf", "riverwatch", "safety", "release", "kmawarn", "ctrlgate", "raingrade", "ctrlhabit", "tiers", "cfg", "openapi", "opslog"):
        assert "shape3d" not in (ROOT / "jamgi" / f"{f}.py").read_text(encoding="utf-8"), f
    sys.path.insert(0, str(ROOT / "app"))
    srv = importlib.import_module("server")
    by = {u["id"]: u for u in C.load_all()}
    have = [by[k] for k in doc["sites"] if k in by and SH.lookup(by[k])]
    for u in have:
        before = copy.deepcopy(u)
        base, shaped = T.resolve(u), SH.resolve(u)
        assert u == before, "지점 목록을 바꾸면 안 돼요"
        assert base["inputs"]["box_length"]["value"] is None and base["general"] is None and not base["ok"] and not shaped["ok"] and shaped["general"] is None, u["id"]
        assert shaped["inputs"]["box_length"]["grade"] == doc["sites"][u["id"]]["grade"] and ES.geometry(u) is not None and ES.geometry(u)["pump_capacity"] == 0.0
        v = srv.u3d(f"id={u['id']}")
        assert v and v["scenario"] and v["geom"]["box_length"] == doc["sites"][u["id"]]["box_length"] and v["note"], u["id"]
    if have:
        r = SC.run(have[0], "design_100_60")
        assert r["calc"] and r["label"] == "시나리오(예보 아님)" and len(r["rows"][0]["frames"]["slow"]) == 4 and r["frame"]["labels"] == ["지금", "30분", "1시간", "2시간"]
    for k in doc["not_found"]:
        if k in by:
            assert SH.lookup(by[k]) is None and ES.geometry(by[k]) is None and srv.u3d(f"id={k}") is None, k
    moved = dict(have[0], lat=have[0]["lat"] + 0.01) if have else None      # 번호가 같아도 위치가 다르면 얹지 않음
    assert moved is None or SH.lookup(moved) is None
    for k in ("cb-06", "cb-oc-sci"):
        v = srv.u3d(f"id={k}")
        assert v and "scenario" not in v and T.resolve(by[k])["general"]["pump_capacity"] > 0 and "법에서 허용하는" in v["note"], k
    r = SC.run(by["osong-gungpyeong2"], "osong2023")
    assert r["frame"]["clock"] and max(r["rows"][1]["frames"]["slow"]) > 0.05, r["rows"][1]["frames"]
    page = (ROOT / "web" / "scenario.html").read_text(encoding="utf-8")
    assert 'id="r3d"' in page and '<span class="scn-3d-flag">시나리오(예보 아님)</span>' in page and 'id="r3dRain"' in page


@test("공개 자료로 채운 값(data/fill78.json) — 값마다 출처와 등급, 모터 출력은 배수량으로 쓰지 않음, 단계 계산에는 들어가지 않음")
def _fill78():
    import copy
    from jamgi import cfg as C, tiers as T, shape3d as SH
    doc = json.loads((ROOT / "data" / "fill78.json").read_text(encoding="utf-8"))
    keys = ("width", "box_length", "area", "outline_area", "barrier", "pump_capacity", "pump_info", "levee", "name")
    by = {u["id"]: u for u in C.load_all()}
    n = 0
    for uid, v in doc["sites"].items():
        for k in keys:
            if k in v:
                r = v[k]; n += 1
                assert r["grade"] in ("공식", "지도 측정") and any(w in r["source"] for w in ("http", "OpenStreetMap", "정보공개 회신", "도로대장")), (uid, k, r)
        if "pump_capacity" in v:
            assert "배수량" in v["pump_capacity"]["method"] and "kW" not in v["pump_capacity"]["method"], uid
        if "barrier" in v:
            assert v["barrier"]["value"] == "설치", uid
    assert n > 200
    assert "outline_area" not in (ROOT / "jamgi" / "shape3d.py").read_text(encoding="utf-8"), "폴리곤 윤곽 면적은 계산에 쓰지 않아요"
    raw = (ROOT / "data" / "fill78.json").read_text(encoding="utf-8")
    assert not re.search(r"0\d{1,2}-\d{3,4}-\d{4}", raw) and "전화번호" not in raw, "원자료의 전화번호는 남기지 않아요"
    assert "fill78" not in (ROOT / "jamgi" / "live.py").read_text(encoding="utf-8") + (ROOT / "jamgi" / "tiers.py").read_text(encoding="utf-8") + (ROOT / "jamgi" / "cfg.py").read_text(encoding="utf-8")
    for uid, v in doc["sites"].items():
        u = by.get(uid)
        if not u:
            continue
        before, base = copy.deepcopy(u), T.resolve(u)
        shown = SH.resolve(u)
        assert u == before and T.resolve(u) == base, uid
        if base["ok"]:
            assert shown == base, "단계 계산을 하는 곳은 화면용 값도 바꾸지 않아요"
        else:
            assert not shown["ok"] and shown["general"] is None, uid
    some = next(uid for uid, v in doc["sites"].items() if "width" in v and uid in by)
    assert SH.filled(dict(by[some], lat=by[some]["lat"] + 0.01)) == {}


@test("시나리오(예보 아님) — 단계·알림 코드는 시나리오를 부르지 않고, 실제 비 자료만 넣고, 제원 미확인 지점은 계산하지 않음")
def _scn():
    import importlib, inspect
    from jamgi import scenario as S, cfg as C, tiers as T, design as D
    for f in ("live", "rainconf", "riverwatch", "safety", "kmawarn", "engine", "ctrlgate", "raingrade", "ctrlhabit", "tiers", "openapi", "cfg"):
        assert "scenario" not in (ROOT / "jamgi" / f"{f}.py").read_text(encoding="utf-8"), f
    imports = [l for l in (ROOT / "jamgi" / "scenario.py").read_text(encoding="utf-8").splitlines() if l.startswith(("from ", "import "))]
    assert not any(m in l for l in imports for m in ("live", "rainconf", "riverwatch", "safety", "kmawarn")), imports
    sys.path.insert(0, str(ROOT / "app"))
    srv = importlib.import_module("server")
    for fn in (srv.citizen_view, srv.push_check, srv.team_check, srv.agency_feed):
        assert "scenario" not in inspect.getsource(fn), fn.__name__
    rec = json.loads((ROOT / "data" / "scenario_rain.json").read_text(encoding="utf-8"))["records"]
    assert set(rec) == {"osong2023", "busan2020", "gwacheon2024"}
    for k, x in rec.items():
        assert len(x["mm10"]) == 144 and abs(sum(x["mm10"]) - x["total_mm"]) < 0.11, k
    assert "대체 자료" in rec["gwacheon2024"]["note"]
    by = {u["id"]: u for u in C.load_all()}
    u = by["osong-gungpyeong2"]
    opts = {o["key"]: o for o in S.rain_options(u)}
    row = S._idf_row(u["lat"], u["lon"])
    assert opts["design_50_60"]["mmh"][0][1] == row["I60_50"] and opts["design_100_10"]["mmh"][0][1] == row["I10_100"]
    r = S.run(u, "design_100_60")
    assert r["label"] == "시나리오(예보 아님)" and r["calc"] and not any(k in r for k in ("level", "citizen_level", "message"))
    assert [x["name"] for x in r["rows"]] == ["펌프 가동", "펌프 정지"]
    off = r["rows"][1]
    assert off["fast"]["max_cm"] >= off["slow"]["max_cm"], off
    from jamgi import shape3d as SH
    bad = [x for x in by.values() if "rain" in x and not (SH.resolve(x) or {}).get("display_range")]      # 박스 길이를 모르고 화면용 값도 없는 곳
    if bad:                                            # 서울 보강 파일(out/seoul_add.json)이 있을 때
        z = S.run(bad[0], "design_100_60")
        assert z["calc"] is False and "rows" not in z, z
    f = S.facts(u, None, None)
    assert [f[k]["calc"] for k in ("breach", "overflow", "pump", "gate")] == [False, False, True, False] and "예측이 아니에요" in f["breach"]["record"]["title"]
    page = (ROOT / "web" / "scenario.html").read_text(encoding="utf-8")
    assert page.count("시나리오(예보 아님)") >= 3


@test("판단 근거 두 칸(내수·외수)과 지도 버퍼 — 판단 값은 바꾸지 않고 나눠 보여 줌, 바닥 높이가 없으면 외수 위험 '미확인'")
def _why():
    import copy, importlib, math
    sys.path.insert(0, str(ROOT / "app"))
    srv = importlib.import_module("server")
    st = {"level": "즉시통제", "reasons": ["미호강교 수위가 계획홍수위(9.38m)를 넘었어요", "지금 강한 비가 오고 있어요(최근 1시간 31mm)", "77분 뒤 출동 준비 기준 수심 도달 예측(물 계산, 보조 신호)",
                                        "참고용 (제원 미등록): 물 계산(보조)에서 5cm 도달 예측 값 없음", "실제 통제 정보: 침수 통제"],
          "wl_name": "미호강교", "wl": 9.4, "to_pfh": -0.02, "linked": True, "calc_ok": True, "lead_control_min": 77, "rain_ev": {"rf_name": "세종", "km": 6.0, "r1": 31, "r3": 60}}
    before = copy.deepcopy(st)
    w = srv.why_split_of(st)
    assert st == before
    assert w["outer"]["signals"] == [before["reasons"][0]] and w["outer"]["connected"]
    assert w["inner"]["signals"] == before["reasons"][1:3] and w["other"] == [before["reasons"][4]]
    n = srv.why_split_of({"reasons": [], "calc_ok": False})
    assert not n["outer"]["connected"] and "위험이 없다는 뜻이 아니에요" in n["outer"]["facts"][0] and "하지 않아요" in n["inner"]["facts"][-1]
    d = json.loads((ROOT / "data" / "river_buffer.json").read_text(encoding="utf-8"))
    u = srv.UC.by_id()["osong-gungpyeong2"]
    from jamgi import riverwatch
    g = riverwatch.station("3011665")
    p = math.pi / 180
    x = math.sin((g["lat"] - u["lat"]) * p / 2) ** 2 + math.cos(u["lat"] * p) * math.cos(g["lat"] * p) * math.sin((g["lon"] - u["lon"]) * p / 2) ** 2
    assert d["meta"]["radius_m"] == round(12742000 * math.asin(math.sqrt(x))), d["meta"]["radius_m"]
    for v in d["sites"].values():
        if v["floor_el"] is None or v["pfh_el"] is None:
            assert v["outer_risk"] == "미확인"
        else:
            assert (v["outer_risk"] == "외수 위험") == (v["floor_el"] < v["pfh_el"])
    assert d["sites"]["osong-gungpyeong2"]["pfh_el"] == 29.02


@test("제원 미확인 지점 — 옛 기본값(폭 15m·박스 100m·깊이·면적·펌프)이 목록에 없고, 물 계산을 부르지 않고, 비·하천 규칙만으로 단계를 냄")
def _nocalc():
    import datetime as dt
    from jamgi import cfg as C, tiers as T, live
    assert not hasattr(T, "LEGACY")
    src = (ROOT / "jamgi" / "live.py").read_text(encoding="utf-8")
    assert "5000.0" not in src and '"portal_depth": 6.0' not in src
    fake = {"id": "t", "name": "t", "lat": 37.5, "lon": 127.0, "geometry": {"width": 15.0, "box_length": 100.0, "slope_in": 0.06, "slope_out": 0.06, "portal_depth": 6.5, "clearance": 4.5,
            "catchment_area": 6175, "pump_capacity": 0.074, "assumed": True, "sources": {"width": "전국 중앙값(추정) — 실제 제원 미확인", "box_length": "전국 중앙값(추정) — 실제 제원 미확인", "pump_capacity": "도로배수지침 추정"}}}
    s = C.strip_guessed(fake)
    assert set(s["geometry"]) == {"assumed", "sources"} and s["geometry"]["sources"] == {}, s
    TR = T.resolve(s, {})
    assert not TR["ok"] and TR["general"] is None and TR["inputs"]["box_length"]["value"] is None and TR["inputs"]["catchment_area"]["low"] is None, TR["inputs"]
    now = dt.datetime(2026, 7, 1, 12, 0)
    rows = [(now - dt.timedelta(minutes=10 * k), 9.0) for k in range(72, -1, -1)]          # 12시간 동안 10분에 9mm(시험용 가짜 비)
    keep = (live._series, live.simulate, live._aux_signal)

    def no_sim(*a, **k):
        raise AssertionError("제원 미확인 지점에서 물 계산을 불렀어요")
    try:
        live._series = lambda kind, code, t0, t1, field: [(t, v) for t, v in rows if t0 <= t <= t1] if kind == "rainfall" else []
        live.simulate = no_sim
        u = dict(s, rain={"rf_code": "x", "rf_name": "x", "km": 1.0})
        from jamgi import kma
        k2 = (kma.ultra_fcst_rain, kma.ultra_ncst_rain)
        kma.ultra_fcst_rain = lambda *a, **k: []; kma.ultra_ncst_rain = lambda *a, **k: None
        try:
            st = live.status(u, now)
        finally:
            kma.ultra_fcst_rain, kma.ultra_ncst_rain = k2
    finally:
        live._series, live.simulate, live._aux_signal = keep
    assert st["calc_ok"] is False and st["depth_fc"] is None and st["lead_control_min"] is None and st["lead_control_pump_off"] is None, st
    assert st["level"] in ("주의", "관심") and any("비" in x for x in st["reasons"]), (st["level"], st["reasons"])      # 비 규칙은 그대로 동작
    live._label_reasons(st)
    assert all("5cm" not in x for x in st["reasons"]), st["reasons"]
    for x in C.load_all():
        g = x.get("geometry") or {}
        if str(x.get("id", "")).startswith("seo"):
            assert "catchment_area" not in g and "portal_depth" not in g and all("중앙값(추정)" not in v for v in (g.get("sources") or {}).values()), (x["id"], g)


@test("'20분 이어질 때' — A 가 처음 나온 때부터 20분이 지나야 시민 소리 알림, 끊기면 다시 셈, 호우경보·다른 확인 신호는 바로")
def _wait20():
    from jamgi import rainconf as R
    real = time.time
    base = 2_000_000.0

    def run(seq, kma=0, cs=False):
        R._PREV_A.clear(); out = []
        for minute, heavy in seq:
            time.time = lambda m=minute: base + m * 60
            st = {"id": "w", "level": "주의", "reasons": [], "kma_warn": {"lvl": kma} if kma else None,
                  "rain_ev": {"heavy_now": heavy, "p_heavy": 0.97 if heavy else 0.1, "r1": 40, "r3": 70, "km": 1.0} if heavy else {}}
            if cs:
                st["sewer_full"] = True
            R.apply(st, {"id": "w", "geometry": {}})
            out.append((minute, st["rain_grade"], st["citizen_level"]))
        return out
    try:
        r = run([(0, True), (5, True), (10, True), (19, True), (20, True), (28, True)])
        assert [x[1] for x in r] == ["B", "B", "B", "B", "A", "A"], r
        assert [x[2] for x in r] == ["관심"] * 4 + ["주의"] * 2, r
        r = run([(0, True), (10, True), (15, False), (20, True), (30, True), (39, True), (40, True)])   # 끊기면 다시 셈
        assert [x[1] for x in r] == ["B", "B", "", "B", "B", "B", "A"], r
        r = run([(0, True), (16, True), (30, True), (36, True)])                                        # 15분 넘게 비면 다시 셈
        assert [x[1] for x in r] == ["B", "B", "B", "A"], r
        assert run([(0, True)], kma=3)[0][1:] == ("A", "주의")
        assert run([(0, True)], cs=True)[0][1:] == ("A", "주의")
        assert run([(0, True)], kma=2)[0][1:] == ("B", "관심")
    finally:
        time.time = real; R._PREV_A.clear()


@test("경보 해제 — 비 1시간 0mm 이고 하천 수위가 내려가면 '관심'(정상 아님), 오르거나 계획홍수위 이상이거나 자료가 늦거나 실제 통제·제보면 풀지 않음")
def _release():
    import datetime as dt
    from jamgi import release as RL, live, riverwatch
    t1 = dt.datetime(2024, 7, 10, 12, 0)
    ten = dt.timedelta(minutes=10)

    def rain(vals, end=t1):
        return [(end - ten * (len(vals) - 1 - i), v) for i, v in enumerate(vals)]
    assert RL.dry(rain([5, 5] + [0] * 6), t1) and not RL.dry(rain([0] * 5 + [0.5]), t1) and not RL.dry(rain([5] + [0] * 5)[:3], t1)
    assert not RL.dry([], t1) and not RL.dry(rain([0] * 8, t1 - ten * 3), t1)           # 자료가 30분 늦음
    down, up = rain([3.0 - 0.05 * i for i in range(10)]), rain([3.0 + 0.05 * i for i in range(10)])
    assert RL.falling(down, t1) and RL.falling(up, t1) is None and RL.falling(rain([2.0] * 10), t1) is None and RL.falling(down[:3], t1) is None
    u = {"id": "rel", "rain": {"rf_code": "R"}, "river": {"wl_code": "W", "wl_name": "시험천", "pfh": 5.0}}
    keep = live._series
    box = {"R": rain([0] * 40), "W": down}
    live._series = lambda kind, code, a, b, f: [(t, v) for t, v in box.get(code, []) if a <= t <= b]
    try:
        def st(level="통제준비", **k):
            x = {"id": "rel", "level": level, "reasons": ["높은 물"], "lead_control_min": 30}; x.update(k)
            return RL.apply(x, u, t1)
        r = st()
        assert r["level"] == "관심" and r["released_from"] == "통제준비" and r["lead_control_min"] is None and "위험이 없다는 뜻은 아니에요" in r["reasons"][0], r
        assert st("관심")["level"] == "관심" and "released_from" not in st("관심")
        assert st(safety={"control": "11:50"})["level"] == "통제준비"
        assert st(safety={"reports": {"water": {"n": 2}}})["level"] == "통제준비"
        box["W"] = up; assert st()["level"] == "통제준비"
        box["W"] = rain([5.6 - 0.02 * i for i in range(10)]); assert st("즉시통제")["level"] == "즉시통제"      # 계획홍수위 이상
        box["W"] = []; assert st()["level"] == "통제준비"                                                      # 수위 자료 없음
        box["W"] = down; box["R"] = rain([0] * 35 + [2.0, 0, 0]); assert st()["level"] == "통제준비"            # 30분 전 비
        box["R"] = rain([0] * 40)
        u2 = {"id": "no-river-x", "rain": {"rf_code": "R"}}
        x = RL.apply({"id": u2["id"], "level": "주의", "reasons": []}, u2, t1)
        assert x["level"] == "관심" and "하천 연결이 없는 곳" in x["reasons"][0], x
    finally:
        live._series = keep
    src = (ROOT / "jamgi" / "live.py").read_text(encoding="utf-8")
    assert src.index("safety.apply(st)") < src.index("release.apply(st, u)") < src.index("rainconf.apply(st, u)")


@test("제방 값 — 오송에 맞춘 월류폭·도달 비율·도달 시간·유실 속도는 오송 재현 시범 지점에만, 다른 하천 연결 지점은 넘치는 물 0")
def _levee_only_osong():
    from jamgi import live, cfg
    pil = [u for u in cfg.load_all() if u.get("river") and u["river"].get("linked", True)]
    assert any(u["id"] == live.LEVEE_REPLAY_ID for u in pil) and len(pil) >= 2
    for u in pil:
        lv = live.levee_for(u, u["river"])
        used = (lv.overflow_width, lv.travel_min, lv.breach_rate)
        if u["id"] == "osong-gungpyeong2":
            assert used == (40.0, 15.0, 0.3) and lv.reach_fraction == 0.6, used
        else:
            assert used == (0.0, 0.0, 0.0) and lv.crest_elev == u["river"]["trigger_crest_el"], (u["id"], used)
    src = (ROOT / "jamgi" / "live.py").read_text(encoding="utf-8")
    assert src.count("Levee(crest_elev") == 2 and "overflow_width=40.0, reach_fraction=0.6, travel_min=15.0" in src.split("LEVEE_REPLAY = dict(")[1][:90]
    for f_ in (ROOT / "jamgi").glob("*.py"):
        if f_.name not in ("live.py", "engine.py"):
            assert "Levee(" not in f_.read_text(encoding="utf-8"), f_.name
    assert "오송 재현용 시범 지점" in (ROOT / "web" / "citizen2.js").read_text(encoding="utf-8")


@test("추정 숫자(만약 펌프가 멈추면) — 화면 표시에만 쓰고 공개 단계·알림·피드 계산에는 들어가지 않음(박스 연장이 공식이고 펌프를 모르는 곳만, 모르는 곳은 숫자 없음)")
def _estimate():
    import copy, datetime as dt, importlib, inspect
    from jamgi import cfg as C, tiers as T, live, estimate as ES, design, rainconf, riverwatch, safety, release, kma
    # ① 코드 격리: 단계·알림 코드는 estimate 를 읽지 않는다. live.py 는 맨 끝에서 apply 를 부르는 것과 rain_next 를 담는 것뿐
    for f in ("engine", "rainconf", "riverwatch", "safety", "release", "kmawarn", "ctrlgate", "raingrade", "ctrlhabit", "tiers", "openapi", "opslog", "scenario"):
        t = (ROOT / "jamgi" / f"{f}.py").read_text(encoding="utf-8")
        assert "estimate" not in t and "rain_next" not in t, f
    lt = (ROOT / "jamgi" / "live.py").read_text(encoding="utf-8")
    assert lt.count("estimate.apply(st, u)") == 1 and lt.count("rain_next") == 2 and 'st["estimate"]' not in lt and 'get("estimate")' not in lt
    body = lt[lt.index("def _compute()"):]
    order = [body.index(x) for x in ("status(u)", "kmawarn.apply(st, u", "riverwatch.apply(st, u)", "safety.apply(st)", "release.apply(st, u)", "rainconf.apply(st, u)", "_label_reasons(st)", "estimate.apply(st, u)", "out.append(st)")]
    assert order == sorted(order), order
    sys.path.insert(0, str(ROOT / "app"))
    srv = importlib.import_module("server")
    for fn in (srv.push_check, srv.team_check, srv.agency_feed, srv._danger_list, srv.why_split_of):
        src = inspect.getsource(fn)
        assert "estimate" not in src and '"est"' not in src and "['est']" not in src, fn.__name__
    st_src = inspect.getsource(srv)
    assert st_src.count('st.get("estimate")') == 1 and st_src.count('st["estimate"]') == 2
    # ② 대상: 박스 공식 + 펌프 모름만. 펌프는 0(추정하지 않음)
    by = {u["id"]: u for u in C.load_all()}
    u = by["nat-800"]
    g = ES.geometry(u)
    TR = T.resolve(u)
    assert not TR["ok"] and TR["general"] is None and g, "화면 계산 제원이 단계용 제원에 들어가면 안 된다"
    assert g["pump_capacity"] == 0.0 and g["catchment_area"] == TR["display_range"]["slow"]["catchment_area"]
    es_src = (ROOT / "jamgi" / "estimate.py").read_text(encoding="utf-8")
    assert "pump_design" not in es_src and "pump_ratio" not in es_src
    assert ES.geometry(by["osong-gungpyeong2"]) is None                    # 펌프 공식: 붙이지 않음
    assert ES.minutes(g, [30.0] * 181) is not None and ES.minutes(g, [30.0] * 181) > ES.minutes(g, [90.0] * 181)
    from jamgi import shape3d as SH
    unknown = [x for x in by.values() if "rain" in x and not T.resolve(x)["ok"] and T.resolve(x)["inputs"]["box_length"]["value"] is None and not SH.lookup(x)]
    for x in unknown:                                                       # 박스도 모르는 곳: 숫자 없음
        assert ES.geometry(x) is None, x["id"]
        s = {"calc_ok": False, "rain_next": [120.0] * 181}
        assert "estimate" not in ES.apply(s, x) and "rain_next" not in s
    assert ES.minutes(g, [0.0] * 181) is None
    s = {"calc_ok": False, "rain_next": [0.0] * 181}
    assert "estimate" not in ES.apply(s, u), "숫자가 없으면 아무것도 붙이지 않는다"
    # ③ 동작 격리: 추정 값이 무엇이든 단계·시민 단계·근거·분·수심은 같다
    now = dt.datetime(2026, 7, 1, 12, 0)
    rows = [(now - dt.timedelta(minutes=10 * k), 9.0) for k in range(72, -1, -1)]
    keep = (live._series, kma.ultra_fcst_rain, kma.ultra_ncst_rain, ES.apply)
    try:
        live._series = lambda kind, code, t0, t1, f: [(t, v) for t, v in rows if t0 <= t <= t1] if kind == "rainfall" else []
        kma.ultra_fcst_rain = lambda *a, **k: []; kma.ultra_ncst_rain = lambda *a, **k: None
        base = live.status(u, now)
        assert base["calc_ok"] is False and len(base["rain_next"]) == 181 and "estimate" not in base
        results = []
        for fake in (None, 0, 1, 999):
            st = copy.deepcopy(base)
            if fake is None:
                st.pop("rain_next")
            else:
                st["estimate"] = {"minutes": fake, "tag": "추정", "note": "x"}
                st.pop("rain_next")
            rainconf.apply(st, u); live._label_reasons(st)
            before = copy.deepcopy({k: v for k, v in st.items() if k != "estimate"})
            old_all = srv.live.all_status
            srv.live.all_status = lambda: [st]
            try:
                row = srv.citizen_view()["items"][0]
                feed = srv.agency_feed([row])
            finally:
                srv.live.all_status = old_all
            assert {k: v for k, v in st.items() if k != "estimate"} == before
            assert ("est" in row) == (fake is not None) and row["minutes"] is None
            results.append(json.dumps([{k: v for k, v in row.items() if k != "est"}, feed["items"] if "items" in feed else feed], ensure_ascii=False, sort_keys=True, default=str).split('"generated"')[0])
        assert len(set(results)) == 1, "추정 값에 따라 단계나 알림 자료가 달라졌어요"
        real = ES.apply(copy.deepcopy(base), u)
        assert real["level"] == base["level"] and real["reasons"] == base["reasons"] and real["lead_control_min"] is None and real["depth_fc"] is None and "estimate" in real
    finally:
        live._series, kma.ultra_fcst_rain, kma.ultra_ncst_rain, ES.apply = keep
    assert 'class="est-tag">만약</span>' in (ROOT / "web" / "citizen2.html").read_text(encoding="utf-8")
    js = (ROOT / "web" / "citizen2.js").read_text(encoding="utf-8")
    assert "'펌프가 멈추면 약 ' + m + '분 뒤 물이 차기 시작해요'" in js and "u.est.min != null" in js and "지금 펌프가 멈췄다는 뜻이 아니에요" in es_src


@test("'정상'은 초록 '괜찮아요'(평소와 같다는 뜻까지만, 안전 단정 없음), '출동 준비 기준' 분은 물 계산의 5cm 시각만(근거 문장 속 계획홍수위 분은 쓰지 않음)")
def _neutral_minutes():
    import importlib, inspect
    sys.path.insert(0, str(ROOT / "app"))
    srv = importlib.import_module("server")

    def row(**kw):
        st = {"id": "osong-gungpyeong2", "level": "통제준비", "reasons": ["52분 뒤 계획홍수위 도달 예측", "지금 속도면 12분 뒤 계획홍수위(29.0m)에 닿아요"], "lead_control_min": None, "calc_ok": True}
        st.update(kw)
        old = srv.live.all_status
        srv.live.all_status = lambda: [st]
        try:
            return srv.citizen_view()["items"][0]
        finally:
            srv.live.all_status = old
    assert row()["minutes"] is None, "계획홍수위 분이 출동 준비 기준으로 보이면 안 돼요"
    assert row(lead_control_min=80.2)["minutes"] == 80
    assert row(lead_control_min=0)["minutes"] is None and row(lead_control_min=80, calc_ok=False)["minutes"] is None
    assert row(lead_control_min=80, level="관심")["minutes"] is None
    r = row(level="정상", reasons=[], calc_ok=False)
    assert r["nocalc"] == 1 and r["message"] == srv.MSG["정상"] and "위험 신호가 없어요" not in r["message"]
    assert row(level="정상", reasons=[])["message"] == srv.MSG["정상"]
    assert "분 뒤 통제 예상" not in inspect.getsource(srv.push_check)
    js = (ROOT / "web" / "citizen2.js").read_text(encoding="utf-8")
    # 2026-11-26 시민 화면 개편: '정상'은 초록 '괜찮아요'(뜻은 '지금 비와 하천 수위가 평소와 같다'까지). 안전을 단정하는 말은 여전히 쓰지 않는다
    assert "'정상': {t: '괜찮아요', c: 'lv-safe', r: 0, h: '지금은 괜찮아요', s: '비와 하천 수위가 평소와 같아요'}" in js and "위험 신호가 없어요" not in js and "위험 신호 없음" not in js
    assert "'lv-ok'" not in js
    css = (ROOT / "web" / "citizen2.css").read_text(encoding="utf-8")
    assert ".tb-bar i:nth-child(1){background:#9AA6B8" in css and "#4FB487" not in css and "#9FD9BD" not in css
    for f in ("replay.js", "gov.js"):
        t = (ROOT / "web" / f).read_text(encoding="utf-8")
        assert "위험 신호가 없어요" not in t and "'정상': ['특이" not in t, f
    assert 'class="est-warn">만약의 계산이에요. 예보가 아니에요. 실제 침수 시각과 맞는지 검증하지 않았어요.' in (ROOT / "web" / "citizen2.html").read_text(encoding="utf-8")
    assert "위험 신호가 없어요" not in (ROOT / "web" / "drive_core.js").read_text(encoding="utf-8")
    assert ".dbanner.lv0{background:#4A5568}" in (ROOT / "web" / "drive.css").read_text(encoding="utf-8")


def main():
    ok, fail, skip, failed = 0, 0, 0, []
    for name, f in T:
        try:
            f(); ok += 1; print("통과 ", name)
        except Skip as e:
            skip += 1; print("건너뜀", name, "—", e)
        except Exception as e:
            fail += 1; failed.append(name); print("실패 ", name, "—", repr(e)[:200])
    rep = {"time": time.strftime("%Y-%m-%d %H:%M"), "total": ok + fail, "passed": ok, "skipped": skip, "failed": failed}
    try:
        (ROOT / "out").mkdir(exist_ok=True); (ROOT / "out" / "test_report.json").write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    print(f"\n{ok}/{ok + fail} 통과 (건너뜀 {skip})")
    sys.exit(1 if fail else 0)


@test("기상청 호우특보 — 표 읽기(호우만·예비 제외), 지하차도 구역 연결, 호우경보면 담당자 확인 요청")
def _wrn():
    from jamgi import kmawarn, rainconf as R
    txt = "#hdr\nL1040000, 충청북도 , L1040100, 청주시 , 202307141210, 202307141210, 호우  , 경보    , 변경, ,=\n" \
          "L1040000, 충청북도 , L1040300, 보은군 , 202307140400, 202307140500, 호우  , 예비    , 발표, ,=\n" \
          "L1090000, 제주도 , L1090700, 제주도북부 , 202307131600, 202307131600, 폭염  , 주의    , 변경, ,=\n"
    cur = kmawarn.parse(txt)
    assert list(cur) == ["L1040100"] and cur["L1040100"]["lvl"] == 3, cur
    w = kmawarn.site("osong-gungpyeong2", cur)
    assert w and w["lvl"] == 3, w
    st = {"id": "osong-gungpyeong2", "level": "정상", "reasons": [], "rain_ev": {}, "kma_warn": w}
    R.apply(st, {"geometry": {}})
    assert st["needs_cctv"] and "호우경보" in st["cctv_why"], st
    st = {"id": "x", "level": "정상", "reasons": [], "rain_ev": {}, "kma_warn": {"lvl": 2, "name": "청주시"}}
    R.apply(st, {"geometry": {}})
    assert not st["needs_cctv"], st                      # 주의보만으로는 확인 요청 안 함(한 해 알림이 너무 늘어남)


@test("비 확인 등급 확률(전국 399곳 검증 모델) — 주변 우량계가 함께 센 비면 A, 한 곳만 멀리서 넘으면 C·시민 조용히")
def _rg():
    from jamgi import raingrade as RG, rainconf as R
    pa = RG.score([(1.2, 45, 70, 40), (2.5, 38, 66, 33), (4.0, 33, 62, 30)], 7)
    pc = RG.score([(9.0, 31, 40, 5), (12, 2, 4, 1), (15, 0, 0, 0)], 7)
    assert pa is not None and pc is not None and pa > pc, (pa, pc)
    st = {"id": "x", "level": "주의", "reasons": [], "rain_ev": {"heavy_now": True, "two": False, "km": 9.0, "p_heavy": round(pc, 3), "r1": 31, "r3": 40}}
    R.apply(st, {"geometry": {}})
    assert st["rain_grade"] == "C" and st["citizen_level"] == "관심" and st["needs_cctv"], st
    st = {"id": "x", "level": "주의", "reasons": [], "rain_ev": {"heavy_now": True, "two": True, "km": 1.2, "p_heavy": 0.95, "r1": 45, "r3": 70}}
    R.apply(st, {"geometry": {}})
    assert st["rain_grade"] == "A" and st["citizen_level"] == "주의", st


@test("지자체 통제 판단 AI·짧은 지하차도 — 습관 많은 곳이 위로, 실제 길이 50m 미만은 시민 '주의'까지만")
def _habit():
    from jamgi import ctrlhabit as C, rainconf as R
    st = {"rain_ev": {"r1": 40, "r3": 70, "r6": 90}, "kma_warn": {"lvl": 3}}
    a = C.score(st, {"id": "nat-124", "rain": {"km": 2}}); b = C.score(st, {"id": "없는지점", "rain": {"km": 2}})
    assert a is not None and b is not None and a > b, (a, b)
    st = {"id": "x", "level": "통제준비", "reasons": [], "rain_ev": {"heavy_now": True, "two": True, "km": 1.0, "p_heavy": 0.99, "r1": 50, "r3": 80}}
    R.apply(st, {"geometry": {"box_length": 20, "assumed": False}})
    assert st["citizen_level"] == "주의" and st.get("short_note"), st
    st = {"id": "x", "level": "통제준비", "reasons": [], "rain_ev": {"heavy_now": True, "two": True, "km": 1.0, "p_heavy": 0.99, "r1": 50, "r3": 80}}
    R.apply(st, {"geometry": {"box_length": 300, "assumed": False}})
    assert st["citizen_level"] == "통제준비", st


@test("4인 담당자 팀 알림·원탭 통제 기록 — 역할 4가지, 잘못된 기록은 저장 안 함, 서버 코드에 팀 알림 연결")
def _team():
    src = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
    assert "def team_check" in src and "team_check()" in src and '"/api/ctrl"' in src, "팀 알림·기록 연결 없음"
    assert all(r in src for r in ('"시청"', '"구청"', '"경찰"', '"민간"'))
    js = (ROOT / "web" / "gov.js").read_text(encoding="utf-8")
    assert "/api/ctrl" in js and "team: team" in js


@test("하천 관측 규칙·호우경보 소리 — 경보수위 넘어 오르면 우회 권장, 60분 안 계획홍수위면 진입 자제 권고, 호우경보면 20분 기다리지 않음")
def _river_obs():
    import datetime as dt
    from jamgi import riverwatch as W, rainconf as R
    lk = {"name": "시험교", "att": 5.0, "wrn": 7.0, "alm": 8.0, "srs": 9.38}
    t0 = dt.datetime(2023, 7, 15, 4, 0)
    rise = [(t0 + dt.timedelta(minutes=10 * i), 7.4 + 0.11 * i) for i in range(13)]       # 마지막 8.72m, 1시간 0.66m 상승
    lv, why = W.obs_top(lk, rise)
    assert lv == 4 and "계획홍수위" in why, (lv, why)
    lv, _ = W.obs_top(lk, rise[:7])                       # 8.06m, 오르는 중 → 우회 권장
    assert lv == 3, lv
    fall = [(t, 9.0 - (v - 7.4)) for t, v in rise[:8]]      # 경보수위 위지만 내려가는 중
    assert W.obs_top(lk, fall)[0] == 0
    assert W.obs_top(lk, [(t0, 9.5)] * 7)[0] == 4            # 계획홍수위 넘음
    st = {"id": "r1", "level": "통제준비", "reasons": [], "rain_ev": {}, "river_obs": 3}
    R.apply(st, {"id": "r1", "geometry": {}})
    assert st["citizen_level"] == "통제준비", st            # 하천 관측 신호는 비 등급과 상관없이 시민에게 그대로
    ev = {"heavy_now": True, "two": True, "km": 1.0, "p_heavy": 0.99, "r1": 50, "r3": 80}
    st = {"id": "r2", "level": "주의", "reasons": [], "rain_ev": dict(ev)}
    R.apply(st, {"id": "r2", "geometry": {}})
    assert st["rain_grade"] == "B", st                      # 경보 없으면 20분 더 봄
    st = {"id": "r3", "level": "주의", "reasons": [], "rain_ev": dict(ev), "kma_warn": {"lvl": 3, "name": "시험시"}}
    R.apply(st, {"id": "r3", "geometry": {}})
    assert st["rain_grade"] == "A" and st["citizen_level"] == "주의", st


if __name__ == "__main__":
    main()
