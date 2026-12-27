"""전국 확장 지점 확인 — 이름 없는 지하차도가 정말 '차가 다니는 지하차도'인지, 어디에 있는지 서버가 스스로 확인한다.

대상: data/national_ext.json 중 needs_check(이름 없음·차도 여부 미확인) 또는 needs_geo(행정구역만 모름)
1. 차도 확인(needs_check): 브이월드 교통링크(LT_L_MOCTLINK)에서 지점 25m 안의 도로 선을 받아,
   재난안전데이터 폴리곤의 긴 방향(axis)과 30° 안으로 나란히 달리는 도로가 있으면 '차도 지하차도'로 본다.
   (보행 통로는 위를 지나는 도로와 엇갈리고, 철길 밑 통로는 근처에 도로 선이 없다)
   · 나란한 도로 있음 → 확인(road=True), 도로명이 있으면 이름에 쓴다
   · 도로 선이 없거나 모두 엇갈림 → 제외(road=False)
   · 호출 실패 → 다음에 다시(결과 없음, 지점은 '위치 확인 중'으로 그대로 보임)
2. 위치 이름: 브이월드 주소 API 로 시·군·구와 동을 받아 '익산시 모현동 지하차도' 처럼 위치로 이름을 붙인다.
저장: out/geofix.json {id: {road, name, region, checked}}. cfg.load_all 이 이 결과를 덧입힌다. 키 값은 저장·출력하지 않는다.
"""
from __future__ import annotations
import datetime as dt, json, math, threading, time, urllib.parse
from pathlib import Path
from . import sources as S

ROOT = S.ROOT
OUT = ROOT / "out" / "geofix.json"
EXT = ROOT / "data" / "national_ext.json"
_lock = threading.Lock()
RETRY_H = 6


def _load() -> dict:
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:
        return {}


def results() -> dict:
    return _load()


def _bearing(a, b):          # 두 점(lon, lat) 사이 방향(도, 0~180: 방향만 봄)
    x = (b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2)); y = b[1] - a[1]
    return math.degrees(math.atan2(x, y)) % 180


def _seg_dist_m(p, a, b):
    k = math.cos(math.radians(p[1]))
    ax, ay, bx, by = (a[0] - p[0]) * k, a[1] - p[1], (b[0] - p[0]) * k, b[1] - p[1]
    dx, dy = bx - ax, by - ay; L = dx * dx + dy * dy
    t = max(0.0, min(1.0, -(ax * dx + ay * dy) / L)) if L else 0.0
    return math.hypot(ax + t * dx, ay + t * dy) * 111320


def _lines(geom) -> list:
    if not isinstance(geom, dict):
        return []
    c, t = geom.get("coordinates") or [], geom.get("type", "")
    if t == "LineString":
        return [c]
    if t == "MultiLineString":
        return list(c)
    return []


def road_check(u: dict):
    """(True|False|None, 도로명)"""
    try:
        d = S.vworld_data("LT_L_MOCTLINK", (u["lon"], u["lat"]), buffer=25, size=30, crs="EPSG:4326", geometry="true", attribute="true")
    except Exception:
        return None, ""
    res = d.get("response") or {}
    st = res.get("status")
    if st == "NOT_FOUND":
        return False, ""
    if st != "OK":
        return None, ""
    feats = (((res.get("result") or {}).get("featureCollection") or {}).get("features")) or []
    if not feats:
        return False, ""
    p, ax, best = (u["lon"], u["lat"]), u.get("axis"), None
    for f in feats:
        props = f.get("properties") or {}
        name = str(props.get("road_name") or props.get("ROAD_NAME") or props.get("rd_nm") or "").strip()
        is_ud = any("지하차도" in str(v) for v in props.values())
        for ln in _lines(f.get("geometry")):
            for i in range(len(ln) - 1):
                a, b = ln[i][:2], ln[i + 1][:2]
                dm = _seg_dist_m(p, a, b)
                if dm > 25:
                    continue
                diff = abs(_bearing(a, b) - ax) if ax is not None else 0.0
                diff = min(diff, 180 - diff)
                if is_ud or diff <= 30:
                    if best is None or dm < best[0]:
                        best = (dm, name)
    return (True, best[1]) if best else (False, "")


def where(u: dict) -> dict:
    """{sido, sgg, dong} — 실패하면 빈 값"""
    for typ in ("PARCEL", "ROAD"):
        q = {"service": "address", "request": "getAddress", "version": "2.0", "crs": "epsg:4326", "point": f"{u['lon']},{u['lat']}", "format": "json",
             "type": typ, "zipcode": "false", "simple": "false", "key": S.ENV.get("VWORLD_KEY", ""), "domain": "http://localhost"}
        try:
            d = S.get_json("https://api.vworld.kr/req/address?" + urllib.parse.urlencode(q), timeout=20)
        except Exception:
            continue
        res = d.get("response") or {}
        if res.get("status") == "OK":
            s = (res.get("result") or [{}])[0].get("structure") or {}
            return {"sido": s.get("level1", ""), "sgg": s.get("level2", ""), "dong": s.get("level4L") or s.get("level3", "")}
    return {}


SIDO = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주", "대전광역시": "대전", "울산광역시": "울산",
        "세종특별자치시": "세종", "경기도": "경기", "강원특별자치도": "강원", "강원도": "강원", "충청북도": "충북", "충청남도": "충남", "전북특별자치도": "전북",
        "전라북도": "전북", "전라남도": "전남", "전남광주특별시": "전남광주", "전남광주통합특별시": "전남광주",   # 2026-07-01 광주·전남 통합
        "경상북도": "경북", "경상남도": "경남", "제주특별자치도": "제주"}


def run_once(limit: int = 400) -> dict:
    if not S.ENV.get("VWORLD_KEY"):
        return {"skip": "키 없음"}
    try:
        ext = json.loads(EXT.read_text(encoding="utf-8"))
    except Exception:
        return {"skip": "목록 없음"}
    done = _load(); now = dt.datetime.now(); n = {"checked": 0, "road_yes": 0, "road_no": 0, "fail": 0}
    for u in ext:
        if not (u.get("needs_check") or u.get("needs_geo")):
            continue
        r = done.get(u["id"]) or {}
        if r.get("road") is not None or (u.get("needs_geo") and not u.get("needs_check") and r.get("region")):
            continue
        if r.get("checked") and now - dt.datetime.fromisoformat(r["checked"]) < dt.timedelta(hours=RETRY_H):
            continue
        if n["checked"] >= limit:
            break
        n["checked"] += 1
        road, rname = (True, "") if not u.get("needs_check") else road_check(u)
        w = where(u) if road is not False else {}
        rec = {"checked": now.isoformat(timespec="minutes"), "road": road if u.get("needs_check") else None}
        if w.get("sgg"):
            sido = SIDO.get(w.get("sido", ""), w.get("sido", ""))
            rec["region"] = " ".join(x for x in (sido, w["sgg"], w.get("dong", "")) if x)
            if u.get("needs_check"):
                place = " ".join(x for x in (w["sgg"].split()[-1], w.get("dong", "")) if x)
                rec["name"] = f"{place} {rname + ' ' if rname else ''}지하차도(이름 미상)".replace("  ", " ")
        if road is None:
            n["fail"] += 1
        elif road:
            n["road_yes"] += 1
        else:
            n["road_no"] += 1
        done[u["id"]] = rec
        time.sleep(0.15)
    with _lock:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        tmp = OUT.with_suffix(".tmp"); tmp.write_text(json.dumps(done, ensure_ascii=False, indent=0), encoding="utf-8"); tmp.replace(OUT)
    return n


def loop():
    time.sleep(90)                       # 서버가 뜬 직후 첫 계산과 겹치지 않게
    while True:
        try:
            run_once()
        except Exception:
            pass
        time.sleep(RETRY_H * 3600)
