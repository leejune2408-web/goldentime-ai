"""'만약' 3D와 시나리오 화면에만 쓰는 모양 값 (2026-11-26). 값과 출처는 data/shape3d.json.

공개 단계 계산(live 가 부르는 tiers.resolve)에는 넣지 않는다. 지점 목록(u["geometry"])도 바꾸지 않고, 화면용 계산을 할 때만 복사본에 얹는다.
부르는 곳: jamgi/estimate.py(화면의 '만약 펌프가 멈추면'), jamgi/scenario.py(시나리오), 서버의 3D·입력 값 표 응답. 단계·알림 코드는 부르지 않는다(tests/preflight.py).
등급: '공식'(공개 목록의 연장) 또는 '지도 측정'(지도에 그려진 지하 구간의 길이를 잰 값). 박스 연장이 이미 공식·등록이면 아무것도 바꾸지 않는다."""
from __future__ import annotations
import json, math
from pathlib import Path
from . import tiers

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "data" / "shape3d.json"
FILL = ROOT / "data" / "fill78.json"
G_MAP = "지도 측정"
NEAR_M = 30.0                       # 서버의 서울 보강 목록은 따로 만들어지므로, 번호가 같아도 위치가 이만큼 안일 때만 같은 곳으로 본다
_mem = {"v": None}
_fill = {"v": None}


def _data() -> dict:
    if _mem["v"] is None:
        try:
            _mem["v"] = json.loads(FILE.read_text(encoding="utf-8"))
        except Exception:
            _mem["v"] = {}
    return _mem["v"]


def lookup(u: dict) -> dict | None:
    r = (_data().get("sites") or {}).get(u.get("id"))
    if not r or u.get("lat") is None:
        return None
    d = math.hypot((u["lat"] - r["lat"]) * 110540, (u["lon"] - r["lon"]) * 111320 * math.cos(math.radians(r["lat"])))
    return r if d <= NEAR_M else None


def filled(u: dict) -> dict:
    """data/fill78.json(공개 자료로 채운 값) 가운데 이 지점 것. 번호와 위치가 함께 맞을 때만."""
    if _fill["v"] is None:
        try:
            _fill["v"] = json.loads(FILL.read_text(encoding="utf-8")).get("sites") or {}
        except Exception:
            _fill["v"] = {}
    r = _fill["v"].get(u.get("id"))
    if not r or u.get("lat") is None:
        return {}
    d = math.hypot((u["lat"] - r["lat"]) * 110540, (u["lon"] - r["lon"]) * 111320 * math.cos(math.radians(r["lat"])))
    return r if d <= NEAR_M else {}


def resolve(u: dict, TR: dict | None = None) -> dict:
    """화면용 입력 구조. 단계 계산이 켜지는 곳(펌프까지 확인)은 그대로 돌려준다. 나머지에만, 비어 있는 칸을
    data/fill78.json(공개 자료)과 data/shape3d.json(3D 용 길이)의 값으로 얹어 다시 푼다. 얹은 것은 TR["shape"], TR["filled"] 에 남긴다."""
    TR = TR or tiers.resolve(u)
    if TR.get("ok"):
        return TR
    inp = TR["inputs"]

    def known(k):
        v = inp.get(k) or {}
        return v.get("value") is not None and v.get("grade") in ("공식", "등록")
    f, r = filled(u), lookup(u)
    add = {}                                      # 칸 → (값, 보여 줄 등급, 출처)
    if not known("box_length"):
        x = f.get("box_length")
        if x:
            add["box_length"] = (x["value"], x["grade"], x["source"])
        elif r:
            add["box_length"] = (r["box_length"], r["grade"], r["source"])
    if not known("width"):
        x = f.get("width")
        if x:
            add["width"] = (x["value"], x["grade"], x["source"] + " " + x["method"])
        elif r and r.get("width") is not None:
            add["width"] = (r["width"], G_MAP, r.get("width_note") or r["source"])
    area = f.get("area") if not known("catchment_area") else None
    if not add and not area:
        return TR
    g = dict(u.get("geometry") or {})
    grade = dict(g.get("grade") or {}) if isinstance(g.get("grade"), dict) else {}
    src = dict(g.get("sources") or {})
    for k, (v, _, sr) in add.items():
        g[k], grade[k], src[k] = v, "공식", sr          # tiers 가 값을 쓰게 하는 표시. 보여 줄 등급은 아래에서 되돌려 적는다
    g["grade"], g["sources"] = grade, src
    out = tiers.resolve(dict(u, geometry=g))
    for k, (v, gr, sr) in add.items():
        if k in out["inputs"] and out["inputs"][k]["value"] is not None:
            out["inputs"][k] = dict(out["inputs"][k], grade=gr, source=sr)
    rng = out.get("display_range")
    if area and rng:                                  # 지하차도 노면 면적(주변 유역 아님): '만약'과 시나리오의 유입 면적으로 쓴다
        rng = {**rng, "slow": dict(rng["slow"], catchment_area=area["value"]), "fast": dict(rng["fast"], catchment_area=area["value"])}
        a = dict(out["inputs"].get("catchment_area") or {"label": "빗물이 모이는 면적", "unit": "㎡"})
        a.update(value=area["value"], low=None, high=None, grade=area["grade"], source=area["source"] + " " + area["method"])
        out = dict(out, display_range=rng, inputs={**out["inputs"], "catchment_area": a})
    mark = dict(out, filled=sorted(add) + (["area"] if area else []))
    if r and add.get("box_length", (None, None, None))[2] == r["source"]:
        mark["shape"] = r
    return mark


def note(u: dict, TR: dict) -> str:
    """3D 아래에 보여 줄 모양 설명 한 줄(없으면 빈 글)"""
    parts = []
    r = TR.get("shape")
    if r:
        parts.append("박스 길이는 지도에 그려진 지하 구간을 잰 값이에요(지도 © OpenStreetMap 기여자)" if r["grade"] == G_MAP else "박스 길이는 공개 목록의 연장 값이에요")
    if "area" in (TR.get("filled") or []):
        parts.append("빗물이 모이는 면적은 지하차도 노면만 넣은 값이에요(주변 땅에서 오는 물은 빠져 있어요)")
    if (TR["inputs"].get("width") or {}).get("value") is None:
        parts.append("폭은 확인되지 않아 그림의 폭은 실제와 달라요")
    return ". ".join(parts)
