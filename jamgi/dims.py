"""실제 제원 조회(2026-11-19) — 국토부 전국터널현황(2025-12-31) 지하차도 기록으로 서버가 더한 지점(서울 보강분 등)의 제원을 바꾼다.

data/real_dims.json 은 tasks 쪽 dims_build.py 가 만든다(national_cfg·national_ext 는 이미 바꿔 둠).
규칙: 이름이 같고 1.5km 안이면 그 기록, 이름이 임시(도로명·이름 미상)면 150m 안 가장 가까운 기록.
출처 등급(geometry.grade): 공식 / 역산 / 가정. 화면에는 출처 문장(geometry.sources)과 함께 보여 준다."""
from __future__ import annotations
import json, math, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data" / "real_dims.json"
SRC = "국토부 전국터널현황 2025-12-31"
_rows: list | None = None
_memo: dict = {}


def norm(n) -> str:
    n = re.sub(r"\(.*?\)", "", str(n or ""))
    n = re.sub(r"\s+", "", n)
    n = re.sub(r"제(\d)", r"\1", n)
    n = re.sub(r"(지하차도|지하도로|지하도|차도|굴다리|상행|하행)$", "", n)
    return re.sub(r"(지하차도|지하도|차도)", "", n)


def km(a1, o1, a2, o2) -> float:
    return math.hypot((a1 - a2) * 110.54, (o1 - o2) * 111.32 * math.cos(math.radians(a1)))


def rows() -> list:
    global _rows
    if _rows is None:
        try:
            d = json.loads(PATH.read_text(encoding="utf-8"))
            _rows = d.get("rows") or []
            for r in _rows:
                r["nm"] = norm(r["name"])
        except Exception:
            _rows = []
    return _rows


def lookup(name: str, lat: float, lon: float, generic: bool = False):
    """(기록, 이름 일치 여부) 또는 (None, False)"""
    nm = norm(name)
    best = None
    for r in rows():
        d = km(r["lat"], r["lon"], lat, lon)
        if d > 1.5:
            continue
        ok = bool(nm) and r["nm"] == nm
        if ok or (generic and d <= 0.15):
            k = (0 if ok else 1, d)
            if best is None or k < best[0]:
                best = (k, r)
    return (best[1], best[0][0] == 0) if best else (None, False)


def apply(u: dict, generic: bool = False) -> dict:
    """제원이 가정값인 지점에 실제 기록이 있으면 바꾼 복사본을 돌려준다(없으면 그대로)."""
    key = (u.get("id"), u.get("name"), u.get("lat"), u.get("lon"))
    if key in _memo:
        return _memo[key]
    out = u
    try:
        g0 = u.get("geometry") or {}
        if g0.get("grade") or u.get("lat") is None:
            _memo[key] = u
            return u
        r, name_ok = lookup(u.get("name", ""), u["lat"], u["lon"], generic)
        if r:
            g = dict(g0); src = dict(g.get("sources") or {}); grade = {}
            for f, v, unit in (("width", r.get("width"), "폭"), ("box_length", r.get("len"), "연장")):
                if v:
                    g[f] = min(float(v), 1500.0); src[f] = f"{SRC} {unit} {v:.1f}m"; grade[f] = "공식"
                else:
                    grade[f] = "가정"
            if r.get("height"):
                g["clearance"] = float(r["height"]); src["clearance"] = f"{SRC} 높이 {r['height']:.1f}m"; grade["clearance"] = "공식"
            else:
                grade["clearance"] = "가정"
            # 2026-11-25: 깊이(높이+1.5m)·유입 면적(×1.3)·펌프 추정값은 만들지 않는다
            g.update(grade=grade, sources=src, assumed=True,
                     real={"official_name": r["name"], "height": r.get("height"), "year": int(r["year"]) if r.get("year") else None,
                           "lanes": int(r["lanes"]) if r.get("lanes") else None, "org": r.get("org"), "road": r.get("road"),
                           "dist_m": round(km(r["lat"], r["lon"], u["lat"], u["lon"]) * 1000), "name_match": name_ok})
            out = dict(u, geometry=g)
            if generic and not name_ok:
                out.update(old_name=u.get("name"), name=r["name"].replace(" ", ""), name_src=f"{SRC}(150m 안 위치 대조)")
    except Exception:
        out = u
    _memo[key] = out
    return out
