"""골든타임 AI — 웹 서버 (표준 라이브러리만). 실행: python app/server.py

환경변수
  JAMGI_HOST         기본 127.0.0.1 (이 PC에서만 접속). 서버에서 열 때만 0.0.0.0
  JAMGI_PORT         기본 8765
  JAMGI_PUBLIC=1     공개 모드 — 시민 화면과 /api/citizen, /tiles 만 열고 나머지(내부 API·대시보드)는 막음
  JAMGI_ACCESS_CODE  설정하면 제한 공개: 주소 뒤에 ?k=코드 로 처음 들어온 브라우저만 사용(쿠키 발급)
  JAMGI_TRUST_PROXY=1  앞단 프록시(X-Forwarded-For/Proto)를 믿을 때만
  JAMGI_REQUIRE_HTTPS=1  공개 모드에서 https(X-Forwarded-Proto)가 아닌 요청은 거부 + HSTS 전송 (앞단 TLS 필수)
  JAMGI_ALLOWED_HOSTS  쉼표로 구분한 허용 호스트명. 설정하면 다른 Host 헤더는 거부
  (이용 집계) 날마다 사용자 수(같은 날 같은 기기는 1명)와 들어온 횟수만 숫자로 남긴다. 구분용 값은 서버 메모리에서 그날만 쓰고 파일에 쓰지 않는다
  JAMGI_ROUTE_PROVIDER  osrm_public(개발용, 내부 모드만) | tmap(TMAP_APP_KEY 필요 — 안전 길찾기도 네이버 키가 없으면 TMAP 으로)
  NCP_MAPS_ID_KEY / NCP_MAPS_SECRET_KEY  네이버 클라우드 Maps(Directions 5) 인증값 — 시민 '안전 길찾기'(/api/saferoute)에 필요. 서버 환경파일에만 둔다
  JAMGI_DIR_DAILY_CAP  하루 길찾기 API 호출 상한(기본 3000). 넘으면 그날은 길찾기를 멈춘다(크레딧 보호)
  JAMGI_VAPID_PEM / JAMGI_PUBLIC_URL  웹 푸시(앱을 닫아도 오는 알림) 서명 키 파일 경로 / 서비스 주소. 파일이 없으면 푸시는 꺼진다
키(API)는 keys.local.txt 또는 환경변수에서만 읽으며 어떤 응답에도 담지 않는다.
"""
import base64, datetime as dt, hashlib, hmac, json, math, os, re, sys, threading, time, traceback, urllib.error, urllib.request
from collections import defaultdict, deque
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scenarios"))
from jamgi.sources import ENV, mask  # noqa
from jamgi import live, report, cfg as UC  # noqa

HOST = os.environ.get("JAMGI_HOST", "127.0.0.1")
PORT = int(os.environ.get("JAMGI_PORT", "8765"))
PUBLIC = os.environ.get("JAMGI_PUBLIC", "0") == "1"
CODE = os.environ.get("JAMGI_ACCESS_CODE", "")
TRUST_PROXY = os.environ.get("JAMGI_TRUST_PROXY", "0") == "1"
REQUIRE_HTTPS = os.environ.get("JAMGI_REQUIRE_HTTPS", "0") == "1"
ALLOWED_HOSTS = {h.strip().lower() for h in os.environ.get("JAMGI_ALLOWED_HOSTS", "").split(",") if h.strip()}
ROUTE_PROVIDER = os.environ.get("JAMGI_ROUTE_PROVIDER", "osrm_public")
ALLOW_PUBLIC_OSRM = os.environ.get("JAMGI_ALLOW_PUBLIC_OSRM", "0") == "1"
COOKIE_VAL = hmac.new(CODE.encode(), b"jamgi-access", hashlib.sha256).hexdigest()[:40] if CODE else ""
PUBLIC_FILES = {"/scenario.html", "/scenario.js", "/scenario.css", "/status.css", "/survey.css", "/status.html", "/status.js", "/survey.html", "/survey.js", "/privacy.html", "/muni.html", "/muni.js", "/muni.css", "/registry.html", "/registry.js", "/registry.css", "/gov.html", "/gov.js", "/gov.css", "/report.html", "/report.js", "/report.css", "/drive.html", "/drive.js", "/drive.css", "/drive_core.js", "/dunchi.html", "/dunchi.js", "/citizen2.html", "/citizen2.js", "/citizen2.css", "/vendor/leaflet.js", "/vendor/leaflet.css", "/vendor/pretendard.woff2", "/manifest.webmanifest", "/sw.js", "/replay.html", "/replay.css", "/replay.js", "/replay.json", "/replay_jeonju.html", "/replay_jeonju.js", "/replay_jeonju.json",
                "/replay3d.js", "/replay3d.json", "/jg3d.js", "/replay_day.html", "/replay_day.js", "/replay_day.css", "/replay_days.json", "/vendor/three.min.js", "/vendor/OrbitControls.js",
                "/icon-192.png", "/icon-512.png", "/favicon.ico", "/hero_0.webp", "/hero_1.webp", "/hero_2.webp", "/hero_3.webp", "/hero_4.webp"}
PUBLIC_API = {"/api/why", "/api/buffer", "/api/scenario", "/api/citizen", "/api/dunchi", "/api/scorecard", "/api/status", "/api/muni/cur", "/api/inputs", "/api/ev", "/api/u3d", "/api/geocode", "/api/saferoute", "/api/push/key"}
OPEN_ASSETS = {"/manifest.webmanifest", "/icon-192.png", "/icon-512.png", "/favicon.ico"}
# 접속 코드와 상관없이 누구나 볼 수 있는 읽기 전용 화면·주소: 운영 현황, 공개 성적표, 개인정보처리방침, 설문, 표준 피드, MCP
OPEN_PATHS = {"/status.css", "/survey.css", "/status.html", "/status.js", "/report.html", "/report.js", "/report.css", "/survey.html", "/survey.js", "/privacy.html", "/citizen2.css",
              "/api/status", "/api/scorecard", "/api/survey", "/mcp", "/vendor/pretendard.woff2"}


def _is_open(p: str) -> bool:
    return p in OPEN_PATHS or p in OPEN_ASSETS or p.startswith("/feed/")
LOG = ROOT / "out" / "server_error.log"
_cache = {}


def log_error(text: str):
    try:
        LOG.parent.mkdir(exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%F %T ") + mask(text) + "\n")
    except Exception:
        pass


# --------------------------------------------------------------- 사용량 집계 (개인정보 없음: IP·위치·기기정보 원문을 저장하지 않는다)
USAGE = ROOT / "out" / "usage.json"
_ul = threading.Lock(); _day = {"date": "", "salt": b"", "seen": set()}


def _usage_load():
    try:
        return json.loads(USAGE.read_text(encoding="utf-8"))
    except Exception:
        return {}


APP_PAGES = {"/", "/citizen2.html", "/gov.html", "/drive.html", "/replay.html", "/replay_day.html", "/replay_jeonju.html", "/dunchi.html", "/muni.html"}
OWN_REF = re.compile(r"^https?://(?:localhost|127\.0\.0\.1)(?::\d+)?/", re.I)


def is_visit(path: str, headers) -> bool:
    """'들어온 횟수': 앱 화면을 밖에서 새로 연 것만(링크·주소창·홈 화면 아이콘·새로고침). 앱 안 이동, 서비스워커 미리 받기, 5분 자동 갱신은 빼요."""
    if path not in APP_PAGES:
        return False
    dest = headers.get("Sec-Fetch-Dest", "")
    if dest and dest not in ("document", "iframe"):
        return False
    ref = headers.get("Referer", "")
    return not (ref.endswith("/sw.js") or OWN_REF.match(ref))


def usage_note(kind: str, ip: str = "", ua: str = ""):
    """kind: visit(들어온 횟수) | open(자료 요청) | replay. 파일에는 날짜별 숫자만 저장한다.
    사용자 수: 같은 날 같은 기기(접속 주소+브라우저)는 1명. 구분값은 그날의 무작위 소금으로 해시해 메모리에만 두고, 날이 바뀌면 버린다."""
    day = time.strftime("%Y-%m-%d")
    with _ul:
        if _day["date"] != day:
            _day.update(date=day, salt=os.urandom(16), seen=set())
        u = _usage_load(); r = u.setdefault(day, {"opens": 0, "replay": 0, "visits": 0, "people": 0})
        r.pop("unique", None); r.pop("returning_devices", None)
        k = {"visit": "visits", "replay": "replay"}.get(kind, "opens")
        r[k] = r.get(k, 0) + 1
        if kind == "open" and ip:
            h = hashlib.sha256(_day["salt"] + (ip + "|" + ua[:200]).encode()).digest()[:12]
            if h not in _day["seen"]:
                _day["seen"].add(h); r["people"] = r.get("people", 0) + 1
        try:
            USAGE.parent.mkdir(exist_ok=True)
            USAGE.write_text(json.dumps(u, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass


# --------------------------------------------------------------- 시민용 요약 (좌표·이름·단계·남은 분·한 줄 이유만)
MSG = {"정상": "올라간 단계가 없어요. 위험이 없다는 뜻은 아니에요", "관심": "비와 하천 수위를 지켜보고 있어요", "주의": "물이 찰 수 있어요. 다른 길도 생각해 두세요",
       "통제준비": "다른 길로 우회하기를 권해요", "즉시통제": "들어가지 않기를 권해요. 다른 길을 이용하세요"}


def _area(u: dict) -> str:
    """시민 화면에 보일 동네 이름: '마포구 상암동' 처럼 시·군·구 이하만(앞의 시·도는 group 으로 따로)."""
    r = (u.get("region") or "").split()
    return " ".join(r[1:3]) if len(r) > 2 else " ".join(r[:2])


def _trust(u: dict):
    """신뢰 등급(A/B/C): 이 지점의 판단이 얼마나 근거 있는지. 강우관측소 거리·모델 적용 여부·하천수위 연결로만 정한다(과장 금지)."""
    rain = u.get("rain") or {}
    km = rain.get("km"); v4 = bool(rain.get("v4"))
    if u.get("needs_check"):
        return "C", "이름이 없는 지점이라 차도 여부를 확인하는 중이에요(제원 일부가 미확인(범위)이에요)"
    if u.get("expansion"):
        return "C", "전국 확장 지점이에요(제원 일부가 미확인(범위)이라 비 기준으로 판단해요)"
    if u.get("river") and u.get("replay"):
        return "A", "실제 침수 사례로 검증한 지점이에요"
    if km is None:
        return "C", "가까운 강우관측소 정보가 없어요"
    if v4 and km <= 2:
        return "A", "강우관측소가 %.1fkm로 가까워요" % km
    if (v4 and km <= 6) or km <= 3:
        return "B", "강우관측소가 %.1fkm 떨어져 있어요" % km
    return "C", "강우관측소가 %.1fkm로 멀어요" % km


def _extra(st: dict) -> dict:
    """시민 화면의 '지금 우리 동네' 숫자: 1시간 강수, 비구름 도착(예보 10분 간격 중 0.5mm 이상 첫 시각까지 분), 하천(연결된 곳만: 위험수위까지 남은 m)."""
    eta = None
    try:
        now = dt.datetime.fromisoformat(st["checked"])
        for r in st.get("rain_fcst") or []:
            if r["mm"] >= 0.5:
                h, m = map(int, r["t"].split(":"))
                t = now.replace(hour=h, minute=m, second=0, microsecond=0)
                if t < now - dt.timedelta(hours=1):
                    t += dt.timedelta(days=1)
                eta = max(0, int((t - now).total_seconds() // 60)); break
    except Exception:
        eta = None
    return {"rain1h": st.get("rain_1h"), "rain_eta": eta,
            "river": (st.get("wl_name") or "") if st.get("linked") and st.get("to_pfh") is not None else "",
            "river_gap": st.get("to_pfh") if st.get("linked") else None, "linked": bool(st.get("linked"))}


def _net(sf):
    """안전망 정보(공개해도 되는 것만): 실제 통제 정보 시각, 최근 1시간 제보 수(종류별 기기 수), 펌프가 멈추면 남는 분, 하천 감시."""
    if not sf:
        return None
    o = {}
    if sf.get("control"):
        o["control"] = sf["control"]
    if sf.get("reports"):
        o["rep"] = {k: v.get("n", 0) for k, v in sf["reports"].items()}
    if sf.get("pump_off_min") is not None:
        o["pump_off"] = int(sf["pump_off_min"])
    if sf.get("river"):
        o["river"] = sf["river"]
    return o or None


_PRI = {"m": None, "v": {}}


_DUTY = {"m": None, "v": {}}


def _duty() -> dict:
    p = ROOT / "data" / "site_duty.json"
    try:
        m = p.stat().st_mtime
        if _DUTY["m"] != m:
            _DUTY.update(m=m, v=json.loads(p.read_text(encoding="utf-8")))
    except Exception:
        pass
    return _DUTY["v"]


def agency_feed(items: list) -> dict:
    """기관용 피드(재난안전데이터 공유플랫폼 Open API 등록·지자체 상황실 연동용): 지하차도별 담당자 단계·확인 요청·차단시설 의무 대상(추정)·
    시군 안 먼저 갈 순서(지자체 통제 판단 AI)·펌프 정지 시 남은 분·호우특보. 개인정보 없음. 순서는 같은 시군 안에서만 의미가 있다."""
    RK = {"정상": 0, "관심": 1, "주의": 2, "통제준비": 3, "즉시통제": 4}
    by = {}
    for r in items:
        by.setdefault(" ".join((r.get("area") or "").split()[:2]), []).append(r)
    rank = {}
    for g, rows in by.items():
        rows = sorted(rows, key=lambda r: (-RK.get(r.get("ol") or r.get("level"), 0), -(r.get("ai") or 0)))
        for i, r in enumerate(rows):
            rank[r["id"]] = i + 1
    du = _duty()
    out = []
    for r in items:
        d = du.get(r["id"]) or {}
        out.append({"id": r["id"], "name": r["name"], "sgg": " ".join((r.get("area") or "").split()[:2]), "lat": r["lat"], "lon": r["lon"],
                    "level_staff": r.get("ol") or r.get("level"), "level_public": r.get("level"), "check_request": int(bool(r.get("cc"))), "check_why": r.get("ccw", ""),
                    "rank_in_sgg": rank.get(r["id"]), "kma_warning": r.get("kw", ""), "rain_grade": r.get("rg", ""),
                    "barrier_duty_est": d.get("duty"), "barrier_duty_why": d.get("why", []),
                    "pump_off_min": (r.get("net") or {}).get("pump_off"), "evidence": r.get("ev", "")})
    return {"name": "golden-time-ai-agency", "generated": time.strftime("%Y-%m-%dT%H:%M:%S+09:00"),
            "note": "기관 의사결정 지원용 참고 정보. 실제 통제는 담당자 현장 확인·기관 기준이 우선. 차단시설 의무 대상은 공개 자료로 추정한 값.",
            "fields": {"level_staff": "담당자용 계산 단계", "level_public": "시민에게 보이는 단계", "check_request": "담당자 확인 요청(1)", "rank_in_sgg": "같은 시군 안 먼저 갈 순서",
                       "barrier_duty_est": "진입차단시설·침수심 5cm 기준 의무 대상 추정(1)"},
            "items": out}


def _priority() -> dict:
    p = ROOT / "data" / "site_priority.json"
    try:
        m = p.stat().st_mtime
        if _PRI["m"] != m:
            _PRI.update(m=m, v=json.loads(p.read_text(encoding="utf-8")))
    except Exception:
        pass
    return _PRI["v"]


def citizen_view():
    ups = UC.by_id()                                         # 시범 지점 + 수도권 확장 지점
    rows = []
    for st in live.all_status():
        u = ups.get(st.get("id"))
        if not u:
            continue
        if st.get("error"):
            rows.append({"id": u["id"], "name": u["name"], "lat": round(u["lat"], 5), "lon": round(u["lon"], 5), "group": u.get("group", ""), "area": _area(u),
                         "level": "자료없음", "message": "지금은 판단 자료를 받지 못했어요. 현장 안내를 따르세요", "minutes": None, "reason": "", "obs": "", "trust": "C", "trust_note": "지금은 자료를 받지 못했어요"})
            continue
        clv = st.get("citizen_level") or st["level"]                     # 시민에게 보이는 단계(비 확인 등급 C 의 약한 근거는 '관심'까지만)
        capped = clv != st["level"]
        lead = st.get("lead_control_min")              # '출동 준비 기준 N분 뒤'는 물 계산의 5cm 시각 하나만 쓴다. 근거 문장 속 '계획홍수위 N분 뒤' 같은 값은 가져오지 않는다
        minutes = int(round(lead)) if lead is not None and lead > 0 and st.get("calc_ok") is not False and clv not in ("정상", "관심") else None
        reason = (st.get("reasons") or [""])[0].split(" — ")[0]      # 담당자용 문구(통제 인력 등)는 시민 화면에서 제외
        if capped:
            reason = "비가 오고 있어요. 이 지점은 담당자가 현장을 확인하고 있어요"
        extra = _extra(st)
        row = {"id": u["id"], "name": u["name"], "lat": round(u["lat"], 5), "lon": round(u["lon"], 5), "group": u.get("group", ""), "area": _area(u),
               "level": clv, "message": MSG.get(clv, "") if not capped else "비가 오고 있어요. 주의해서 운전하고, 현장 안내를 따르세요", "minutes": minutes,
               "reason": reason, "obs": st.get("obs_time", ""), "trust": _trust(u)[0], "trust_note": _trust(u)[1],
               "fc": st.get("depth_fc") if any((st.get("depth_fc") or {}).values()) else None, "sfc": st.get("stage_fc"),
               "net": _net(st.get("safety")), **extra}
        # 담당자 화면용(같은 응답에 같이 실음): 담당자 단계·비 확인 등급·CCTV 확인 요청·근거 한 줄
        if st.get("calc_ok") is False:
            row["nocalc"] = 1                          # 제원 미확인: 물 계산 안 함(화면에서 수심·3D 를 숨김)
        if st.get("estimate"):                         # 화면 표시 전용 추정(단계, 알림, 피드에는 쓰지 않음)
            row["est"] = {"min": st["estimate"]["minutes"], "note": st["estimate"]["note"]}
        if u["id"] == live.LEVEE_REPLAY_ID:
            row["lrp"] = 1                             # 오송 재현용 시범 지점(오송에 맞춘 제방 값을 쓰는 유일한 곳). 화면에 표시
        if capped:
            row["ol"] = st["level"]
        if st.get("rain_grade"):
            row["rg"] = st["rain_grade"]; row["rgw"] = st.get("rain_grade_why", "")
        if st.get("needs_cctv"):
            row["cc"] = 1; row["ccw"] = st.get("cctv_why", "")
        if st.get("evidence") and (st.get("needs_cctv") or st.get("level") not in ("정상",)):
            row["ev"] = st["evidence"][:200]
        if st.get("confirm_signals"):
            row["cs"] = st["confirm_signals"]
        dt_ = _duty().get(u["id"])                         # 차단시설 의무 대상(추정): 길이 1km↑·하천 500m 안·홍수위험지도 구역 안 (data/site_duty.json)
        if dt_:
            row["duty"] = dt_["duty"]
        pr = _priority().get(u["id"])                    # 담당자 순위용: 길이(100m 이상=중대시민재해 대상)·하천 옆·과거 통제 이력(data/site_priority.json)
        if pr:
            row["pri"] = pr
        if st.get("ctrl_ai") is not None:
            row["ai"] = st["ctrl_ai"]
        kw = st.get("kma_warn") or {}
        if kw.get("lvl"):
            row["kw"] = "호우경보" if kw["lvl"] >= 3 else "호우주의보"
        try:
            from jamgi import cctv as _cc
            ci = _cc.lookup(u["name"], u.get("group", ""))
            if ci:
                row["cam"] = {"n": ci.get("cctv"), "o": ci.get("office", "")}
        except Exception:
            pass
        rows.append(row)
    return {"generated": time.strftime("%Y-%m-%dT%H:%M:%S"), "items": rows,
            "notice": "참고용 정보입니다. 현장 차단시설·안내가 우선합니다."}


def scorecard():
    """공개 성적표: 미리 계산해 둔 검증 결과(data/scorecard.json) + 서버가 모은 실제 통제 기록과의 자동 비교(out/ctrl_log.json)."""
    try:
        base = json.loads((ROOT / "data" / "scorecard.json").read_text(encoding="utf-8"))
    except Exception:
        base = {"checks": [], "fails": [], "card": []}
    live = {"n": 0}
    try:
        log = json.loads((ROOT / "out" / "ctrl_log.json").read_text(encoding="utf-8"))
        log = [e for e in log if isinstance(e, dict) and e.get("start")
               and not (e.get("dist_km") == 0 and len(str(e.get("underpass") or "").replace("지하차도", "").strip()) < 2)]   # 이름 '지하차도'로 잘못 이어 붙은 기록 제외
        from jamgi import ctrllog as _cl
        other = [e for e in log if not _cl.is_flood(e.get("msg"))]                 # 공사·사고 등 물과 무관한 통제는 비교에서 뺀다
        log = [e for e in log if _cl.is_flood(e.get("msg"))]
        from jamgi import ctrllog
        leads, miss, dry, nolog = [], [], [], []
        for e in log:
            lm = e.get("lead_min")
            if isinstance(lm, (int, float)) and lm > 0:
                leads.append(lm); continue
            k = ctrllog.classify(e)                       # 그 시각 서버 기록이 없었나 / 비가 거의 없었나 / 비가 왔는데 놓쳤나
            (nolog if k == "nolog" else dry if k == "dry" else miss).append(e)
        leads.sort()
        row = lambda e: {"name": str(e.get("underpass", ""))[:40], "start": str(e.get("start", ""))[:16]}
        live = {"n": len(log), "comparable": len(leads) + len(miss), "caught": len(leads), "median": leads[len(leads) // 2] if leads else None,
                "first": min(str(e["start"]) for e in log)[:10] if log else None, "nolog": len(nolog), "dry": len(dry), "other": len(other),
                "misses": [row(e) for e in miss[-20:]], "dry_list": [row(e) for e in dry[-20:]]}
    except Exception:
        pass
    try:
        from jamgi import smslog
        live["sms"] = smslog.summary()
    except Exception:
        pass
    base["live"] = live
    return base


def u3d(query: str):
    """시민 화면 3D 용 제원(공개해도 되는 모양 값만): 폭·길이·경사·깊이·높이 + 하천 옆이면 제방·하상 표고."""
    uid = (parse_qs(query or "").get("id") or [""])[0]
    u = UC.by_id().get(uid)
    if not u:
        return None
    KEYS = ("width", "box_length", "slope_in", "slope_out", "portal_depth", "clearance")
    try:                                          # 제원이 확인되지 않은 지점은 계산용 3D 모양을 보내지 않는다(가정값 그림을 그리지 않음)
        from jamgi import tiers
        TR = tiers.resolve(u)
        if not TR["ok"]:
            # 2026-11-26 예외 하나: 박스 연장이 공식인 곳은 '만약 펌프가 멈추면' 화면용 계산(jamgi/estimate.py)과 같은 모양으로만 그린다.
            # 화면에 '만약의 계산, 예보 아님'이 함께 나오고, 물 높이는 0 또는 5cm 두 값만 그린다(시민 화면 noCalc3d).
            from jamgi import estimate, shape3d
            eg = estimate.geometry(u, TR)
            if eg is None:
                return None
            geom = {k: eg[k] for k in KEYS if eg.get(k) is not None}
            return {"id": uid, "geom": geom, "river": None, "assumed": True, "scenario": True, "note": shape3d.note(u, shape3d.resolve(u, TR))} if len(geom) == 6 else None
    except Exception:
        return None
    g = u.get("geometry") or {}
    calc = tiers.resolve(u)["general"]              # 저장 값에 없는 모양 값은 계산에 쓰는 값(법정 경사·건축한계 높이)으로 그린다
    geom = {k: g.get(k, calc.get(k)) for k in KEYS if g.get(k, calc.get(k)) is not None}
    shape_note = ""
    if len(geom) < 6:                               # 펌프는 알지만 모양 값이 빈 곳: 펌프를 모르는 곳의 '만약' 3D 와 같은 모양으로 그린다(물 높이는 단계 계산의 값)
        from jamgi import estimate, shape3d
        eg = estimate.shape_only(u)
        geom = {k: eg[k] for k in KEYS if eg and eg.get(k) is not None}
        if len(geom) < 6:
            return None
        shape_note = "그림의 모양은 공식 박스 길이와 법에서 허용하는 가장 가파른 경사로 그렸어요. " + shape3d.note(u, tiers.resolve(u))
    rv = u.get("river") or {}
    river = None
    if rv.get("linked") is not False and rv.get("trigger_crest_el") is not None:
        river = {"crest": rv.get("trigger_crest_el"), "bed": rv.get("gdt"), "name": (rv.get("wl_name") or "").split("(")[-1].rstrip(")")}
    return {"id": uid, "geom": geom, "river": river, "assumed": bool(g.get("assumed", True)), "note": shape_note}


# --------------------------------------------------------------- 익명 이용 통계 (시험 사용자 모집용)
# 날짜별 '횟수'만 저장. 검색어 원문·좌표·IP 는 받지도 저장하지도 않는다. 이벤트 이름·지하차도 id·지역 이름은 허용 목록으로만 받는다.
EVENTS = {"rd_on", "rd_off", "fb_useful", "fb_easy", "fb_trust", "fb_meh", "fb_sad", "push_on", "open", "v_home", "v_map", "v_bell", "v_info", "detail", "search", "locate", "notify", "fav", "share",
          "replay_osong", "replay_jeonju", "map_pick", "optout", "d3_0", "d3_10", "d3_30", "d3_60", "d3_120", "v_route", "rt_go", "rt_safe", "rt_detour", "rt_none",
          "rt_from_detail", "rt_from_warn", "notify_nudge", "trust_link", "rep_water", "rep_drain", "rep_closed", "rep_ok", "replay_day", "replay_day_play", "drive", "report", "muni", "dunchi", "survey", "status"}
EV_FILE = ROOT / "out" / "events.json"


def ev_note(query: str):
    q = parse_qs(query or "")
    e = (q.get("e") or [""])[0]
    if e not in EVENTS:
        return {"ok": False}
    day = time.strftime("%Y-%m-%d")
    ups = UC.by_id()
    with _ul:
        try:
            d = json.loads(EV_FILE.read_text(encoding="utf-8"))
        except Exception:
            d = {}
        r = d.setdefault(day, {"ev": {}, "detail": {}, "search": {"hit": 0, "miss": 0, "groups": {}}})
        r["ev"][e] = r["ev"].get(e, 0) + 1
        if e in ("detail", "map_pick"):
            uid = (q.get("u") or [""])[0]
            if uid in ups:
                r["detail"][uid] = r["detail"].get(uid, 0) + 1
        if e == "search":
            if (q.get("r") or ["0"])[0] == "1":
                r["search"]["hit"] += 1
                g = (q.get("g") or [""])[0]
                g = g if g and any(u.get("group", "") == g for u in ups.values()) else "기타"
                r["search"]["groups"][g] = r["search"]["groups"].get(g, 0) + 1
            else:
                r["search"]["miss"] += 1
        try:
            EV_FILE.parent.mkdir(exist_ok=True)
            EV_FILE.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    return {"ok": True}


# --------------------------------------------------------------- 의견(이용 안내의 '이 앱 어땠나요?') — 선택한 항목 횟수 + (아쉬운 점에 한해) 짧은 글
FB_FILE = ROOT / "out" / "feedback.json"
FB_OPTS = {"fb_useful", "fb_easy", "fb_trust", "fb_meh", "fb_sad", "fb_note"}


def fb_save(body: dict):
    o = str(body.get("o", "")) if isinstance(body, dict) else ""
    if o not in FB_OPTS:
        return {"ok": False}
    t = body.get("t")
    if t is None:                                    # 항목 선택 → 횟수만 센다
        return ev_note("e=" + o)
    if o not in ("fb_meh", "fb_sad", "fb_note") or not isinstance(t, str):
        return {"ok": False}
    t = re.sub(r"[\x00-\x1f\x7f]+", " ", t).strip()[:200]
    if not t:
        return {"ok": False}
    with _ul:                                        # 글은 날짜·항목·내용만 저장(IP·기기 정보 없음)
        try:
            d = json.loads(FB_FILE.read_text(encoding="utf-8"))
        except Exception:
            d = []
        d.append({"d": time.strftime("%Y-%m-%d"), "o": o, "t": t})
        try:
            FB_FILE.parent.mkdir(exist_ok=True)
            FB_FILE.write_text(json.dumps(d[-500:], ensure_ascii=False), encoding="utf-8")
        except Exception:
            return {"ok": False}
    return {"ok": True}


# --------------------------------------------------------------- 시민 제보(안전망): 물이 고였어요 · 배수가 안 돼요 · 현장 통제 중 · 괜찮아요
_rep_reset = {"t": 0.0}


def report_save(body: dict, ip: str):
    """jamgi/safety.py 에 맡긴다. 저장하는 것은 지하차도 id·종류·시각·하루짜리 해시뿐(IP·위치 원문 없음). 판단에 바로 반영되도록 캐시를 비운다."""
    from jamgi import safety
    if not isinstance(body, dict):
        return {"ok": False}
    r = safety.add_report(str(body.get("id", ""))[:40], str(body.get("k", "")), str(body.get("dev", "")), ip, UC.by_id())
    if r.get("ok") and not r.get("dup"):
        ev_note("e=rep_" + str(body.get("k")))
        try:
            if time.time() - _rep_reset["t"] > 60:      # 다음 요청 때 제보를 반영해 다시 계산(1분에 한 번까지)
                _rep_reset["t"] = time.time(); live._cache["t"] = 0
        except Exception:
            pass
    return r


# --------------------------------------------------------------- 지도 타일 프록시 (브이월드 키는 서버에만)
TILE_RE = re.compile(r"^/tiles/(\d{1,2})/(\d{1,6})/(\d{1,6})\.png$")
RADAR_RE = re.compile(r"^/radar/(index\.json|r_\d{12}\.png)$")     # 비구름 그림(jamgi/radarmap.py 가 out/radar 에 만듦)
TILE_DIR = ROOT / "cache" / "tiles"


def tile(z: int, y: int, x: int):
    if not (5 <= z <= 19) or y >= 2 ** z or x >= 2 ** z:
        return None
    f = TILE_DIR / str(z) / str(y) / f"{x}.png"
    if f.exists() and time.time() - f.stat().st_mtime < 7 * 86400:
        return f.read_bytes()
    key = ENV.get("VWORLD_KEY", "")
    if not key:
        return None
    try:
        req = urllib.request.Request(f"https://api.vworld.kr/req/wmts/1.0.0/{key}/Base/{z}/{y}/{x}.png",
                                     headers={"User-Agent": "jamgi/0.1"})
        data = urllib.request.urlopen(req, timeout=8).read()
    except Exception as e:
        log_error(f"tile fail {z}/{y}/{x} {type(e).__name__}: {e}")
        return None
    if not data.startswith(b"\x89PNG"):
        return None
    f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(data)
    return data


# --------------------------------------------------------------- 장소 검색·경로 (서버 경유: 브라우저→제3자 직접 전송 없음, 검색어는 기록하지 않음)
import urllib.parse
_geo_cache = {}
KR = (33.0, 39.0, 124.0, 132.0)   # 위도 최소·최대, 경도 최소·최대


def _vworld_search(q: str, typ: str, cat: str = ""):
    key = ENV.get("VWORLD_KEY", "")
    if not key:
        raise RuntimeError("VWORLD_KEY 없음")
    params = {"service": "search", "request": "search", "version": "2.0", "crs": "EPSG:4326", "size": "6", "page": "1",
              "query": q, "type": typ, "format": "json", "errorformat": "json", "key": key, "domain": "http://localhost"}
    if cat:
        params["category"] = cat
    url = "https://api.vworld.kr/req/search?" + urllib.parse.urlencode(params)
    d = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "jamgi/0.1"}), timeout=8).read().decode("utf-8"))
    return ((d.get("response") or {}).get("result") or {}).get("items") or []


def geocode(q: str):
    q = q.strip()[:60]
    if len(q) < 2:
        return []
    if q in _geo_cache:
        return _geo_cache[q]
    out = []
    try:
        for typ, cat in (("place", ""), ("address", "road"), ("address", "parcel")):
            for it in _vworld_search(q, typ, cat):
                pt = it.get("point") or {}
                try:
                    lat, lon = float(pt["y"]), float(pt["x"])
                except Exception:
                    continue
                if not (KR[0] < lat < KR[1] and KR[2] < lon < KR[3]):
                    continue
                ad = it.get("address") or {}
                out.append({"name": it.get("title") or q, "sub": ad.get("road") or ad.get("parcel") or "", "lat": lat, "lon": lon})
            if out:
                break
    except Exception as e:
        log_error(f"geocode fail {type(e).__name__}")        # 검색어는 기록하지 않는다
        return []
    if len(_geo_cache) > 500:
        _geo_cache.clear()
    _geo_cache[q] = out[:6]
    return _geo_cache[q]


def _pt(v: str):
    lon, lat = (float(x) for x in v.split(","))
    if not (KR[0] < lat < KR[1] and KR[2] < lon < KR[3]):
        raise ValueError("범위 밖")
    return lon, lat


def route(frm: str, to: str):
    (a, b), (c, d) = _pt(frm), _pt(to)
    if ROUTE_PROVIDER == "tmap":
        r = _tmap_dir((a, b), (c, d))
        return {"code": "Ok", "routes": [{"geometry": {"type": "LineString", "coordinates": r["path"]}, "distance": r["distance"], "duration": r["duration"]}]}
    if PUBLIC and not ALLOW_PUBLIC_OSRM:
        raise RuntimeError("공개 모드에서는 OSRM 공개 서버를 쓰지 않는다")
    url = f"https://router.project-osrm.org/route/v1/driving/{a:.6f},{b:.6f};{c:.6f},{d:.6f}?overview=full&geometries=geojson&alternatives=2&steps=false"
    js = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "jamgi/0.1"}), timeout=12).read().decode("utf-8"))
    return {"code": js.get("code"), "routes": [{"geometry": r["geometry"], "distance": r["distance"], "duration": r["duration"]} for r in js.get("routes", [])]}


# --------------------------------------------------------------- 안전 길찾기 (네이버 클라우드 Directions 5 + 위험 지하차도 피하기)
# 출발·도착 좌표는 요청을 처리하는 동안만 쓰고 저장·기록하지 않는다. 인증값은 서버 환경에만 있고 응답·로그에 나가지 않는다.
NCP_DIR = ("https://maps.apigw.ntruss.com/map-direction/v1/driving", "https://naveropenapi.apigw.ntruss.com/map-direction/v1/driving")
DIR_DAILY_CAP = int(os.environ.get("JAMGI_DIR_DAILY_CAP", "3000"))
_dir_n = {"day": "", "n": 0}
_sr_cache = {}


class RouteErr(Exception):
    pass


TMAP_URL = "https://apis.openapi.sk.com/tmap/routes?version=1&format=json"


def _tmap_dir(a, b, option="trafast", via=None):
    """TMAP 자동차 경로(SK open API, 민관협력 플랫폼 서비스 API) — a, b = (lon, lat). 키 TMAP_APP_KEY 가 서버 환경에 있을 때만.
    반환 모양은 _ncp_dir 과 같다: {path:[[lon,lat]…], distance(m), duration(초)}. 좌표는 요청 동안만 쓰고 저장하지 않는다."""
    key = ENV.get("TMAP_APP_KEY", "")
    if not key:
        raise RouteErr("nokey")
    day = time.strftime("%Y-%m-%d")
    with _hl:
        if _dir_n["day"] != day:
            _dir_n.update(day=day, n=0)
        if _dir_n["n"] >= DIR_DAILY_CAP:
            raise RouteErr("cap")
        _dir_n["n"] += 1
    body = {"startX": f"{a[0]:.6f}", "startY": f"{a[1]:.6f}", "endX": f"{b[0]:.6f}", "endY": f"{b[1]:.6f}", "reqCoordType": "WGS84GEO", "resCoordType": "WGS84GEO",
            "searchOption": {"trafast": "0", "traoptimal": "0", "tracomfort": "1", "traavoidtoll": "2"}.get(option, "0")}
    if via:
        body["passList"] = "_".join(f"{x:.6f},{y:.6f}" for x, y in via[:5])
    try:
        req = urllib.request.Request(TMAP_URL, data=json.dumps(body).encode(), method="POST", headers={"appKey": key, "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "jamgi/0.1"})
        js = json.loads(urllib.request.urlopen(req, timeout=10).read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        log_error(f"tmap dir fail http{e.code}"); raise RouteErr(f"http{e.code}")
    except Exception as e:
        log_error(f"tmap dir fail {type(e).__name__}"); raise RouteErr(type(e).__name__)
    path, dist, dur = [], None, None
    for f in js.get("features") or []:
        g, p = f.get("geometry") or {}, f.get("properties") or {}
        if dist is None and p.get("totalDistance") is not None:
            dist, dur = float(p["totalDistance"]), float(p.get("totalTime", 0))
        if g.get("type") == "LineString":
            for c in g.get("coordinates") or []:
                if not path or path[-1] != c:
                    path.append([float(c[0]), float(c[1])])
    if len(path) < 2 or dist is None:
        log_error("tmap dir fail parse"); raise RouteErr("parse")
    return {"path": path, "distance": dist, "duration": dur}


def _ncp_dir(a, b, option, via=None):
    if ROUTE_PROVIDER == "tmap" or (not ENV.get("NCP_MAPS_ID_KEY") and ENV.get("TMAP_APP_KEY")):
        return _tmap_dir(a, b, option, via)
    """a, b = (lon, lat). 네이버 Directions 5 한 번 호출 → {path:[[lon,lat]…], distance(m), duration(초)}"""
    kid, ks = ENV.get("NCP_MAPS_ID_KEY", ""), ENV.get("NCP_MAPS_SECRET_KEY", "")
    if not kid or not ks:
        raise RouteErr("nokey")
    day = time.strftime("%Y-%m-%d")
    with _hl:
        if _dir_n["day"] != day:
            _dir_n.update(day=day, n=0)
        if _dir_n["n"] >= DIR_DAILY_CAP:
            raise RouteErr("cap")
        _dir_n["n"] += 1
    q = {"start": f"{a[0]:.6f},{a[1]:.6f}", "goal": f"{b[0]:.6f},{b[1]:.6f}", "option": option}
    if via:
        q["waypoints"] = "|".join(f"{x:.6f},{y:.6f}" for x, y in via[:5])
    qs = urllib.parse.urlencode(q, safe=",")
    last = "fail"
    for base in NCP_DIR:
        try:
            req = urllib.request.Request(base + "?" + qs, headers={"x-ncp-apigw-api-key-id": kid, "x-ncp-apigw-api-key": ks, "User-Agent": "jamgi/0.1"})
            js = json.loads(urllib.request.urlopen(req, timeout=10).read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = f"http{e.code}"
            if e.code in (404, 410):          # 주소 체계가 바뀐 경우를 대비해 옛 주소도 한 번 시도
                continue
            break
        except Exception as e:
            last = type(e).__name__
            continue
        if js.get("code") != 0:
            last = f"code{js.get('code')}"
            break
        try:
            r = js["route"][option][0]
            return {"path": r["path"], "distance": r["summary"]["distance"], "duration": r["summary"]["duration"] / 1000.0}
        except Exception:
            last = "parse"
            break
    log_error("ncp dir fail " + last)
    raise RouteErr(last)


def _mxy(p, ref):
    """ref 기준 평면 좌표(m). 가까운 거리용 근사."""
    return (p[0] - ref[0]) * 111320.0 * math.cos(math.radians(ref[1])), (p[1] - ref[1]) * 110540.0


def _seg_m(p, a, b):
    ax, ay = _mxy(a, p); bx, by = _mxy(b, p)
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L))
    return math.hypot(ax + t * dx, ay + t * dy)


def _near_path(path, p):
    """경로(lon,lat 목록)가 점 p 에 가장 가까운 거리(m)와 그 위치 번호."""
    best, bi = 1e12, 0
    # 한 번에 큰 영역을 다 계산하지 않도록 위경도 범위로 먼저 거른다 (0.002° ≈ 200m)
    for i in range(len(path) - 1):
        a, b = path[i], path[i + 1]
        if min(a[0], b[0]) - 0.002 > p[0] or max(a[0], b[0]) + 0.002 < p[0] or min(a[1], b[1]) - 0.002 > p[1] or max(a[1], b[1]) + 0.002 < p[1]:
            continue
        d = _seg_m(p, a, b)
        if d < best:
            best, bi = d, i
    return best, bi


def _danger_list():
    """지금 위험하거나(주의 이상) 1시간 안에 5cm 이상 물이 찰 것으로 예상되는 지하차도."""
    out = []
    for r in citizen_view()["items"]:
        lv = r.get("level")
        fc = r.get("fc") or {}
        bad = lv in ("주의", "통제준비", "즉시통제")
        soon = False
        for k in ("0", "10", "30", "60"):
            try:
                if float(fc.get(k) or 0) >= 0.05:
                    soon = True
            except Exception:
                pass
        if bad or soon:
            out.append({"id": r["id"], "name": r["name"], "lon": r["lon"], "lat": r["lat"], "level": lv, "soon": bool(soon and not bad)})
    return out


LINES_FILE = ROOT / "data" / "national_lines.json"      # 지하차도별 실제 도로 선(브이월드 교통링크) — 위를 지나가는 길과 지하차도 안을 달리는 길을 구분하는 데 쓴다
_ln = {"grid": None, "sites": None}


def _load_lines():
    if _ln["grid"] is not None:
        return
    grid, sites = {}, []
    try:
        sites = json.loads(LINES_FILE.read_text(encoding="utf-8")).get("sites", [])
    except Exception:
        sites = []
    for idx, st in enumerate(sites):
        grid.setdefault((int(st["lat"] * 100), int(st["lon"] * 100)), []).append(idx)
    _ln.update(grid=grid, sites=sites)


def _lines_for(lat, lon):
    """이 지하차도 좌표 250m 안에서 가장 가까운 도로 선 묶음(없으면 None)."""
    _load_lines()
    best, bd = None, 250.0
    ci, cj = int(lat * 100), int(lon * 100)
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            for idx in _ln["grid"].get((ci + di, cj + dj), []):
                st = _ln["sites"][idx]
                d = math.hypot(*_mxy((st["lon"], st["lat"]), (lon, lat)))
                if d < bd:
                    bd, best = d, st
    return best


def _bearing(a, b):
    x, y = _mxy(b, a)
    return math.degrees(math.atan2(y, x))


def _overlap(path, lines, buf=20.0, ang=30.0):
    """경로가 지하차도 도로 선과 '나란히' 달린 길이(m)와 처음 겹친 위치 번호. 가로지르는 길(고가·교차로)은 방향이 달라 세지 않는다."""
    segs = []
    for ln in lines:
        for k in range(len(ln) - 1):
            segs.append((ln[k], ln[k + 1], _bearing(ln[k], ln[k + 1])))
    if not segs:
        return 0.0, None
    xs = [p[0] for a, b, _ in segs for p in (a, b)]; ys = [p[1] for a, b, _ in segs for p in (a, b)]
    x0, x1, y0, y1 = min(xs) - 0.0006, max(xs) + 0.0006, min(ys) - 0.0006, max(ys) + 0.0006
    tot, first = 0.0, None
    for i in range(len(path) - 1):
        p, q = path[i], path[i + 1]
        if max(p[0], q[0]) < x0 or min(p[0], q[0]) > x1 or max(p[1], q[1]) < y0 or min(p[1], q[1]) > y1:
            continue
        dx, dy = _mxy(q, p)
        sl = math.hypot(dx, dy)
        if sl < 0.5:
            continue
        rb = math.degrees(math.atan2(dy, dx))
        n = max(1, int(sl // 10))
        for k in range(n):                                       # 10m 간격으로 찍어 보며 센다
            t = (k + 0.5) / n
            pt = (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)
            for a, b, lb in segs:
                if _seg_m(pt, a, b) > buf:
                    continue
                dif = abs(rb - lb) % 180.0
                if min(dif, 180.0 - dif) <= ang:
                    tot += sl / n
                    first = i if first is None else first
                    break
    return tot, first


def _route_hits(path, danger):
    """경로가 '지나는'(안으로 달리는) 위험 지하차도(경로 순서대로). 도로 선 자료가 있으면 나란히 달린 길이로, 없으면 위치 40m 이내로 판단."""
    found = []
    for d in danger:
        site = _lines_for(d["lat"], d["lon"])
        idx = None
        if site and site.get("lines"):
            tot, idx = _overlap(path, site["lines"])
            thr = max(30.0, min(0.3 * float(site.get("len") or 100), 100.0))
            ok = tot >= thr
        else:
            m, idx = _near_path(path, (d["lon"], d["lat"]))
            ok = m <= 40.0
        if ok:
            found.append((idx or 0, {"id": d["id"], "name": d["name"], "level": d["level"], "soon": d["soon"], "lon": d["lon"], "lat": d["lat"], "_i": idx or 0}))
    found.sort(key=lambda x: x[0])
    return [h for _, h in found]


def _slim(path, n=450):
    if len(path) <= n:
        return [[round(p[1], 5), round(p[0], 5)] for p in path]
    step = len(path) / float(n - 1)
    out = [path[int(i * step)] for i in range(n - 1)] + [path[-1]]
    return [[round(p[1], 5), round(p[0], 5)] for p in out]


def _detour(a, b, fastest, danger):
    """가장 빠른 길이 지나는 첫 위험 지하차도 옆으로 경유지를 옮겨 가며(좌·우 1.5km, 3km) 피해 가는 길을 찾는다. 최대 4번 호출."""
    h = fastest["hits"][0]
    path = fastest["path"]
    i = h["_i"]
    p0, p1 = path[max(0, i - 6)], path[min(len(path) - 1, i + 7)]
    dx, dy = _mxy(p1, p0)
    L = math.hypot(dx, dy) or 1.0
    px, py = -dy / L, dx / L                          # 진행 방향에 수직인 단위벡터(m)
    best = None
    for off in (1500, -1500, 3000, -3000):
        wx = h["lon"] + (px * off) / (111320.0 * math.cos(math.radians(h["lat"])))
        wy = h["lat"] + (py * off) / 110540.0
        try:
            r = _ncp_dir(a, b, "trafast", via=[(wx, wy)])
        except RouteErr as e:
            if str(e) in ("nokey", "cap"):
                raise
            continue
        r["hits"] = _route_hits(r["path"], danger)
        if not r["hits"] and (best is None or r["duration"] < best["duration"]):
            best = r
            break
    return best


def safe_route(frm: str, to: str):
    a, b = _pt(frm), _pt(to)
    if math.hypot(*_mxy(b, a)) < 300:
        return {"code": "TooNear"}
    danger = _danger_list()
    key = (round(a[0], 4), round(a[1], 4), round(b[0], 4), round(b[1], 4), tuple(sorted(d["id"] for d in danger)), int(time.time() // 300))
    if key in _sr_cache:
        return _sr_cache[key]
    cands = []
    first = _ncp_dir(a, b, "trafast")
    first["hits"] = _route_hits(first["path"], danger)
    cands.append(first)
    if first["hits"]:                                    # 가장 빠른 길이 위험 지하차도를 지나면 다른 경로 옵션도 본다
        for opt in ("tracomfort", "traoptimal"):
            try:
                r = _ncp_dir(a, b, opt)
            except RouteErr as e:
                if str(e) in ("nokey", "cap"):
                    raise
                continue
            r["hits"] = _route_hits(r["path"], danger)
            cands.append(r)
    fastest = min(cands, key=lambda r: r["duration"])
    safe = [r for r in cands if not r["hits"]]
    best = min(safe, key=lambda r: r["duration"]) if safe else None
    via = False
    if best is None:
        best = _detour(a, b, fastest, danger)
        via = best is not None

    def pack(r, kind):
        return {"kind": kind, "path": _slim(r["path"]), "distance": int(r["distance"]), "duration": int(r["duration"]),
                "hits": [{k: v for k, v in h.items() if k != "_i"} for h in r["hits"]]}
    routes = []
    if best is not None and best is fastest:
        routes.append(pack(best, "safe"))
    else:
        routes.append(pack(fastest, "fast"))
        if best is not None:
            s = pack(best, "safe"); s["via"] = via
            routes.append(s)
    out = {"code": "OK", "danger_n": len(danger), "safe_found": best is not None, "routes": routes}
    if len(_sr_cache) > 300:
        _sr_cache.clear()
    _sr_cache[key] = out
    return out


# --------------------------------------------------------------- 웹 푸시 알림 (앱을 닫아도 오는 알림)
# 저장하는 것: 브라우저가 준 푸시 주소·암호키와 '지켜보는 지하차도 id' 목록뿐. 이름·위치·IP는 받지도 저장하지도 않는다.
PUSH_PEM = os.environ.get("JAMGI_VAPID_PEM", "")
PUSH_URL = os.environ.get("JAMGI_PUBLIC_URL", "http://localhost:8765")
PUSH_SUBS = ROOT / "out" / "push_subs.json"
PUSH_STATE = ROOT / "out" / "push_state.json"
PUSH_COOLDOWN = 3 * 3600   # 같은 지하차도·같은(또는 낮은) 단계는 3시간 안에 다시 보내지 않음(같은 비에 반복 알림 줄이기). 단계가 더 오르면 바로 보냄
PUSH_HOSTS = ("fcm.googleapis.com", ".push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")   # 이 주소로만 보낸다(서버가 엉뚱한 곳으로 요청하지 않게)
RANK = {"정상": 0, "관심": 1, "주의": 2, "통제준비": 3, "즉시통제": 4}
PUSH_TAG = {"관심": "지켜보기", "주의": "우회 고려", "통제준비": "우회 권장", "즉시통제": "진입 자제 권고"}
_pl = threading.Lock()
_pk = {"v": None}


def _jload(p):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _jsave(p, d):
    try:
        p.parent.mkdir(exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    except Exception:
        log_error("push save fail")


def push_key():
    """브라우저가 구독할 때 쓰는 공개 키(서명 키 파일에서 계산). 서명 키 파일이 없거나 읽을 수 없으면 None → 푸시 꺼짐."""
    if _pk["v"] is not None:
        return _pk["v"] or None
    v = ""
    try:
        if PUSH_PEM and Path(PUSH_PEM).exists():
            from cryptography.hazmat.primitives import serialization
            k = serialization.load_pem_private_key(Path(PUSH_PEM).read_bytes(), None)
            raw = k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
            v = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    except Exception as e:
        log_error(f"push key fail {type(e).__name__}")
    _pk["v"] = v
    return v or None


def _host_ok(ep: str) -> bool:
    try:
        u = urlparse(ep)
        h = (u.hostname or "").lower()
    except Exception:
        return False
    return u.scheme == "https" and len(ep) <= 700 and any(h == x.lstrip(".") or (x.startswith(".") and h.endswith(x)) for x in PUSH_HOSTS)


def push_sub(body: dict, unsub: bool = False):
    sub = body.get("sub") if isinstance(body, dict) else None
    if not isinstance(sub, dict) or not push_key():
        return {"ok": False}
    ep = str(sub.get("endpoint", ""))
    if not _host_ok(ep):
        return {"ok": False}
    sid = hashlib.sha256(ep.encode()).hexdigest()[:24]
    with _pl:
        d = _jload(PUSH_SUBS)
        if unsub:
            d.pop(sid, None)
        else:
            keys = sub.get("keys") if isinstance(sub.get("keys"), dict) else {}
            p256, auth = str(keys.get("p256dh", "")), str(keys.get("auth", ""))
            if not (re.fullmatch(r"[A-Za-z0-9_\-]{60,100}", p256) and re.fullmatch(r"[A-Za-z0-9_\-]{16,30}", auth)):
                return {"ok": False}
            ups = UC.by_id()
            ids = [i for i in (body.get("ids") or []) if isinstance(i, str) and i in ups][:40]
            if len(d) >= 5000 and sid not in d:
                return {"ok": False}
            rec = {"ep": ep, "p": p256, "a": auth, "ids": ids, "t": int(time.time())}
            tm = body.get("team") if isinstance(body.get("team"), dict) else None        # 지자체 4인 담당자(시청·구청·경찰·민간) — 시군 단위 확인 요청 알림
            if tm:
                sg, role = str(tm.get("sgg", ""))[:30].strip(), str(tm.get("role", ""))
                if sg in _sgg_set() and role in TEAM_ROLES:
                    rec["team"] = {"sgg": sg, "role": role}
            d[sid] = rec
        _jsave(PUSH_SUBS, d)
    return {"ok": True}


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _b64d(t: str) -> bytes:
    return base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))


_vk = {"k": None}


def _vapid_key():
    if _vk["k"] is None:
        from cryptography.hazmat.primitives import serialization
        _vk["k"] = serialization.load_pem_private_key(Path(PUSH_PEM).read_bytes(), None)
    return _vk["k"]


def push_encrypt(sub: dict, data: bytes) -> bytes:
    """RFC 8291 (aes128gcm) 암호화: 알림 내용은 받는 브라우저만 풀 수 있다."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    ua_pub = _b64d(sub["p"]); auth = _b64d(sub["a"])
    sk = ec.generate_private_key(ec.SECP256R1())
    as_pub = sk.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    shared = sk.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub))
    salt = os.urandom(16)
    ikm = HKDF(hashes.SHA256(), 32, auth, b"WebPush: info\x00" + ua_pub + as_pub).derive(shared)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\x00").derive(ikm)
    ct = AESGCM(cek).encrypt(nonce, data + b"\x02", None)
    return salt + (4096).to_bytes(4, "big") + bytes([len(as_pub)]) + as_pub + ct


def push_vapid(endpoint: str) -> str:
    """VAPID(RFC 8292) 서명: 이 서버가 보낸 알림이라는 증명."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    u = urlparse(endpoint)
    head = _b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claim = _b64u(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": PUSH_URL}, separators=(",", ":")).encode())
    r, s_ = decode_dss_signature(_vapid_key().sign(f"{head}.{claim}".encode(), ec.ECDSA(hashes.SHA256())))
    sig = r.to_bytes(32, "big") + s_.to_bytes(32, "big")
    return f"vapid t={head}.{claim}.{_b64u(sig)}, k={push_key()}"


def _push_send(sub: dict, payload: dict):
    """푸시 1건 전송. 구독이 사라졌으면(404/410) False."""
    try:
        body = push_encrypt(sub, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        req = urllib.request.Request(sub["ep"], data=body, method="POST", headers={
            "Authorization": push_vapid(sub["ep"]), "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
            "TTL": "3600", "Urgency": "high", "Content-Length": str(len(body))})
        with urllib.request.urlopen(req, timeout=10) as r:
            r.read(200)
        return True
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return False
        log_error(f"push send fail http{e.code}")
        return True
    except Exception as e:
        log_error(f"push send fail {type(e).__name__}")
        return True


def push_check():
    """단계가 '관심'(조용한 알림) 또는 '주의' 이상(소리 알림)으로 올라간 지하차도를 찾아, 그곳을 지켜보는 구독자에게 알림을 보낸다. 같은 곳은 3시간 안에 같은(또는 낮은) 단계로 다시 보내지 않는다."""
    items = citizen_view()["items"]
    now = time.time()
    with _pl:
        st = _jload(PUSH_STATE)
        subs = _jload(PUSH_SUBS)
    first = not st
    events = []
    for r in items:
        rk = RANK.get(r.get("level"), -1)
        if rk < 0:
            continue
        s = st.get(r["id"]) or {}
        prev = s.get("r")
        if first or prev is None:
            prev = rk
        s["r"] = rk
        if rk >= 1 and rk > prev and not (s.get("sr", -1) >= rk and now - s.get("st", 0) < PUSH_COOLDOWN):
            s["sr"], s["st"] = rk, now
            msg = r.get("message") or ""
            if r.get("minutes") is not None and rk < 4:
                msg += f" · 약 {int(r['minutes'])}분 뒤 출동 준비 기준(5cm)"
            events.append({"id": r["id"], "name": r["name"], "rk": rk, "level": r["level"], "body": msg})
        st[r["id"]] = s
    with _pl:
        _jsave(PUSH_STATE, st)
    if not events or not subs:
        return 0
    sent, dead = 0, []
    for sid, sub in subs.items():
        mine = [e for e in events if e["id"] in (sub.get("ids") or [])]
        if not mine:
            continue
        if len(mine) == 1:
            e = mine[0]
            payload = {"title": f"{e['name']}, {PUSH_TAG.get(e['level'], e['level'])}", "body": e["body"], "url": "/#/u/" + e["id"], "tag": "jg-" + e["id"], "quiet": e["rk"] < 2}
        else:
            q = all(e["rk"] < 2 for e in mine)
            payload = {"title": f"지켜보는 지하차도 {len(mine)}곳에 " + ("강한 비가 다가와요" if q else "위험 신호가 켜졌어요"), "body": ", ".join(e["name"] for e in mine[:4]), "url": "/#/bell", "tag": "jg-multi", "quiet": q}
        if _push_send(sub, payload):
            sent += 1
        else:
            dead.append(sid)
    if dead:
        with _pl:
            d = _jload(PUSH_SUBS)
            for sid in dead:
                d.pop(sid, None)
            _jsave(PUSH_SUBS, d)
    return sent


TEAM_ROLES = {"시청": "현장 배치·차단시설 작동 점검", "구청": "현장 배치·차단시설 작동 점검", "경찰": "우회 통제·교통 정리 준비", "민간": "현장 확인·연락 대기"}
TEAM_STATE = ROOT / "out" / "team_state.json"
TEAM_COOLDOWN = 3600


def _sgg_of(area: str) -> str:
    return " ".join((area or "").split()[:2])


def _sgg_set() -> set:
    return {_sgg_of(r.get("area") or "") for r in citizen_view()["items"]} - {""}


def team_check():
    """지자체 4인 담당자 알림: 시군 안 지하차도 중 '확인 요청'(cc)이 새로 켜지거나 담당자 단계가 '주의' 이상으로 오르면,
    그 시군 팀 구독자에게 '먼저 갈 곳 3곳'(지자체 통제 판단 AI 순서)과 역할별 할 일을 보낸다. 같은 시군은 1시간 안에 다시 보내지 않는다(더 높은 단계면 보냄)."""
    items = citizen_view()["items"]; now = time.time()
    with _pl:
        subs = _jload(PUSH_SUBS); st = _jload(TEAM_STATE)
    teams = {}
    for sid, sub in subs.items():
        if sub.get("team"):
            teams.setdefault(sub["team"]["sgg"], []).append((sid, sub))
    if not teams:
        return 0
    by = {}
    for r in items:
        g = _sgg_of(r.get("area") or "")
        if g in teams:
            by.setdefault(g, []).append(r)
    sent, dead = 0, []
    for g, rows in by.items():
        hot = [r for r in rows if r.get("cc") or RANK.get(r.get("ol") or r.get("level"), 0) >= 2]
        top = max([RANK.get(r.get("ol") or r.get("level"), 0) for r in hot] or [0])
        s0 = st.get(g) or {}
        if not hot:
            st[g] = {"r": 0, "t": s0.get("t", 0)}; continue
        if s0.get("r", 0) >= top and now - s0.get("t", 0) < TEAM_COOLDOWN:
            continue
        hot.sort(key=lambda r: (-RANK.get(r.get("ol") or r.get("level"), 0), -(r.get("ai") or 0)))
        names = ", ".join(f"{i + 1}.{r['name']}" for i, r in enumerate(hot[:3]))
        st[g] = {"r": top, "t": now}
        for sid, sub in teams[g]:
            role = sub["team"]["role"]
            payload = {"title": f"[{g}] 지하차도 확인 요청 {len(hot)}곳", "body": f"먼저 갈 곳: {names} · {role}: {TEAM_ROLES.get(role, '')}", "url": "/gov.html", "tag": "jg-team-" + g, "quiet": False}
            if _push_send(sub, payload):
                sent += 1
            else:
                dead.append(sid)
    with _pl:
        _jsave(TEAM_STATE, st)
        if dead:
            d = _jload(PUSH_SUBS)
            for sid in dead:
                d.pop(sid, None)
            _jsave(PUSH_SUBS, d)
    return sent


CTRL_LOG = Path(os.environ.get("JAMGI_OPSDIR", ROOT / "out" / "ops")) / "ctrl_manual.jsonl"


def ctrl_save(body: dict) -> dict:
    """담당자 원탭 통제 기록(시작·해제) 저장 — 지하차도 id·종류·시각·그때 화면 단계만. 사람·기기·IP 정보는 저장하지 않는다.
    이 기록은 지자체 통제 판단 AI(jamgi/ctrlhabit.py)가 그 지역 습관으로 바로 반영한다."""
    if not isinstance(body, dict):
        return {"ok": False}
    uid, kind = str(body.get("id", ""))[:40], str(body.get("kind", ""))
    if kind not in ("통제", "해제") or uid not in UC.by_id():
        return {"ok": False}
    row = next((r for r in citizen_view()["items"] if r["id"] == uid), {})
    rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "id": uid, "kind": kind, "level": row.get("ol") or row.get("level"), "cc": int(bool(row.get("cc"))), "kw": row.get("kw", "")}
    try:
        CTRL_LOG.parent.mkdir(parents=True, exist_ok=True)
        with _pl:
            if CTRL_LOG.exists() and CTRL_LOG.stat().st_size > 5_000_000:
                return {"ok": False}
            with open(CTRL_LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        log_error("ctrl log fail")
        return {"ok": False}
    return {"ok": True}


def _push_loop():
    time.sleep(90)
    while True:
        try:
            push_check()
        except Exception as e:
            log_error(f"push check fail {type(e).__name__}")
        try:
            team_check()
        except Exception as e:
            log_error(f"team check fail {type(e).__name__}")
        time.sleep(120)


# --------------------------------------------------------------- 입력 값 출처 등급 · 도로대장 등록 (2026-11-24)
def _ctrl_depth(u: dict) -> float:
    return 0.15 if "15cm" in str(((u.get("geometry") or {}).get("sources") or {}).get("crit", "")) else 0.05


def inputs_view(uid: str):
    from jamgi import tiers, shape3d, registry as RG
    u = UC.by_id().get(uid)
    if not u:
        return None
    TR = shape3d.resolve(u)
    st = next((x for x in (live._cache.get("v") or []) if x.get("id") == uid), None) or {}
    reg = RG.get(uid)
    return {"id": uid, "name": u.get("name"), "tier": TR["tier"], "tier_name": TR["tier_name"], "calc_label": TR["calc_label"], "calc_ok": TR["ok"],
            "inputs": {k: {kk: v[kk] for kk in ("label", "value", "low", "high", "grade", "source", "unit")} for k, v in TR["inputs"].items()},
            "registered": ({k: v for k, v in reg.items() if not k.startswith("_")} | {"org": reg.get("_org"), "t": reg.get("_t")}) if reg else None,
            "aux": st.get("aux"), "calc_note": "지하차도 물 계산은 보조 신호예요. 경고는 하천 수위와 강우 관측 규칙이 중심이에요"}


# --------------------------------------------------------------- 판단 근거(내수·외수) · 지도 버퍼 · 시나리오(예보 아님) — 모두 읽기 전용, 단계에 영향 없음 (2026-11-25)
def why_split_of(st: dict) -> dict:
    """계산이 끝난 판단(st)의 근거를 '비로 차는 위험(내수)'과 '하천에서 넘치는 위험(외수)'으로 나눠 보여 준다. st 를 바꾸지 않는다."""
    outer, inner, other = [], [], []
    for r in st.get("reasons") or []:
        r = str(r).split(" — ")[0]
        if "도달 예측 값 없음" in r or live.NO_CALC in r or r == "예측 기간 내 위험 신호 없음":      # 신호가 아니다. 물 계산 상태는 아래 facts 에 적는다
            continue
        if "'관심'으로 낮췄어요" in r or "통제 정보" in r or "제보" in r:
            other.append(r)
        elif "하수관" in r or "물 계산" in r or "수심" in r:
            inner.append(r)
        elif any(k in r for k in ("계획홍수위", "홍수경보", "홍수주의보", "관심 수위", "제방", "월류", "하천 수위", "수위 AI", "수위 자료", "높은 물")):
            outer.append(r)
        else:
            inner.append(r)
    ofacts, rw = [], st.get("river_watch") or {}
    if rw.get("wl") is not None:
        th = ", ".join(f"{n} {rw[k]}m" for n, k in (("관심", "att"), ("주의보", "wrn"), ("경보", "alm")) if rw.get(k) is not None)
        ofacts.append(f"{rw.get('name', '')} 수위 {rw['wl']}m" + (f" (기준: {th})" if th else ""))
    elif st.get("wl_name") and st.get("wl") is not None:
        ofacts.append(f"{st['wl_name']} 수위 {st['wl']}m" + (f", 계획홍수위까지 {st['to_pfh']}m" if st.get("to_pfh") is not None else ""))
    connected = bool(ofacts)
    if not connected:
        ofacts.append("연결한 하천 수위 관측소 자료가 없어 외수는 판단하지 않아요. 위험이 없다는 뜻이 아니에요")
    elif not outer:
        ofacts.append("지금 하천 규칙에서 나온 신호는 없어요")
    ev, ifacts = st.get("rain_ev") or {}, []
    if ev:
        km = ev.get("km")
        ifacts.append(f"비 관측: {ev.get('rf_name', '')}" + (f" {km:.1f}km" if isinstance(km, (int, float)) else "") + f", 1시간 {ev.get('r1', 0):.0f}mm, 3시간 {ev.get('r3', 0):.0f}mm")
    kw = st.get("kma_warn") or {}
    if kw.get("lvl"):
        ifacts.append("기상청 " + ("호우경보" if kw["lvl"] >= 3 else "호우주의보") + " 발효 중인 구역이에요")
    lead = st.get("lead_control_min")
    calc = "물 계산(보조): " + (f"5cm 도달 {lead:.0f}분 뒤로 계산" if lead is not None else "5cm 도달 예측 값 없음")
    if not st.get("calc_ok"):
        calc = "물 계산: 펌프 용량 등 제원이 확인되지 않아 하지 않아요. 비와 하천 규칙만 봐요"
    if st.get("levee_replay"):
        calc += ". " + live.LEVEE_REPLAY_NOTE
    ifacts.append(calc)
    return {"outer": {"title": "하천에서 넘치는 위험(외수)", "basis": "하천 규칙", "signals": outer, "facts": ofacts, "connected": connected},
            "inner": {"title": "비로 차는 위험(내수)", "basis": "비 관측, 물 계산은 보조", "signals": inner, "facts": ifacts},
            "other": other, "obs_time": st.get("obs_time", "")}


def why_view(uid: str):
    if uid not in UC.by_id():
        return None
    st = next((x for x in (live._cache.get("v") or []) if x.get("id") == uid), None)
    if not st or st.get("error"):
        return {"ok": False, "why": "지금은 판단 자료를 받지 못했어요"}
    return dict(why_split_of(st), ok=True)


_buf = {"m": None, "v": {}}


def _buffer_data() -> dict:
    p = ROOT / "data" / "river_buffer.json"
    try:
        m = p.stat().st_mtime
        if _buf["m"] != m:
            _buf.update(m=m, v=json.loads(p.read_text(encoding="utf-8")))
    except Exception:
        return {}
    return _buf["v"]


def buffer_view(uid: str):
    u = UC.by_id().get(uid)
    if not u:
        return None
    d = _buffer_data()
    return {"id": uid, "lat": u["lat"], "lon": u["lon"], "meta": d.get("meta"), "site": (d.get("sites") or {}).get(uid)}


def scenario_view(uid: str, rain: str):
    u = UC.by_id().get(uid)
    if not u:
        return None
    from jamgi import scenario, riverwatch
    wl = None
    rv = u.get("river") or {}
    if rv.get("wl_code"):
        wl = {**riverwatch.station(rv["wl_code"]), "name": rv.get("wl_name") or rv["wl_code"]}
        wl.setdefault("srs", rv.get("pfh"))
    else:
        lk = riverwatch.links().get(uid)
        if lk:
            wl = {**riverwatch.station(lk["code"]), **{k: v for k, v in lk.items() if v is not None}}
    out = scenario.run(u, rain[:40])
    out.update(id=uid, name=u.get("name"), facts=scenario.facts(u, wl, (_buffer_data().get("sites") or {}).get(uid)))
    return out


def _registry_apply(uid: str, raw: dict, org: str, note: str) -> dict:
    from jamgi import tiers, registry as RG, backtest
    u = UC.by_id().get(uid)
    if not u:
        return {"ok": False, "errors": ["지하차도를 찾지 못했어요"]}
    before = tiers.resolve(u, {})
    res = RG.save(uid, raw, org, note, apply=True)
    if not res.get("ok"):
        return res
    after = tiers.resolve(u)
    try:
        live._cache["t"] = 0                      # 다음 계산에서 바로 새 값 사용
    except Exception:
        pass
    try:
        st = live.status(u)
    except Exception:
        st = {}
    gb = (before.get("general") or {}); ga = (after.get("general") or {})
    res.update(name=u.get("name"), tier_name=after["tier_name"], calc_label=after["calc_label"], calc_ok=after["ok"],
               inputs={k: {kk: v[kk] for kk in ("label", "value", "low", "high", "grade", "source", "unit")} for k, v in after["inputs"].items()},
               now={"level": st.get("level"), "lead_control_min": st.get("lead_control_min"), "aux": st.get("aux")},
               backtest=backtest.compare(u, {"등록 전(법정 상한 안전 계산)": gb, "등록 후": ga}, _ctrl_depth(u)) if gb and ga else {"available": False, "note": "계산에 필요한 값이 부족해요"})
    return res


def registry_one(body: dict) -> dict:
    if not isinstance(body, dict):
        return {"ok": False, "errors": ["형식이 맞지 않아요"]}
    return _registry_apply(str(body.get("id", "")), {k: body.get(k) for k in __import__("jamgi.registry", fromlist=["FIELDS"]).FIELDS}, body.get("org", ""), body.get("note", ""))


def registry_xlsx(body: dict) -> dict:
    import base64
    from jamgi import registry as RG
    try:
        blob = base64.b64decode(str(body.get("file", "")), validate=False)
        rows = RG.read_xlsx(blob)
    except Exception:
        return {"ok": False, "errors": ["엑셀(.xlsx) 파일을 읽지 못했어요. 첫 줄에 열 이름이 있는 .xlsx 인지 확인해 주세요"]}
    if not rows or len(rows) > 500:
        return {"ok": False, "errors": ["행이 없거나 500행을 넘어요"]}
    items = RG.rows_to_items(rows, UC.by_id())
    org_default = str(body.get("org", ""))
    apply = bool(body.get("apply"))
    out = []
    for it in items:
        r = {"row": it["row"], "id": it["id"], "name": it["name"], "errors": it["errors"], "warnings": it["warnings"], "saved": False}
        if apply and not it["errors"]:
            res = _registry_apply(it["id"], it["raw"], it["org"] or org_default, "엑셀 업로드")
            r["saved"] = bool(res.get("ok")); r["errors"] = res.get("errors", []); r["warnings"] = res.get("warnings", it["warnings"])
            if res.get("ok"):
                r["now"] = res.get("now"); r["backtest"] = res.get("backtest")
        out.append(r)
    return {"ok": True, "applied": apply, "rows": out, "saved": sum(1 for r in out if r["saved"]), "errors": sum(1 for r in out if r["errors"])}


# --------------------------------------------------------------- 내부 API (공개 모드에서는 막힘)
def api(path: str, query: str = ""):
    if path == "/api/citizen":
        return citizen_view()
    if path == "/api/scorecard":
        return scorecard()
    if path == "/api/status":
        from jamgi import ops_status
        return ops_status.status(citizen_view()["items"], live._cache.get("t"), scorecard().get("live"))
    if path == "/api/inputs":
        return inputs_view((parse_qs(query).get("id") or [""])[0])
    if path == "/api/why":
        return why_view((parse_qs(query).get("id") or [""])[0])
    if path == "/api/buffer":
        return buffer_view((parse_qs(query).get("id") or [""])[0])
    if path == "/api/scenario":
        q = parse_qs(query)
        return scenario_view((q.get("id") or [""])[0], (q.get("rain") or [""])[0])
    if path == "/api/muni/cur":
        from jamgi import openapi
        u = UC.by_id().get((parse_qs(query).get("id") or [""])[0])
        return openapi.muni_current(u) if u else None
    if path == "/api/dunchi":
        from jamgi import dunchi
        return dunchi.status()
    if path == "/api/ev":
        return ev_note(query)
    if path == "/api/u3d":
        return u3d(query)
    if path == "/api/geocode":
        return {"items": geocode(parse_qs(query).get("q", [""])[0])}
    if path == "/api/push/key":
        return {"key": push_key()}
    if path == "/api/saferoute":
        qs = parse_qs(query)
        try:
            return safe_route(qs.get("from", [""])[0], qs.get("to", [""])[0])
        except RouteErr as e:
            return {"code": {"nokey": "NoKey", "cap": "Cap"}.get(str(e), "Error"), "routes": []}
        except Exception as e:
            log_error(f"saferoute fail {type(e).__name__}")        # 좌표는 기록하지 않는다
            return {"code": "Error", "routes": []}
    if path == "/api/route":
        qs = parse_qs(query)
        try:
            return route(qs.get("from", [""])[0], qs.get("to", [""])[0])
        except Exception as e:
            log_error(f"route fail {type(e).__name__}")
            return {"code": "Error", "routes": []}
    if path == "/api/underpasses":
        return UC.load_all()
    if path == "/api/replay/osong":
        if "osong" in _cache:
            return _cache["osong"]
        pre = ROOT / "out" / "replay_osong.json"
        if pre.exists():
            _cache["osong"] = json.loads(pre.read_text(encoding="utf-8"))
            return _cache["osong"]
        import osong_v0, osong_v1  # noqa
        try:
            _cache["osong"] = osong_v1.replay(); return _cache["osong"]
        except Exception:
            return osong_v0.replay()
    if path == "/api/live":
        return [{k: v for k, v in s.items() if k != "_detail"} for s in live.all_status()]
    if path == "/api/report":
        uid = parse_qs(query).get("id", [""])[0]
        st = next((x for x in live.all_status() if x.get("id") == uid), None)
        cfg = UC.by_id().get(uid)
        return report.make(st, cfg) if st and cfg and not st.get("error") else {"error": "대상 없음"}
    if path == "/api/model":
        mp = ROOT / "models" / "metrics.json"
        return json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {"status": "not_trained"}
    return None   # 키·설정값을 내려주는 API는 두지 않는다


# --------------------------------------------------------------- 요청 제한 (IP당 분당 120회)
_hits = defaultdict(deque); _hl = threading.Lock()


def rate_ok(ip: str, limit: int = 120) -> bool:
    now = time.time()
    with _hl:
        q = _hits[ip]
        while q and q[0] < now - 60:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        if len(_hits) > 5000:
            for k in [k for k, v in _hits.items() if not v or v[-1] < now - 60][:2500]:
                _hits.pop(k, None)
        return True


class H(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".webp": "image/webp"}     # 첫 화면 그림(옛 파이썬도 같은 형식으로 보내게)
    timeout = 15
    server_version = "jamgi"; sys_version = ""

    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(ROOT / "web"), **k)

    def _ip(self):
        if TRUST_PROXY:                                   # 앞단(nginx)이 넣은 값만 믿는다: X-Real-IP, 없으면 X-Forwarded-For 의 마지막 값
            xr = self.headers.get("X-Real-IP", "").strip()
            if xr:
                return xr
            xf = self.headers.get("X-Forwarded-For", "")
            if xf:
                return xf.split(",")[-1].strip()
        return self.client_address[0]

    def _send(self, code, body: bytes, ctype="application/json; charset=utf-8", extra=None):
        gz = False
        if len(body) > 1400 and ctype.startswith(("application/json", "application/geo+json", "application/atom+xml", "text/")) and "gzip" in self.headers.get("Accept-Encoding", ""):
            import gzip
            body = gzip.compress(body, 5); gz = True          # 수도권 확장 후 /api/citizen 이 100KB 안팎 → 약 1/8 로
        self.send_response(code)
        self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        if gz:
            self.send_header("Content-Encoding", "gzip"); self.send_header("Vary", "Accept-Encoding")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _authorized(self, u):
        if not CODE:
            return None
        cookies = dict(c.strip().split("=", 1) for c in self.headers.get("Cookie", "").split(";") if "=" in c)
        if hmac.compare_digest(cookies.get("jg", ""), COOKIE_VAL):
            return None
        k = parse_qs(u.query).get("k", [""])[0]
        if k and hmac.compare_digest(k, CODE):
            secure = "; Secure" if (self._https() or REQUIRE_HTTPS) else ""
            return f"jg={COOKIE_VAL}; HttpOnly; SameSite=Lax; Path=/; Max-Age=2592000{secure}"
        return False

    def _https(self):
        return (self.headers.get("X-Forwarded-Proto", "") == "https") if (TRUST_PROXY or REQUIRE_HTTPS) else False

    def _feed(self, p):
        from jamgi import openapi
        cors = {"Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=60"}
        try:
            items = citizen_view()["items"]
            from jamgi import ops_status
            ops_status.bump("feed")
            if p == "/feed/agency.json":
                return self._send(200, json.dumps(agency_feed(items), ensure_ascii=False).encode(), "application/json; charset=utf-8", cors)
            if p == "/feed/underpasses.geojson":
                return self._send(200, json.dumps(openapi.geojson(items), ensure_ascii=False).encode(), "application/geo+json; charset=utf-8", cors)
            if p == "/feed/cap.xml":
                return self._send(200, openapi.cap_index(items, PUSH_URL).encode(), "application/atom+xml; charset=utf-8", cors)
            m = re.fullmatch(r"/feed/cap/([A-Za-z0-9_\-]{1,40})\.xml", p)
            if m:
                u = next((x for x in items if x["id"] == m.group(1)), None)
                xml = openapi.cap_one(u, PUSH_URL) if u else None
                if xml:
                    return self._send(200, xml.encode(), "application/cap+xml; charset=utf-8", cors)
                return self._send(404, b'{"error":"no active alert"}', extra=cors)
        except Exception:
            log_error("feed fail")
            return self._send(500, b'{"error":"server error"}')
        return self._send(404, b'{"error":"not found"}')

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        if p == "/healthz":                               # 상태 확인(앞단·모니터링용): 아무 정보도 주지 않음
            return self._send(200, b"ok", "text/plain")
        if ALLOWED_HOSTS and self.headers.get("Host", "").split(":")[0].lower() not in ALLOWED_HOSTS:
            return self._send(421, b'{"error":"bad host"}')
        if PUBLIC and REQUIRE_HTTPS and not self._https():
            return self._send(400, "https 로 접속해 주세요.".encode(), "text/plain; charset=utf-8")
        ip = self._ip()
        if p.startswith("/tiles/"):
            ok = rate_ok("t:" + ip, 900)
        elif p.startswith(("/api/", "/feed/")):
            ok = rate_ok("a:" + ip, 240)
        else:                                             # 화면 파일(html·css·js·그림): 한 화면에 여러 개라 넉넉히
            ok = rate_ok("f:" + ip, 900)
        if not ok or (p in ("/api/geocode", "/api/route") and not rate_ok("g:" + self._ip(), 30)) or (p == "/api/saferoute" and not rate_ok("s:" + self._ip(), 8)) or (p == "/api/scenario" and not rate_ok("sc:" + self._ip(), 40)):
            return self._send(429, b'{"error":"too many requests"}')
        setcookie = None if _is_open(p) else self._authorized(u)   # 매니페스트·아이콘·읽기 전용 공개 화면은 쿠키 없이 열림
        if setcookie is False:
            return self._send(401, "초대 링크로 접속해 주세요.".encode(), "text/plain; charset=utf-8")
        self._cookie = setcookie
        if p == "/board" and not PUBLIC:                   # 3D 상황판(발표·시연용): 내부 모드에서만, 같은 서버를 통해 검색·경로 사용
            self.path = "/__board__"
            b = (ROOT / "3d" / "underpass_board.html")
            return self._send(200, b.read_bytes(), "text/html; charset=utf-8") if b.exists() else self._send(404, b"")
        if p == "/mcp":
            return self._send(405, b'{"error":"POST only"}', extra={"Allow": "POST"})
        if p.startswith("/feed/"):                          # 표준 피드(읽기 전용, 누구나): GeoJSON · CAP 1.2
            return self._feed(p)
        visit = self.command == "GET" and is_visit(p, self.headers)
        if PUBLIC:
            if p == "/":
                self.path = "/citizen2.html"; p = "/citizen2.html"
            if not (p in PUBLIC_FILES or p in PUBLIC_API or p.startswith("/tiles/") or p.startswith("/radar/")):   # 지도 타일 프록시는 시민 지도 화면에서 쓴다(속도 제한·캐시 적용, 키는 서버에만)
                return self._send(404, b'{"error":"not found"}')
        elif p == "/":
            pass
        if visit or p in ("/api/citizen", "/replay.html"):
            try:
                if visit:
                    usage_note("visit")
                if p == "/replay.html":
                    usage_note("replay")
                elif p == "/api/citizen":
                    usage_note("open", self._ip(), self.headers.get("User-Agent", ""))
            except Exception:
                log_error("usage note fail")
        if p.startswith("/radar/"):
            m = RADAR_RE.match(p)
            f = (ROOT / "out" / "radar" / m.group(1)) if m else None
            if not f or not f.exists():
                return self._send(404, b'{"error":"not found"}')
            png = f.suffix == ".png"
            return self._send(200, f.read_bytes(), "image/png" if png else "application/json; charset=utf-8",
                              {"Cache-Control": "public, max-age=3600" if png else "no-store"})
        if p.startswith("/tiles/"):
            m = TILE_RE.match(p)
            data = tile(*map(int, m.groups())) if m else None
            return self._send(200 if data else 404, data or b"", "image/png", {"Cache-Control": "public, max-age=86400"})
        if p.startswith("/api/"):
            try:
                data = api(p, u.query)
                code = 200 if data is not None else 404
                body = json.dumps(data if data is not None else {"error": "not found"}, ensure_ascii=False).encode()
            except Exception:
                log_error(traceback.format_exc())
                code, body = 500, b'{"error":"server error"}'
            return self._send(code, body, extra={"Cache-Control": "no-store"})
        name = p.rsplit("/", 1)[-1]
        if name.startswith(".") or "/." in p or p.endswith((".py", ".txt", ".log", ".env")):
            return self._send(404, b'{"error":"not found"}')
        if p == "/status.html":                       # 2026-11-28: 자바스크립트 없이 보는 검토 도구도 핵심 숫자를 보도록 마지막 값을 HTML 에 채워 보낸다
            try:
                from jamgi import ops_status
                page = (ROOT / "web" / "status.html").read_text(encoding="utf-8")
                st = ops_status.status(citizen_view()["items"], live._cache.get("t"), None)
                return self._send(200, ops_status.prefill(page, st).encode("utf-8"), "text/html; charset=utf-8", {"Cache-Control": "no-store"})
            except Exception:
                log_error("status prefill fail")         # 실패하면 원래 파일 그대로(스크립트가 채움)
        return super().do_GET()

    do_HEAD = do_GET

    def do_POST(self):
        u = urlparse(self.path)
        p = u.path
        if p not in ("/api/push/sub", "/api/push/unsub", "/api/fb", "/api/report", "/api/muni", "/mcp", "/api/survey", "/api/ctrl", "/api/registry", "/api/registry/xlsx"):
            return self._send(405, b'{"error":"method not allowed"}')
        if ALLOWED_HOSTS and self.headers.get("Host", "").split(":")[0].lower() not in ALLOWED_HOSTS:
            return self._send(421, b'{"error":"bad host"}')
        if PUBLIC and REQUIRE_HTTPS and not self._https():
            return self._send(400, b'{"error":"https only"}')
        org = self.headers.get("Origin", "")
        if org and urlparse(org).netloc != self.headers.get("Host", ""):         # 다른 사이트에서 몰래 보낸 요청 거부
            return self._send(403, b'{"error":"bad origin"}')
        if p != "/mcp" and not rate_ok("p:" + self._ip(), 20):
            return self._send(429, b'{"error":"too many requests"}')
        if not _is_open(p) and self._authorized(u) is False:
            return self._send(401, "초대 링크로 접속해 주세요.".encode(), "text/plain; charset=utf-8")
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = 0
        if n <= 0 or n > (16384 if p == "/mcp" else 3000000 if p == "/api/registry/xlsx" else 4096):
            return self._send(413, b'{"error":"bad size"}')
        if p == "/mcp":                                    # MCP(JSON-RPC): 읽기 전용 도구만
            if not rate_ok("m:" + self._ip(), 60):
                return self._send(429, b'{"error":"too many requests"}')
            try:
                from jamgi import openapi
                req = json.loads(self.rfile.read(n).decode("utf-8"))
                code, res = openapi.mcp(req, citizen_view()["items"], scorecard())
                from jamgi import ops_status
                for m in (req if isinstance(req, list) else [req])[:20]:
                    if isinstance(m, dict) and m.get("method") == "tools/call":
                        ops_status.bump("mcp"); ops_status.bump("mcp:" + str((m.get("params") or {}).get("name", ""))[:30])
            except json.JSONDecodeError:
                return self._send(400, b'{"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"Parse error"}}')
            except Exception:
                log_error("mcp fail")
                return self._send(500, b'{"error":"server error"}')
            return self._send(code, b"" if res is None else json.dumps(res, ensure_ascii=False).encode(), extra={"Cache-Control": "no-store"})
        try:
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            if p == "/api/survey":
                if not rate_ok("v:" + self._ip(), 6):
                    return self._send(429, b'{"error":"too many requests"}')
                from jamgi import ops_status
                res = ops_status.survey_save(body)
            elif p == "/api/muni":
                if not rate_ok("u:" + self._ip(), 6):
                    return self._send(429, b'{"error":"too many requests"}')
                from jamgi import openapi
                res = openapi.muni_save(body, UC.by_id())
                if res.get("ok"):
                    from jamgi import ops_status
                    ops_status.bump("muni")
            elif p in ("/api/registry", "/api/registry/xlsx"):
                if not rate_ok("rg:" + self._ip(), 6):
                    return self._send(429, b'{"error":"too many requests"}')
                from jamgi import registry as RG
                if not RG.token_ok(self.headers.get("X-Registry-Token", "")):
                    return self._send(403, json.dumps({"ok": False, "errors": ["등록 권한이 없어요. 지자체에 안내한 등록 코드를 넣어 주세요. 코드가 없으면 '제원 바로잡기'로 접수해 주세요"]}, ensure_ascii=False).encode())
                res = registry_xlsx(body) if p.endswith("xlsx") else registry_one(body)
            elif p == "/api/report":
                res = report_save(body, self._ip())
            elif p == "/api/ctrl":
                if not rate_ok("c:" + self._ip(), 30):
                    return self._send(429, b'{"error":"too many requests"}')
                res = ctrl_save(body)
            else:
                res = fb_save(body) if p == "/api/fb" else push_sub(body, unsub=p.endswith("unsub"))
        except Exception:
            log_error("push sub fail")
            return self._send(400, b'{"error":"bad request"}')
        self._send(200, json.dumps(res).encode(), extra={"Cache-Control": "no-store"})

    def _no(self):
        self._send(405, b'{"error":"method not allowed"}')
    do_PUT = do_DELETE = do_PATCH = _no

    def list_directory(self, path):          # 폴더 목록 보여주기 금지
        self.send_error(404); return None

    def end_headers(self):
        c = getattr(self, "_cookie", None)
        if c:
            self.send_header("Set-Cookie", c)
        c2 = getattr(self, "_cookie2", None)
        if c2:
            self.send_header("Set-Cookie", c2)
            self._cookie2 = None
        if REQUIRE_HTTPS:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "geolocation=(self), camera=(), microphone=()")
        if PUBLIC:
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self'; "
                             "script-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    mode = "공개 모드" if PUBLIC else "내부 모드"
    print(f"[{mode}] http://{'localhost' if HOST == '127.0.0.1' else HOST}:{PORT}  접속코드 {'사용' if CODE else '없음'}")
    if REQUIRE_HTTPS and HOST != "127.0.0.1":
        print("  ※ 앞단 프록시 뒤에서는 JAMGI_HOST=127.0.0.1 로 두세요(헤더 위조 방지: 프록시만 이 서버에 닿게).")
    if PUBLIC and HOST != "127.0.0.1" and not REQUIRE_HTTPS:
        print("  ※ HTTPS 강제가 꺼져 있습니다. 서버에서 열 때는 앞단 TLS와 JAMGI_REQUIRE_HTTPS=1, JAMGI_TRUST_PROXY=1 을 쓰세요.")
    if PUBLIC and HOST != "127.0.0.1" and not CODE:
        print("  ※ 접속코드 없이 외부에 열려 있습니다. 제한 공개 단계에서는 JAMGI_ACCESS_CODE 를 설정하세요.")
    def _warm():                                   # 첫 방문자가 30초 넘게 기다리지 않도록, 시작하자마자·그 뒤 4분마다 미리 계산해 둠
        while True:
            try:
                live.all_status()
            except Exception:
                log_error("warm fail")
            time.sleep(240)
    threading.Thread(target=_warm, daemon=True).start()
    def _beat():                                   # 가동 기록: 1분마다 '살아 있음' 표시(운영 현황 화면의 가동률)
        from jamgi import ops_status
        while True:
            try:
                ops_status.heartbeat()
            except Exception:
                log_error("heartbeat fail")
            time.sleep(60)
    threading.Thread(target=_beat, daemon=True).start()
    try:                                           # 전국 확장 지점 확인(이름 없는 곳의 차도 여부·위치 이름) — 6시간마다
        from jamgi import geofix
        threading.Thread(target=geofix.loop, daemon=True).start()
    except Exception:
        pass
    try:                                           # 서울 지하차도 빠짐없이(국토부 현황·행안부 폴리곤·OSM) — 위치 찾기·중복 제거, 6시간마다
        from jamgi import seoulfix
        threading.Thread(target=seoulfix.loop, daemon=True).start()
    except Exception:
        log_error("seoulfix start fail")
    try:                                           # 서울 하수관로 수위(SEOUL_DATA_KEY 있을 때만) — 10~30분마다
        from jamgi import sewer
        if sewer.key():
            threading.Thread(target=sewer.loop, daemon=True).start()
            print("  서울 하수관로 수위: 켜짐")
    except Exception:
        log_error("sewer start fail")
    try:                                           # 실제 통제 기록 자동 수집(ITS_KEY 있을 때만)
        from jamgi import ctrllog
        if ctrllog.S.ENV.get("ITS_KEY"):
            threading.Thread(target=ctrllog.loop, args=(lambda: [u for u in UC.load_all() if u.get("lat")],), daemon=True).start()
            print("  실제 통제 기록 수집: 켜짐")
    except Exception:
        log_error("ctrllog start fail")
    try:                                           # 재난문자 정답 자동 수집(SAFETY_SMS_KEY 있을 때만) — 하루 한 번
        from jamgi import smslog
        if smslog._key():
            threading.Thread(target=smslog.loop, daemon=True).start()
            print("  재난문자 정답 수집: 켜짐")
    except Exception:
        log_error("smslog start fail")
    if push_key():
        threading.Thread(target=_push_loop, daemon=True).start()
        print("  웹 푸시 알림: 켜짐")
    ThreadingHTTPServer((HOST, PORT), H).serve_forever()
