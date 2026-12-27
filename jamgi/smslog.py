"""재난문자 정답 자동 수집 — 행정안전부 긴급재난문자(재난안전데이터공유플랫폼 DSSP-IF-00247)에서
'호우·침수·수위 상승으로 도로·지하차도·교량을 통제'한 문자만 하루 한 번(새벽) 모아 out/sms_log.json 에 쌓는다.
→ 이 기록이 앱의 정답지(딥러닝 재학습·성적표 비교)가 된다. 키(SAFETY_SMS_KEY)는 환경변수에서만 읽고 기록·출력하지 않는다.
하루 호출은 최대 MAXC(기본 40)회 — 일일 한도 1,000회 안에서 여유를 둔다. 키가 없으면 아무것도 하지 않는다."""
import datetime as dt, json, os, re, threading, time, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out" / "sms_log.json"
STATE = ROOT / "out" / "sms_state.json"
URL = os.environ.get("SMS_URL", "https://www.safetydata.go.kr/V2/api/DSSP-IF-00247")
MAXC = int(os.environ.get("SMS_DAILY_CALLS", "40"))
CTRL = re.compile(r"통제|차단|진입\s*금지|출입\s*금지|운행\s*중지|폐쇄|통행\s*(?:금지|제한)|교통\s*제한")
RAIN = re.compile(r"호우|침수|폭우|범람|많은 비|집중|수위|강우|방류")
EXC = re.compile(r"산사태|낙석|붕괴|산책로|둔치\s*출입|계곡|야영|등산|해제|재개|통행\s*가능|화재|교통사고|공사|행사|결빙|제설|싱크홀|풍속|강풍|예정|우려지역")
ROAD = re.compile(r"지하차도|하상도로|하부도로|잠수교|세월교|언더패스|굴다리|사거리|삼거리|교차로|[가-힣]{2,8}교(?=[\s(,~·]|$)|번지|도로")
PLACE = re.compile(r"([가-힣A-Za-z0-9]{2,12}?(?:제?\d)?)\s*(지하차도|하상도로|하부도로|잠수교|세월교|언더패스|굴다리)|([가-힣A-Za-z0-9]{2,10}(?:사거리|삼거리|교차로|IC))|([가-힣]{1,6}(?:읍|면|동)\s*[가-힣0-9]{0,6}리?\s*\d{1,4}(?:-\d{1,4})?)")
GEO_URL = "https://maps.apigw.ntruss.com/map-geocode/v2/geocode"
GEO_DAILY = int(os.environ.get("SMS_GEO_DAILY", "300"))
_lock = threading.Lock()


def places(msg):
    """문자에서 장소 이름을 최대 3개 뽑는다(지하차도·하상도로 등 이름, 교차로, 지번 주소)."""
    out = []
    for a, b, c, d in PLACE.findall(str(msg or "")):
        p = (a + b) if a else (c or d)
        p = p.strip()
        if p and p not in out and not p.startswith(("인근", "주변", "관내", "해당", "모든", "일부")): out.append(p)
    return out[:3]


def _ncp():
    try:
        from . import sources as S
        env = S.ENV
    except Exception:
        env = os.environ
    return env.get("NCP_MAPS_ID_KEY", ""), env.get("NCP_MAPS_SECRET_KEY", "")


def geocode(place, region):
    """네이버 클라우드 Maps Geocoding으로 '시군구 + 장소'를 좌표로. 키가 없거나 못 찾으면 None. 키는 기록하지 않는다."""
    kid, ks = _ncp()
    if not kid or not ks: return None
    rg = " ".join(str(region or "").replace(",", " ").replace("전체", "").split()[:2])
    q = urllib.parse.urlencode({"query": f"{rg} {place}".strip()})
    req = urllib.request.Request(f"{GEO_URL}?{q}", headers={"x-ncp-apigw-api-key-id": kid, "x-ncp-apigw-api-key": ks, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            a = (json.loads(r.read().decode("utf-8")).get("addresses") or [])
    except Exception:
        return None
    if not a: return None
    return {"lat": round(float(a[0]["y"]), 6), "lon": round(float(a[0]["x"]), 6)}


def is_road_flood_control(msg) -> bool:
    """호우·침수·수위 상승으로 도로·교량을 통제한다는 문자인지(해제·예정·산책로 등은 제외)."""
    m = str(msg or "")
    return bool(CTRL.search(m) and RAIN.search(m) and ROAD.search(m) and not EXC.search(m))


def _key():
    for n in ("SAFETY_SMS_KEY", "SAFETY_KEY"):
        if os.environ.get(n): return os.environ[n]
    return ""


def _call(crt, page, key, n=1000):
    q = urllib.parse.urlencode({"serviceKey": key, "returnType": "json", "pageNo": page, "numOfRows": n, "crtDt": crt}, safe="")
    with urllib.request.urlopen(urllib.request.Request(f"{URL}?{q}", headers={"User-Agent": "jamgi/0.1"}), timeout=60) as r:
        js = json.loads(r.read().decode("utf-8"))
    if (js.get("header") or {}).get("resultCode") != "00": raise RuntimeError("api error")
    return int(js.get("totalCount", 0)), js.get("body") or []


def collect(days_back=2):
    """어제(기본 2일 전)부터 오늘까지의 문자를 받아 조건에 맞는 것만 보관. 받은 새 건수를 돌려줌."""
    key = _key()
    if not key: return 0
    start = (dt.date.today() - dt.timedelta(days=days_back)).strftime("%Y%m%d")
    with _lock:
        try: rows = json.loads(OUT.read_text(encoding="utf-8"))
        except Exception: rows = []
        seen = {r["SN"] for r in rows}
        new = calls = geo_n = 0; page = 1
        while calls < MAXC:
            tot, body = _call(start, page, key); calls += 1
            for x in body:
                if x.get("SN") in seen or not is_road_flood_control(x.get("MSG_CN")): continue
                seen.add(x["SN"]); new += 1
                rec = {"SN": x.get("SN"), "CRT_DT": x.get("CRT_DT"), "RGN": x.get("RCPTN_RGN_NM"), "MSG": str(x.get("MSG_CN"))[:200], "places": []}
                for p in places(rec["MSG"]):
                    if geo_n >= GEO_DAILY: break
                    geo_n += 1; g = geocode(p, rec["RGN"])
                    rec["places"].append({"name": p, **(g or {})})
                rows.append(rec)
            if not body or page * 1000 >= tot: break
            page += 1
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        STATE.write_text(json.dumps({"last": dt.datetime.now().isoformat(timespec="minutes"), "new": new, "total": len(rows), "calls": calls, "geocoded": sum(1 for r in rows for p in r.get("places", []) if "lat" in p)}), encoding="utf-8")
        return new


def summary():
    """성적표·상태 화면에 보여 줄 요약(수집 건수, 마지막 수집)."""
    try: st = json.loads(STATE.read_text(encoding="utf-8"))
    except Exception: return {"on": bool(_key()), "total": 0}
    return {"on": bool(_key()), "total": st.get("total", 0), "geocoded": st.get("geocoded", 0), "last": st.get("last")}


def loop():
    """매일 새벽 4시쯤 한 번(서버를 켠 직후에도 하루 기록이 없으면 한 번)."""
    time.sleep(180)
    while True:
        try:
            last = json.loads(STATE.read_text(encoding="utf-8")).get("last", "")
        except Exception:
            last = ""
        try:
            due = (not last) or (dt.datetime.now() - dt.datetime.fromisoformat(last) > dt.timedelta(hours=24))
            if due: collect()
        except Exception as e:
            print("sms collect fail", type(e).__name__)
        time.sleep(3600)
