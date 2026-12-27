"""실제 통제 기록 자동 수집 — 국가교통정보센터(ITS) 돌발·재난 정보에서 '지하차도 침수·통제'를 비 올 때만 받아
(주의 이상 20분·관심 60분·평소 하루 1번, 월 900건 상한),
우리 지하차도(전국 목록)와 300m 안에서 겹치면 기록하고, 그 시각 이전 6시간 동안 우리 앱이 처음 '관심' 이상을 낸 시각과 비교한다.
→ out/ctrl_log.json : [{event_id, first_seen, start, underpass, msg, our_first_watch, lead_min}]
키: 환경변수(또는 keys.local.txt) ITS_KEY. 없으면 아무것도 안 함. 주소는 ITS_URL 로 바꿀 수 있음(국토교통부 재난상황정보 등).
키·IP·사용자 정보는 기록하지 않는다."""
import datetime as dt, json, math, os, threading, time, urllib.parse
from pathlib import Path
from . import sources as S

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out" / "ctrl_log.json"
OPS = Path(os.environ.get("JAMGI_OPSDIR", ROOT / "out" / "ops"))
URL = os.environ.get("ITS_URL", "https://openapi.its.go.kr:9443/eventInfo")
WORDS = ("침수", "지하차도", "물고임", "범람", "호우")
LEVELS = ["정상", "관심", "주의", "통제준비", "즉시통제"]
_lock = threading.Lock()


def _km(a, b, c, d):
    return math.hypot((a - c) * 110.54, (b - d) * 111.32 * math.cos(math.radians(a)))


def _items(obj):
    """응답 모양이 조금 달라도(body.items / items.item / data …) 사전 목록을 찾아낸다."""
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) for x in obj):
            return obj
        for x in obj:
            r = _items(x)
            if r: return r
    if isinstance(obj, dict):
        for k in ("items", "item", "body", "data", "response", "result"):
            if k in obj:
                r = _items(obj[k])
                if r: return r
    return []


def _f(it, *names):
    for n in names:
        for k, v in it.items():
            if k.lower() == n.lower() and v not in (None, ""):
                return v
    return None


def fetch():
    key = S.ENV.get("ITS_KEY")
    if not key:
        return None
    q = {"apiKey": key, "type": "all", "eventType": "all", "minX": 124.5, "maxX": 132.0, "minY": 33.0, "maxY": 38.7, "getType": "json"}
    return _items(S.get_json(URL + "?" + urllib.parse.urlencode(q), timeout=20))


DIS_URL = os.environ.get("ITS_DIS_URL", "https://openapi.its.go.kr:9443/disasterInfo")


def fetch_disaster(d0, d1, types="D03"):
    """재난상황정보: D03 침수(세부 1 = 지하차도침수위험), D04 하천범람. 조회기간은 날짜(YYYYMMDD)."""
    key = S.ENV.get("ITS_KEY")
    if not key:
        return None
    q = {"apiKey": key, "category": "D", "eventType": types, "startDate": f"{d0:%Y%m%d}", "endDate": f"{d1:%Y%m%d}",
         "minX": 124.5, "maxX": 132.0, "minY": 33.0, "maxY": 38.7, "getType": "json"}
    d = S.get_json(DIS_URL + "?" + urllib.parse.urlencode(q), timeout=30)
    if isinstance(d, dict) and str(d.get("resultCode", "0")) not in ("0", ""):
        raise RuntimeError(f"disasterInfo {d.get('resultMsg')}")
    out = []
    for it in _items(d):
        it = dict(it)
        pts = str(it.get("LocationInfo") or "").split(",")
        try:
            x, y = (float(v) for v in pts[0].split()[:2]); it["coordX"], it["coordY"] = x, y
        except (ValueError, IndexError):
            pass
        kind = {"D03": "침수", "D04": "하천범람"}.get(it.get("eventType"), "재난")
        sub = "지하차도침수위험" if it.get("eventType") == "D03" and str(it.get("eventDetailType")) == "1" else ""
        it["message"] = " ".join(str(v) for v in (kind, sub, it.get("status") or "", it.get("socName") or "", it.get("message") or "") if v and v != "null")
        out.append(it)
    return out


def _ops_first_watch(uid, t_event, hours=6):
    """ops 로그에서 사건 전 hours 시간 안에 처음 '관심' 이상이 된 칸."""
    best = None
    for d in {t_event.date(), (t_event - dt.timedelta(hours=hours)).date()}:
        p = OPS / f"ops_{d:%Y%m%d}.jsonl"
        if not p.exists(): continue
        for line in p.read_text(encoding="utf-8").splitlines():
            try: r = json.loads(line)
            except ValueError: continue
            if r.get("id") != uid or r.get("level") not in LEVELS[1:]: continue
            t = dt.datetime.fromisoformat(r["slot"])
            if t_event - dt.timedelta(hours=hours) <= t <= t_event and (best is None or t < best):
                best = t
    return best


FLOOD = ("침수", "물고임", "범람", "호우", "수위", "강우", "폭우", "지하차도침수위험")


def is_flood(msg) -> bool:
    """물 때문에 생긴 통제인가 — '지하차도'라는 말만 있는 공사·사고·행사 통제는 아니다"""
    return any(w in str(msg or "") for w in FLOOD)


def generic(name) -> bool:
    """이름으로 사건을 이어 붙이면 안 되는 이름: 비었거나 '지하차도'뿐이거나, 위치로 붙인 임시 이름"""
    n = str(name or "").strip()
    return len(n.replace("지하차도", "").strip()) < 2 or "(위치 확인 중)" in n or "(이름 미상)" in n


_cls = {}


def classify(e, hours=6, wet_mm=1.0):
    """먼저 알리지 못한 통제 한 건을 나눈다(결과는 바뀌지 않으므로 기억해 둔다).
    nolog: 그 시각(통제 전 hours 시간) 이 지하차도의 서버 판단 기록이 없음 — 비교할 수 없음
    dry  : 기록은 있으나 그동안 시간당 비가 wet_mm 미만 — 비 이외의 이유(점검·공사·하수 역류 등)일 수 있음
    miss : 비가 왔는데 관심 이상을 내지 못함 — 진짜 놓친 것"""
    key = e.get("event_id")
    if key in _cls:
        return _cls[key]
    try:
        t_event = dt.datetime.fromisoformat(str(e["start"]))
    except (KeyError, ValueError):
        return "nolog"
    uid, seen, wet = e.get("underpass_id"), False, 0.0
    for d in {t_event.date(), (t_event - dt.timedelta(hours=hours)).date()}:
        p = OPS / f"ops_{d:%Y%m%d}.jsonl"
        if not p.exists():
            continue
        with open(p, encoding="utf-8") as f:
            for line in f:
                if uid not in line:
                    continue
                try:
                    r = json.loads(line)
                    t = dt.datetime.fromisoformat(r["slot"])
                except (ValueError, KeyError):
                    continue
                if r.get("id") != uid or not (t_event - dt.timedelta(hours=hours) <= t <= t_event) or r.get("error"):
                    continue
                seen = True
                try:
                    wet = max(wet, float(r.get("rain_1h") or 0))
                except (TypeError, ValueError):
                    pass
    k = "nolog" if not seen else ("dry" if wet < wet_mm else "miss")
    _cls[key] = k
    return k


def step(underpasses, items=None):
    items = fetch() if items is None else items
    if items is None:
        return 0
    now = dt.datetime.now()
    with _lock:
        log = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else []
        seen = {r["event_id"] for r in log}
        new = 0
        for it in items:
            msg = " ".join(str(_f(it, n) or "") for n in ("eventType", "eventDetailType", "message", "roadName", "disasterType", "dsstrType"))
            if not any(w in msg for w in WORDS):
                continue
            try:
                x = float(_f(it, "coordX", "lon", "x", "longitude")); y = float(_f(it, "coordY", "lat", "y", "latitude"))
            except (TypeError, ValueError):
                continue
            near = min(((_km(y, x, u["lat"], u["lon"]), u) for u in underpasses), key=lambda z: z[0], default=(9e9, None))
            named = next((u for u in underpasses if not generic(u.get("name")) and u["name"] in msg), None)
            u = named or (near[1] if near[0] <= 0.3 else None)
            if not u:
                continue
            start = str(_f(it, "startDate", "startTime", "occrDt", "beginDate") or "")
            eid = f"{u['id']}|{start or now:%Y%m%d%H}" if not start else f"{u['id']}|{start}"
            if eid in seen:
                continue
            try:
                t0 = dt.datetime.strptime(start[:12], "%Y%m%d%H%M") if start[:4].isdigit() else now
            except ValueError:
                t0 = now
            fw = _ops_first_watch(u["id"], t0)
            log.append({"event_id": eid, "first_seen": now.isoformat(timespec="minutes"), "start": t0.isoformat(timespec="minutes"),
                        "underpass_id": u["id"], "underpass": u.get("name"), "dist_km": round(near[0], 2) if not named else 0,
                        "msg": msg.strip()[:160], "our_first_watch": fw.isoformat(timespec="minutes") if fw else None,
                        "lead_min": round((t0 - fw).total_seconds() / 60) if fw else None})
            seen.add(eid); new += 1
        if new:
            OUT.parent.mkdir(parents=True, exist_ok=True)
            OUT.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
        return new


BUDGET = int(os.environ.get("ITS_MONTHLY_BUDGET", "900"))      # 서비스별 월 1,000건 한도 안에서 여유를 둠
CNT = ROOT / "out" / "ctrl_calls.json"


def _count(add=0, svc="ev"):
    """이번 달 서비스별 호출 수(파일에 저장, 서버를 다시 켜도 이어짐). 돌발·재난은 한도가 따로 1,000건씩."""
    m = dt.date.today().strftime("%Y-%m")
    try: d = json.loads(CNT.read_text(encoding="utf-8"))
    except Exception: d = {}
    if d.get("m") != m: d = {"m": m}
    d[svc] = d.get(svc, 0) + add
    if add:
        CNT.parent.mkdir(parents=True, exist_ok=True); CNT.write_text(json.dumps(d), encoding="utf-8")
    return d[svc]


def _worst():
    """지금 전국에서 가장 높은 단계(계산해 둔 값만 봄, 새로 계산하지 않음)."""
    try:
        from . import live
        v = live._cache.get("v") or []
        return max((LEVELS.index(x["level"]) for x in v if x.get("level") in LEVELS), default=0)
    except Exception:
        return 0


def _rain_now():
    """지금 전국에서 가장 센 1시간 비(mm, 계산해 둔 값만 봄). 예측이 놓쳐도 실제로 비가 세면 통제 정보를 자주 확인하기 위함."""
    try:
        from . import live
        return max((x.get("rain_1h") or 0 for x in (live._cache.get("v") or [])), default=0)
    except Exception:
        return 0


def interval_min(worst, rain=0.0):
    """비 올 때만 부른다: 주의 이상 또는 어디선가 1시간 30mm 이상 20분, 관심 또는 1시간 10mm 이상 40분, 그 밖에는 하루 1번(동작 확인용).
    (안전망: 예측이 '정상'이어도 실제 비가 세면 통제 정보를 자주 확인해 '진입 금지'로 바로 반영)"""
    return 20 if (worst >= 2 or rain >= 30) else 40 if (worst >= 1 or rain >= 10) else 24 * 60


def loop(load_underpasses, tick=60):
    time.sleep(120)
    last = {"ev": 0.0, "dis": 0.0}
    while True:
        try:
            gap = interval_min(_worst(), _rain_now()) * 60
            for svc in ("ev", "dis"):
                if time.time() - last[svc] < gap or _count(0, svc) >= BUDGET:
                    continue
                _count(1, svc); last[svc] = time.time()
                if svc == "ev":
                    step(load_underpasses())
                else:
                    today = dt.date.today()
                    step(load_underpasses(), fetch_disaster(today - dt.timedelta(days=1), today) or [])
        except Exception as e:
            print("ctrl log fail", type(e).__name__)
        time.sleep(tick)
