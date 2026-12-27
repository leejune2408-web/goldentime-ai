"""서울 지하차도 빠짐없이 넣기 — 목록에 없던 서울 지하차도를 서버가 스스로 찾아 위치·제원·관측소를 붙인다.

씨앗(data/seoul_seed.json, 2026-11-17 작성)
  · 국토부 「시설물안전법 대상 지하차도 현황」(2023-09-30 원본, 2026-09-17판 대조) 서울 지하차도 중 이름으로 지금 목록에 없는 곳 106곳(차로수·연장 포함)
  · 행안부 재난안전데이터 지하차도 폴리곤 중 지금 목록 200m 밖인 곳 12곳(좌표는 있음, 이름 없는 곳 포함)
찾는 순서(한 곳씩, 실패하면 다음 방법)
  ① 좌표가 이미 있으면(폴리곤) 그대로. 이름이 없으면 브이월드 교통링크로 '차가 다니는 길'인지 확인(geofix.road_check)
  ② 브이월드 장소 검색: 이름(+구)으로 찾고, 결과 이름이 같고 주소가 '서울 같은 구'일 때만 채택
  ③ OpenStreetMap(Overpass): 서울 안 '터널(지하) 차도' 중 이름이 같은 것
  ④ 이름에서 '지하차도·언더패스' 등을 뺀 핵심 이름(예: 가람교)으로 장소 검색 → 같은 구일 때만 '근처 위치(근사)'로 채택
  못 찾으면 24시간 뒤 다시(최대 5번). 못 찾은 이름은 운영 현황(/api/status)에 그대로 공개.
이름 없는 지하차도까지: OSM 의 서울 '지하(tunnel=yes) 차도' 중 지금 목록·씨앗 150m 밖인 곳을 '○○동 지하차도(이름 미상)'으로 더한다
  (산 터널(이름에 '터널')·1.5km 넘는 지하도로·30m 미만은 뺌, 같은 이름·양방향 80m 안은 한 곳으로 묶음).
중복 제거: 찾은 위치 150m 안에 이미 있는 지하차도가 있으면 새로 넣지 않는다(같은 곳). 그곳 이름이 '도로명/이름 미상'이면 공식 이름으로 바꾼다(120m 안).
붙이는 것: 행정구역(브이월드 주소), 제원(국토부 차로수·연장만. 모르는 값은 채우지 않는다),
  우량계(수도권 지하차도가 이미 쓰는 가동 우량계 중 가장 가까운 곳), 하천(브이월드 하천망 300m 안이면 2.5km 안 수위 관측소와 연결 → riverwatch)
결과: out/seoul_add.json — cfg.load_all 이 지점을 더하고, riverwatch.links 가 하천 연결을 더한다. 키 값은 저장·출력하지 않는다.
새로 넣은 곳은 제원이 확인되지 않은 곳(expansion)으로 표시한다. 물 계산에 필요한 값이 없으면 계산하지 않는다."""
from __future__ import annotations
import datetime as dt, json, math, re, threading, time, urllib.parse, urllib.request
from pathlib import Path
from . import sources as S

ROOT = S.ROOT
SEED = ROOT / "data" / "seoul_seed.json"
STN = ROOT / "data" / "seoul_stations.json"
OUT = ROOT / "out" / "seoul_add.json"
OSM_CACHE = ROOT / "out" / "seoul_osm.json"
_lock = threading.Lock()
SEOUL_BBOX = (37.41, 37.72, 126.76, 127.19)        # 위도 최소·최대, 경도 최소·최대(서울 경계를 감싸는 사각형)
DUP_M, RENAME_M, OSM_GROUP_M = 150, 120, 80
MAX_TRIES, RETRY_H = 5, 24
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
CAR = "motorway|trunk|primary|secondary|tertiary|unclassified|residential|living_street|motorway_link|trunk_link|primary_link|secondary_link|tertiary_link"
SUFFIX = r"지하차도|지하보차도|지하박스차도|박스지하차도|박스터널|지하도로|언더패스|지하차로|굴다리|지하도"


def norm(s: str) -> str:
    s = re.sub(r"\(.*?\)", lambda m: m.group(0) if re.search(r"\d", m.group(0)) else "", s or "")
    s = s.replace("(", "").replace(")", "")
    return re.sub(r"[\s\-·.,~]|" + SUFFIX, "", s)


def core(s: str) -> str:
    """'가람교지하차도' → '가람교', '월계1교 상행 언더패스' → '월계1교'"""
    s = re.sub(r"\(.*?\)", "", s or "")
    s = re.split(SUFFIX, s)[0]
    s = re.sub(r"(상행|하행|동측|서측|남측|북측|북단|남단|입구|앞)$", "", s.strip())
    return re.sub(r"\s", "", s)


def km(a, b) -> float:
    return math.hypot((a[0] - b[0]) * 110.54, (a[1] - b[1]) * 111.32 * math.cos(math.radians(a[0])))


def in_seoul_box(lat, lon) -> bool:
    return SEOUL_BBOX[0] < lat < SEOUL_BBOX[1] and SEOUL_BBOX[2] < lon < SEOUL_BBOX[3]


def _jload(p: Path, d):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return d


def results() -> dict:
    return _jload(OUT, {})


def _save(res: dict):
    with _lock:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        tmp = OUT.with_suffix(".tmp"); tmp.write_text(json.dumps(res, ensure_ascii=False, indent=0), encoding="utf-8"); tmp.replace(OUT)


# --------------------------------------------------------------- 외부 조회 (시험에서는 이 함수들을 바꿔 끼운다)
def vw_search(q: str, typ: str = "place", cat: str = "") -> list:
    key = S.ENV.get("VWORLD_KEY", "")
    if not key:
        raise RuntimeError("VWORLD_KEY 없음")
    p = {"service": "search", "request": "search", "version": "2.0", "crs": "EPSG:4326", "size": "10", "page": "1", "query": q, "type": typ,
         "format": "json", "errorformat": "json", "key": key, "domain": "http://localhost"}
    if cat:
        p["category"] = cat
    d = S.get_json("https://api.vworld.kr/req/search?" + urllib.parse.urlencode(p), timeout=15)
    return ((d.get("response") or {}).get("result") or {}).get("items") or []


def near_river(lat, lon):
    try:
        d = S.vworld_data("LT_C_WKMSTRM", (lon, lat), buffer=300, size=1, crs="EPSG:4326")
        st = (d.get("response") or {}).get("status")
        return True if st == "OK" else False if st == "NOT_FOUND" else None
    except Exception:
        return None


def where(lat, lon) -> dict:
    from . import geofix
    return geofix.where({"lat": lat, "lon": lon})


def road_check(lat, lon, axis):
    from . import geofix
    return geofix.road_check({"lat": lat, "lon": lon, "axis": axis})


def overpass_ways() -> list:
    """서울 안 지하(tunnel=yes) 차도 선 [{name, highway, pts:[(lat,lon)...]}]. 실패하면 예외."""
    q = (f'[out:json][timeout:170];area["name"="서울특별시"]["boundary"="administrative"]->.a;'
         f'(way(area.a)["highway"~"^({CAR})$"]["tunnel"="yes"];);out tags geom;')
    last = None
    for url in OVERPASS:
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(), headers={"User-Agent": "jamgi/0.1 (underpass flood safety)"})
            with urllib.request.urlopen(req, timeout=200) as r:
                d = json.loads(r.read().decode("utf-8"))
            out = []
            for e in d.get("elements") or []:
                g = e.get("geometry") or []
                if e.get("type") == "way" and len(g) >= 2:
                    t = e.get("tags") or {}
                    out.append({"id": e.get("id"), "name": t.get("name", ""), "highway": t.get("highway", ""), "pts": [(p["lat"], p["lon"]) for p in g]})
            return out
        except Exception as e:
            last = e
    raise RuntimeError(f"overpass 실패 {type(last).__name__}")


# --------------------------------------------------------------- 판단 도우미
def _gu_ok(addr: str, gu: str) -> bool:
    return "서울" in addr and (not gu or gu in addr)


def _addr(it: dict) -> str:
    a = it.get("address") or {}
    return " ".join(str(a.get(k) or "") for k in ("road", "parcel")) if isinstance(a, dict) else str(a)


def _pt(it: dict):
    p = it.get("point") or {}
    try:
        return float(p["y"]), float(p["x"])
    except Exception:
        return None


def find_by_vworld(name: str, gu: str):
    """(lat, lon, how, title, addr) 또는 None"""
    want = norm(name)
    loose = None
    qs = [name, f"서울 {gu} {name}".strip()]
    if " " in name:
        qs.append(name.replace(" ", ""))
    for q in qs:
        for it in vw_search(q, "place"):
            t, a, p = it.get("title") or "", _addr(it), _pt(it)
            if not p or not in_seoul_box(*p) or "서울" not in a:
                continue
            if not _gu_ok(a, gu):
                if want and norm(t) == want and loose is None:       # 이름이 똑같은데 구만 다름(구 경계에 걸친 곳) → 다른 방법이 다 실패하면 씀
                    loose = (p[0], p[1], "브이월드 장소 검색(구 경계)", t, a)
                continue
            nt = norm(t)
            if want and (want == nt or (len(want) >= 3 and (want in nt or nt in want) and nt)):
                return p[0], p[1], "브이월드 장소 검색", t, a
        time.sleep(0.12)
    find_by_vworld.loose = loose
    return None


def find_by_core(name: str, gu: str):
    c = core(name)
    if len(c) < 2 or not gu:
        return None
    for it in vw_search(f"서울 {gu} {c}", "place"):
        t, a, p = it.get("title") or "", _addr(it), _pt(it)
        if p and in_seoul_box(*p) and _gu_ok(a, gu) and c in re.sub(r"\s", "", t):
            return p[0], p[1], f"브이월드 장소 검색('{c}' 근처, 근사)", t, a
    return None


def osm_groups(ways: list) -> list:
    """OSM 지하 차도 선을 지하차도 단위로 묶는다.
    같은 이름(또는 둘 다 이름 없음)이고 끝점이 40m 안(이어진 선)이거나 중심이 80m 안(양방향)이면 한 곳.
    묶은 전체 길이(가장 먼 두 점)가 30m 미만·1.5km 초과(지하도로·산 터널)면 뺀다. 이름에 '터널'만 있는 것(산 터널)도 뺀다."""
    ws = []
    for w in ways:
        pts = [tuple(p) for p in w.get("pts") or []]
        nm = (w.get("name") or "").strip()
        if len(pts) < 2 or ("터널" in nm and not re.search(SUFFIX, nm)):
            continue
        mid = pts[len(pts) // 2] if len(pts) > 2 else ((pts[0][0] + pts[-1][0]) / 2, (pts[0][1] + pts[-1][1]) / 2)
        ws.append({"name": nm, "pts": pts, "mid": mid, "id": w.get("id"), "highway": w.get("highway", "")})
    par = list(range(len(ws)))

    def f(i):
        while par[i] != i:
            par[i] = par[par[i]]; i = par[i]
        return i
    for i in range(len(ws)):
        for j in range(i + 1, len(ws)):
            a, b = ws[i], ws[j]
            if a["name"] != b["name"]:
                continue
            if abs(a["mid"][0] - b["mid"][0]) > 0.03 or abs(a["mid"][1] - b["mid"][1]) > 0.03:
                continue
            ends = min(km(p, q) for p in (a["pts"][0], a["pts"][-1]) for q in (b["pts"][0], b["pts"][-1])) * 1000
            if ends <= 40 or km(a["mid"], b["mid"]) * 1000 <= OSM_GROUP_M:
                par[f(i)] = f(j)
    by = {}
    for i, w in enumerate(ws):
        by.setdefault(f(i), []).append(w)
    out = []
    for g in by.values():
        pts = [p for w in g for p in w["pts"]]
        ext = 0.0
        for k in range(0, len(pts), max(1, len(pts) // 40)):
            for q in pts[::max(1, len(pts) // 40)]:
                ext = max(ext, km(pts[k], q) * 1000)
        if ext < 30 or ext > (3500 if re.search(SUFFIX, g[0]["name"]) else 1500):   # 이름이 지하차도·지하도로인 긴 구간은 허용
            continue
        la = sum(p[0] for p in pts) / len(pts); lo = sum(p[1] for p in pts) / len(pts)
        c = min(pts, key=lambda p: km(p, (la, lo)))                    # 선 위의 점(가운데에 가장 가까운)
        out.append({"name": g[0]["name"], "lat": c[0], "lon": c[1], "len": round(ext), "highway": g[0]["highway"], "ids": [w["id"] for w in g]})
    return out


def _stations() -> dict:
    return _jload(STN, {"rain": [], "wl": []})


def pick_gauge(lat, lon):
    rs = _stations().get("rain") or []
    best = min(rs, key=lambda s: km((lat, lon), (s["lat"], s["lon"])), default=None)
    if not best:
        return None
    return {"rf_code": best["code"], "rf_name": best["name"], "km": round(km((lat, lon), (best["lat"], best["lon"])), 2), "v4": bool(best.get("v4"))}


def pick_wl(lat, lon):
    ws = [s for s in _stations().get("wl") or [] if s.get("att") is not None]
    best = min(ws, key=lambda s: km((lat, lon), (s["lat"], s["lon"])), default=None)
    if not best:
        return None
    d = km((lat, lon), (best["lat"], best["lon"]))
    if d > 2.5:
        return None
    return {"code": best["code"], "name": best["name"], "att": best.get("att"), "wrn": best.get("wrn"), "alm": best.get("alm"), "pfh": best.get("pfh"), "km": round(d, 2)}


def geometry(len_m, lanes, nr: bool, lat, lon) -> dict:
    """확인된 값만 담는다: 국토부 현황의 차로수(폭 환산)와 연장. 모르는 값(폭·박스 길이·깊이·경사·높이·유입 면적·펌프)은 채우지 않는다.
    2026-11-25: 예전의 전국 중앙값·추정 기본값은 없앴다. 계산에 필요한 나머지는 jamgi/tiers.py 가 법정 값·범위로 정한다."""
    g, src = {"assumed": True}, {}          # assumed = 제원 미확인(담당자 확인 요청 표시에 씀)
    if lanes:
        g["width"] = round(lanes * 3.5 + 2.0, 1); src["width"] = f"국토부 현황 차로수 {lanes}×3.5m+2m"
    if len_m and len_m >= 15:
        g["box_length"] = round(min(float(len_m), 1500.0), 1); src["box_length"] = f"국토부 현황 연장 {len_m:.0f}m"
    g["sources"] = src
    return g


def _region(w: dict) -> str:
    return " ".join(x for x in ("서울", w.get("sgg", ""), w.get("dong", "")) if x)


def _generic(u: dict) -> bool:
    n = u.get("name") or ""
    return ("이름 미상" in n or "위치 확인" in n or u.get("name_src") in ("도로명", "지역명(도로명 없음)", "safety_generic"))


# --------------------------------------------------------------- 한 번 돌기
def run_once(base: list | None = None, limit: int = 1500, now: dt.datetime | None = None) -> dict:
    """base: 지금 목록(서울 보강분 제외). 결과를 out/seoul_add.json 에 쓰고 요약을 돌려준다."""
    now = now or dt.datetime.now()
    if not S.ENV.get("VWORLD_KEY"):
        return {"skip": "VWORLD_KEY 없음"}
    seed = _jload(SEED, {}).get("seeds") or []
    if not seed:
        return {"skip": "씨앗 없음"}
    if base is None:
        from . import cfg
        base = cfg.load_base()
    base_pts = [(u, (u["lat"], u["lon"])) for u in base if u.get("lat") is not None]
    res = results(); recs = res.setdefault("seeds", {}); calls = {"n": 0}
    err = {}

    def spend(k=1):
        calls["n"] += k
        return calls["n"] <= limit

    # ① OSM(이름 없는 곳 찾기 + 이름 대조). 7일에 한 번 새로 받는다.
    osm = _jload(OSM_CACHE, {})
    if not osm.get("at") or now - dt.datetime.fromisoformat(osm["at"]) > dt.timedelta(days=7):
        try:
            osm = {"at": now.isoformat(timespec="minutes"), "groups": osm_groups(overpass_ways())}
            OSM_CACHE.parent.mkdir(parents=True, exist_ok=True); OSM_CACHE.write_text(json.dumps(osm, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            err["osm"] = str(e)[:80]
            if not osm.get("groups"):
                osm = {"groups": [], "failed": now.isoformat(timespec="minutes")}
    groups = osm.get("groups") or []
    osm_by_name = {}
    for g in groups:
        if g["name"]:
            osm_by_name.setdefault(norm(g["name"]), []).append(g)

    # ② 씨앗 위치 찾기
    for s in seed:
        r = recs.get(s["sid"]) or {}
        hint = bool(s.get("addr") or s.get("hint_ll")) and not r.get("hint_done")   # 새로 확인한 주소·좌표 힌트는 한 번 더 시도
        if r.get("state") in ("found", "not_road") or (r.get("state") == "notfound" and r.get("tries", 0) >= MAX_TRIES and not hint):
            continue
        if not hint and r.get("checked") and r.get("state") in ("notfound", "fail") and now - dt.datetime.fromisoformat(r["checked"]) < dt.timedelta(hours=RETRY_H):
            continue
        if not spend(4):
            break
        r = {"tries": r.get("tries", 0) + 1, "checked": now.isoformat(timespec="minutes"), "hint_done": bool(s.get("addr") or s.get("hint_ll"))}
        try:
            got = None
            if s.get("lat") is not None:
                got = (s["lat"], s["lon"], "행안부 재난안전데이터 폴리곤 중심", s.get("name", ""), "")
                if s.get("check_road"):
                    road, rname = road_check(s["lat"], s["lon"], s.get("axis"))
                    if road is None:
                        r["state"] = "fail"; recs[s["sid"]] = r; continue
                    if road is False:
                        r["state"] = "not_road"; recs[s["sid"]] = r; continue
                    r["road"] = rname
            loose = None
            if not got and s.get("name"):
                got = find_by_vworld(s["name"], s.get("gu", "")); loose = getattr(find_by_vworld, "loose", None)
            if not got and s.get("name"):
                cands = osm_by_name.get(norm(s["name"]), [])
                for g in cands:
                    w = where(g["lat"], g["lon"]); spend()
                    sgg = w.get("sgg", "")
                    if sgg:
                        ok = "서울" in w.get("sido", "") and (not s.get("gu") or s["gu"] in sgg)
                    else:                                   # 좌표→구 확인이 안 되면: OSM 선은 이미 서울 안이고, 같은 이름이 하나뿐일 때만 받아들인다
                        ok = len(cands) == 1 and in_seoul_box(g["lat"], g["lon"])
                    if ok:
                        got = (g["lat"], g["lon"], "OpenStreetMap 지하 차도(이름 일치)", g["name"], _region(w) if sgg else ""); break
            if not got and s.get("name"):
                got = find_by_core(s["name"], s.get("gu", ""))
            if not got and s.get("addr"):                     # 미리 확인한 지번 주소 → 브이월드 주소 검색
                for cat in ("parcel", "road"):
                    for it in vw_search(s["addr"], "address", cat):
                        pp = _pt(it)
                        if pp and in_seoul_box(*pp):
                            got = (pp[0], pp[1], "주소 확인 → 브이월드 주소 검색", s.get("name", ""), s["addr"]); break
                    if got:
                        break
            if not got and s.get("hint_ll"):                   # OpenStreetMap에서 이름·위치를 확인한 좌표
                got = (s["hint_ll"][0], s["hint_ll"][1], "OpenStreetMap 확인 좌표(수동)", s.get("name", ""), "")
            if not got and loose:
                got = loose
            if not got:
                r["state"] = "notfound"; recs[s["sid"]] = r; continue
            r.update(state="found", lat=round(got[0], 6), lon=round(got[1], 6), how=got[2], title=got[3], addr=got[4])
        except Exception as e:
            r["state"] = "fail"; err[type(e).__name__] = str(e)[:80]
        recs[s["sid"]] = r

    # ③ 중복 제거·새 지점 만들기 (찾은 씨앗 → OSM 남은 것 순서)
    sites, renames, links, taken, taken_names = {}, {}, {}, [], []
    base_names = [(norm(u.get("name", "")), q) for u, q in base_pts]
    old_sites = res.get("sites") or {}
    seed_by = {s["sid"]: s for s in seed}
    cand = []
    for sid, r in recs.items():
        if r.get("state") == "found" and sid in seed_by:
            s = seed_by[sid]
            cand.append({"sid": sid, "name": s.get("name") or "", "gu": s.get("gu", ""), "lat": r["lat"], "lon": r["lon"], "how": r["how"],
                         "len_m": s.get("len_m"), "lanes": s.get("lanes"), "src": "+".join(s.get("src") or []), "road": r.get("road", ""), "kind": "seed"})
    for g in groups:
        sid = "seo-o" + str(min(i for i in g["ids"] if i is not None))
        cand.append({"sid": sid, "name": g["name"], "gu": "", "lat": g["lat"], "lon": g["lon"], "how": "OpenStreetMap 지하 차도", "len_m": round(g["len"]),
                     "lanes": None, "src": "OSM", "road": "", "kind": "osm"})
    n_dup = n_new = 0
    for c in cand:
        p = (c["lat"], c["lon"])
        near = min(((km(p, q) * 1000, u) for u, q in base_pts), key=lambda x: x[0], default=(9e9, None))
        if near[0] <= DUP_M:
            n_dup += 1
            if c["kind"] == "seed" and c["name"] and near[0] <= RENAME_M and _generic(near[1]):
                renames[near[1]["id"]] = c["name"]
            if c["kind"] == "seed":
                recs[c["sid"]]["same_as"] = near[1]["id"]
            continue
        if any(km(p, q) * 1000 <= DUP_M for q in taken):
            n_dup += 1; continue
        if c["kind"] == "osm" and c["name"] and any(norm(c["name"]) == nn and km(p, q) <= 1.0 for nn, q in taken_names + base_names):
            n_dup += 1; continue
        if c["kind"] == "osm" and not in_seoul_box(*p):
            continue
        prev = old_sites.get(c["sid"])
        if prev and abs(prev["lat"] - c["lat"]) < 1e-6 and abs(prev["lon"] - c["lon"]) < 1e-6:
            sites[c["sid"]] = prev; taken.append(p); taken_names.append((norm(c["name"]), p)); n_new += 1          # 이미 만든 곳은 다시 조회하지 않는다
            if prev.get("_link"):
                links[c["sid"]] = prev["_link"]
            continue
        if not spend(3):
            continue
        w = where(*p)
        if w and w.get("sido") and "서울" not in w["sido"]:
            continue                                                       # 서울 밖(OSM 경계 근처)
        nr = near_river(*p)
        ga = pick_gauge(*p)
        if not ga:
            continue
        nm = c["name"] or " ".join(x for x in (w.get("sgg", "").split()[-1] if w.get("sgg") else c.get("gu", ""), w.get("dong", ""), c["road"]) if x) + " 지하차도(이름 미상)"
        u = {"id": c["sid"], "name": nm.strip(), "region": _region(w) if w.get("sgg") else f"서울 {c['gu']}".strip(), "group": "서울",
             "lat": round(c["lat"], 6), "lon": round(c["lon"], 6), "mode": "rain", "road": c["road"], "coord_source": c["how"],
             "name_src": {"seed": "국토부 시설물안전법 현황", "osm": "OpenStreetMap"}[c["kind"]] if c["name"] else "지역명(이름 미상)",
             "molit": ({"name": c["name"], "len": c["len_m"], "lanes": c["lanes"]} if c["kind"] == "seed" and (c["len_m"] or c["lanes"]) else None),
             "near_river": bool(nr), "near_river_src": "하천망 300m 안" if nr else "하천망 300m 밖" if nr is False else "판정 실패",
             "expansion": "seoul", "seoul_src": c["src"],
             "geometry": geometry(c["len_m"] if c["kind"] == "seed" else None, c["lanes"], bool(nr), c["lat"], c["lon"]), "rain": ga}
        if nr:
            lk = pick_wl(*p)
            if lk:
                u["_link"] = lk; links[c["sid"]] = lk
        sites[c["sid"]] = u; taken.append(p); taken_names.append((norm(c["name"]), p)); n_new += 1
        time.sleep(0.1)
    st = {k: sum(1 for s in seed if (recs.get(s["sid"]) or {}).get("state") == k) for k in ("found", "notfound", "fail", "not_road")}
    summ = {"checked": now.isoformat(timespec="minutes"), "seeds": len(seed), "seed_state": st,
            "seed_same_as_existing": sum(1 for s in seed if (recs.get(s["sid"]) or {}).get("same_as")),
            "osm_groups": len(groups), "osm_at": osm.get("at"), "new_sites": len(sites), "new_from_seed": sum(1 for k in sites if not k.startswith("seo-o")),
            "new_from_osm": sum(1 for k in sites if k.startswith("seo-o")), "renamed": len(renames), "river_linked": len(links),
            "not_found_names": [s["name"] for s in seed if (recs.get(s["sid"]) or {}).get("state") == "notfound"][:60],
            "calls": calls["n"], "errors": err}
    res.update(sites=sites, renames=renames, links=links, summary=summ)
    _save(res)
    return summ


def summary() -> dict:
    return results().get("summary") or {}


def loop():
    time.sleep(150)                    # 서버 첫 계산·geofix 와 겹치지 않게
    while True:
        try:
            s = run_once()
            pending = (s.get("seed_state") or {}).get("fail", 0) or s.get("calls", 0) > 1400 or bool((s.get("errors") or {}).get("osm"))
        except Exception:
            pending = True
        time.sleep(1800 if pending else 6 * 3600)
