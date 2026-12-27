"""지하차도 설정 읽기 — 시범 지점(data/underpasses.json: 하천 연계·검증 지점) + 수도권(data/metro_underpasses.json: 강우·수심 기반)

수도권 파일은 tasks/metro_build.py 가 만든다. 파일이 없으면 시범 지점만 쓴다. 파일 수정 시각이 바뀌면 다시 읽는다."""
from __future__ import annotations
import json
from pathlib import Path
from . import names as _nm

ROOT = Path(__file__).resolve().parent.parent
PILOT = ROOT / "data" / "underpasses.json"
NATIONAL = ROOT / "data" / "national_cfg.json"      # tasks/nat_build.py (전국, 실제 자료 기반 제원) — 있으면 이걸 씀
EXT = ROOT / "data" / "national_ext.json"        # 전국 확장(제원 추정, 등급 C)
GEOFIX = ROOT / "out" / "geofix.json"            # jamgi/geofix.py 가 확인한 결과(차도 여부·위치 이름)
METRO = ROOT / "data" / "metro_underpasses.json"         # 이전 수도권 목록(가정 제원)
SEOULFIX = ROOT / "out" / "seoul_add.json"         # jamgi/seoulfix.py 가 찾아 더한 서울 지하차도(+공식 이름으로 바꾼 곳)
_c: dict = {"key": None, "v": []}
_cs: dict = {"key": None, "v": []}


def _mt(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def strip_guessed(u: dict) -> dict:
    """서울 보강 지점의 제원에서 확인되지 않은 값을 뺀 복사본. 공식 값(jamgi/tiers._official_val 이 인정하는 것)만 남긴다."""
    from . import tiers
    g = u.get("geometry")
    if not isinstance(g, dict):
        return u
    keep = {f for f in ("width", "box_length", "clearance", "pump_capacity") if tiers._official_val(u, f) is not None}
    out = {k: g[k] for k in g if k in keep or k in ("assumed", "grade", "real", "len_fix")}
    out["sources"] = {k: x for k, x in (g.get("sources") or {}).items() if k in keep}
    return dict(u, geometry=out)


def load_all() -> list:
    """시범 지점 + 전국 지하차도 + 서울 보강분(복사본이 아니라 공유 목록 — 수정하지 말 것)."""
    base = load_base()
    key = (id(base), _mt(SEOULFIX))
    if _cs["key"] == key:
        return _cs["v"]
    try:
        add = json.loads(_nm.fix_text(SEOULFIX.read_text(encoding="utf-8"))) if SEOULFIX.exists() else {}
    except Exception:
        add = {}
    ren = add.get("renames") or {}
    out, seen = [], set()
    for u in base:
        if u.get("id") in ren and ren[u["id"]] and ren[u["id"]] != u.get("name"):
            u = dict(u, name=ren[u["id"]], old_name=u.get("name"), name_src="국토부 시설물안전법 현황(위치 대조)")
        out.append(u); seen.add(u.get("id"))
    import math
    pts = [(b["lat"], b["lon"]) for b in out if b.get("lat") is not None]

    def _near(la, lo, m=120):                     # 2026-11-19: 기본 목록에 이미 있는 곳(120m 안)이면 서울 보강분을 또 넣지 않는다
        c = math.cos(math.radians(la))
        return any(math.hypot((la - a) * 110540, (lo - b) * 111320 * c) <= m for a, b in pts)
    for sid, u in (add.get("sites") or {}).items():
        if sid in seen or u.get("lat") is None or not u.get("rain") or not u.get("geometry"):
            continue
        if _near(u["lat"], u["lon"]):
            continue
        v = {k: v for k, v in u.items() if not k.startswith("_")}
        v = strip_guessed(v)                       # 2026-11-25: 서버에 저장돼 있는 옛 기본값(폭 15m·박스 100m·깊이·면적·펌프 추정)은 읽을 때 지운다
        try:                                       # 2026-11-19: 국토부 터널현황 실제 제원으로 바꿈(jamgi/dims.py)
            from . import dims
            v = dims.apply(v, generic=("이름 미상" in v.get("name", "")) or v.get("name_src") == "지역명(이름 미상)")
        except Exception:
            pass
        out.append(v); seen.add(sid)
    try:                                           # 2026-11-20: 추정 길이를 공식 연장으로(jamgi/lenfix.py)
        from . import lenfix
        out = [lenfix.apply(u) for u in out]
    except Exception:
        pass
    _cs.update(key=key, v=out)
    return out


FIXES = ROOT / "data" / "site_fixes_20261124.json"


def _apply_fixes(lst: list) -> list:
    """2026-11-24 데이터 보정(충북 정보공개 회신 값 등). 값마다 출처가 들어 있다."""
    try:
        fx = json.loads(FIXES.read_text(encoding="utf-8")) if FIXES.exists() else {}
    except Exception:
        return lst
    out = []
    for u in lst:
        p = (fx.get("patch") or {}).get(u.get("id"))
        if p:
            u = dict(u); g = dict(u.get("geometry") or {})
            g.update(p.get("geometry") or {})
            gr = g.get("grade"); gr = dict(gr) if isinstance(gr, dict) else {}
            gr.update(p.get("grade") or {}); g["grade"] = gr
            sr = dict(g.get("sources") or {}); sr.update(p.get("sources") or {}); g["sources"] = sr
            g["assumed"] = True if g.get("assumed") else g.get("assumed")
            u["geometry"] = g; u.update(p.get("top") or {})
        out.append(u)
    have = {u.get("id") for u in out}
    for a in fx.get("add") or []:
        if a["id"] not in have:
            out.append(a)
    return out


def load_base() -> list:
    """서울 보강분을 빼고 읽은 목록(seoulfix 가 중복을 가릴 때 쓴다)."""
    ext = NATIONAL if NATIONAL.exists() else METRO
    key = (_mt(PILOT), _mt(ext), _mt(EXT), _mt(GEOFIX), str(ext))
    if _c["key"] == key:
        return _c["v"]
    out = []
    for p in (PILOT, ext, EXT):
        if p.exists():
            try:
                out += json.loads(_nm.fix_text(p.read_text(encoding="utf-8")))   # 관측소 이름의 옛 지역명(광주특별시 → 전남광주특별시)
            except Exception:
                pass
    try:
        fix = json.loads(GEOFIX.read_text(encoding="utf-8")) if GEOFIX.exists() else {}
    except Exception:
        fix = {}
    seen, uniq = set(), []
    for u in out:                                  # id 중복 방지
        if u.get("id") in seen:
            continue
        r = fix.get(u.get("id")) if (u.get("needs_check") or u.get("needs_geo")) else None
        if r:
            if u.get("needs_check") and r.get("road") is False:      # 차도가 아닌 것으로 확인 → 목록에서 뺀다
                continue
            u = dict(u)
            if r.get("region"):
                u["region"] = r["region"]
            if u.get("needs_check") and r.get("road") is True:
                u["needs_check"] = False
                if r.get("name"):
                    u["name"] = r["name"]
        seen.add(u.get("id")); uniq.append(u)
    uniq = _apply_fixes(uniq)
    _c.update(key=key, v=uniq)
    return uniq


def by_id() -> dict:
    return {u["id"]: u for u in load_all()}
