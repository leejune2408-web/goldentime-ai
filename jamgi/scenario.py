"""'만약 ~라면' 시나리오 계산. 예보가 아니다.

단계 판단(live, rainconf, riverwatch, safety, kmawarn, 알림)은 이 모듈을 부르지 않고, 이 모듈도 단계를 만들거나 바꾸지 않는다
(tests/preflight.py 에서 확인). 화면(web/scenario.html)과 /api/scenario 만 쓴다.

넣는 비는 실제 자료만 쓴다.
  · 설계강우: 가장 가까운 ASOS 관측소의 50년·100년 빈도 강우강도(data/idf_asos.json). 그 시간 동안 같은 세기로 넣는다(시간 분포는 정하지 않는다).
  · 기록 호우: data/scenario_rain.json (홍수통제소 10분 우량 원자료 하루치)
모르는 제원(유입 면적, 펌프)은 한 값으로 정하지 않고, 지금 입력 구조(jamgi/tiers.py)가 가진 범위의 양 끝으로 두 번 계산해 범위로 보여 준다.
제원이 확인되지 않은 지점은 계산하지 않는다(가정값으로 채우지 않는다).
하천에서 넘어오는 물은 계산하지 않는다(제방 높이·붕괴 폭 자료가 없다)."""
from __future__ import annotations
import dataclasses, json
from pathlib import Path
from . import design, tiers, shape3d
from .engine import Underpass, Thresholds, simulate

ROOT = Path(__file__).resolve().parent.parent
LABEL = "시나리오(예보 아님)"
AFTER_MIN = 180          # 비가 끝난 뒤 이어서 계산하는 시간(분)
DEPTHS = (("5cm", 0.05), ("15cm", 0.15), ("30cm", 0.30))


def _json(name):
    try:
        return json.loads((ROOT / "data" / name).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _idf_row(lat, lon):
    rows = [r for r in design._load() if r.get("lat") is not None and r.get("n60", 0) >= 20 and r.get("n10", 0) >= 20]
    return min(rows, key=lambda r: design.km((lat, lon), (r["lat"], r["lon"]))) if rows else None


def rain_options(u: dict) -> list:
    """고를 수 있는 비 목록: [{key, label, source, minutes, clock, series(10분 또는 설계강우 한 덩어리 mm/h)}]"""
    out = []
    r = _idf_row(u["lat"], u["lon"])
    if r:
        km = design.km((u["lat"], u["lon"]), (r["lat"], r["lon"]))
        for T in (50, 100):
            for dur in (60, 10):
                v = r.get(f"I{dur}_{T}")
                if v is None:
                    continue
                mm = v * dur / 60
                out.append({"key": f"design_{T}_{dur}", "kind": "설계강우",
                            "label": f"{T}년에 한 번 꼴 설계강우, {dur}분 동안 {mm:.0f}mm",
                            "source": f"ASOS {r['name']} 관측소({km:.0f}km), 관측 {r.get('n' + str(dur))}년으로 계산한 {T}년 빈도. {dur}분 동안 같은 세기로 넣어요",
                            "minutes": dur, "clock": False, "mmh": [(0.0, float(v)), (float(dur), 0.0)]})
    for key, x in (_json("scenario_rain.json").get("records") or {}).items():
        out.append({"key": key, "kind": "실제 기록 호우",
                    "label": f"{x['title']} 하루 비 {x['total_mm']:.0f}mm(1시간 최대 {x['max60_mm']:.0f}mm)",
                    "source": f"{x['gauge']} 10분 원자료. {x['note']}", "minutes": 1440, "clock": True,
                    "mmh": [(i * 10.0, v * 6) for i, v in enumerate(x["mm10"])] + [(1440.0, 0.0)]})
    return out


def _step(points):
    def f(t):
        v = 0.0
        for a, b in points:
            if a <= t + 1e-9:
                v = b
            else:
                break
        return v
    return f


def _when(m, clock):
    if m is None:
        return None
    if not clock:
        return f"비 시작 {int(round(m))}분 뒤"
    m = int(round(m))
    return ("다음 날 " if m >= 1440 else "") + f"{(m // 60) % 24:02d}:{m % 60:02d}"


def _run(geom: dict, rain: dict, pump_on: bool) -> dict:
    ok = {f.name for f in dataclasses.fields(Underpass)}
    g = {k: v for k, v in geom.items() if k in ok and k != "name"}
    if not pump_on:
        g["pump_capacity"] = 0.0
    up = Underpass(name="scenario", **g)
    r = simulate(up, _step(rain["mmh"]), rain["minutes"] + AFTER_MIN, th=Thresholds(), dt_s=30.0)
    first = {}
    for name, d in DEPTHS:
        first[name] = next((t for t, h in zip(r.t, r.depth) if h >= d), None)
    return {"first_min": first, "max_cm": round(max(r.depth) * 100, 1), "t": r.t, "depth": r.depth}


FRAMES = (("지금", 0), ("30분", 30), ("1시간", 60), ("2시간", 120))      # 3D 단추


def _frame_start(rain: dict) -> int:
    """3D 의 '지금'이 몇 분인가. 설계강우: 비를 넣기 시작할 때. 기록 호우: 그날 비가 가장 많이 온 2시간이 시작하는 때(앞서 내린 비는 계산에 들어 있음)"""
    if not rain["clock"]:
        return 0
    f = _step(rain["mmh"])
    return max(range(0, 1440 - 120 + 1, 10), key=lambda s: (sum(f(s + k) for k in range(0, 120, 10)), -s))


def _at(res: dict, minute: float) -> float:
    """그 시각의 수심(m)"""
    return next((h for t, h in zip(res["t"], res["depth"]) if t >= minute - 1e-6), res["depth"][-1])


def _cases(TR: dict, u: dict) -> list:
    """(이름, 빠른 쪽 제원, 느린 쪽 제원, 펌프 가동 여부, 설명)"""
    r = TR["display_range"]
    fast, slow = dict(r["fast"]), dict(r["slow"])
    pump = TR["inputs"].get("pump_capacity") or {}
    if not r["pump_known"]:
        ratio = tiers.pump_ratio()
        note = (f"펌프 용량을 몰라요. 이 화면에서만 지침 계산값의 {ratio.get('safe', 0):.1f}~{ratio.get('hi', 0):.1f}배 범위"
                f"(실제 펌프를 아는 {ratio.get('n')}곳)로 보여 줘요. 단계와 알림에는 이 값을 쓰지 않아요")
    else:
        note = f"펌프 용량은 {pump.get('grade')} 값이에요"
    return [("펌프 가동", fast, slow, True, note), ("펌프 정지", fast, slow, False, "펌프가 아예 안 돈다고 보고 계산했어요. 펌프 용량과 상관없어요")]


def run(u: dict, rain_key: str) -> dict:
    opts = rain_options(u)
    meta = [{k: v for k, v in o.items() if k != "mmh"} for o in opts]
    base = {"label": LABEL, "notice": "예보가 아니고, 지금 비나 지금 단계와 상관없는 가정 계산이에요. 단계와 알림에는 쓰지 않아요.", "rains": meta}
    rain = next((o for o in opts if o["key"] == rain_key), None)
    if rain is None:
        return base
    base["rain"] = {k: v for k, v in rain.items() if k != "mmh"}
    try:
        TR = shape3d.resolve(u)                      # 박스 길이를 모르던 곳은 화면용 값(data/shape3d.json)을 얹는다. 단계 계산과 상관없음
    except Exception:
        TR = None
    if not TR or not TR.get("display_range"):
        return dict(base, calc=False, why="이 지점은 제원이 확인되지 않아 계산하지 않아요(가정값으로 채우지 않아요)")
    rows = []
    start = _frame_start(rain)
    rate = _step(rain["mmh"])
    for name, fast, slow, on, note in _cases(TR, u):
        a, b = _run(fast, rain, on), _run(slow, rain, on)
        rows.append({"name": name, "note": note,
                     "frames": {side: [round(_at(res, start + m), 3) for _, m in FRAMES] for side, res in (("fast", a), ("slow", b))},
                     "fast": {"max_cm": a["max_cm"], "when": {k: _when(v, rain["clock"]) for k, v in a["first_min"].items()}},
                     "slow": {"max_cm": b["max_cm"], "when": {k: _when(v, rain["clock"]) for k, v in b["first_min"].items()}}})
    inputs = [{"label": v["label"], "value": v["value"], "low": v["low"], "high": v["high"], "unit": v["unit"], "grade": v["grade"]}
              for k, v in TR["inputs"].items() if k in ("width", "box_length", "slope", "catchment_area", "pump_capacity")]
    frame = {"labels": [x for x, _ in FRAMES], "rain_mmh": [round(float(rate(start + m)), 1) for _, m in FRAMES],
             "clock": [_when(start + m, True) for _, m in FRAMES] if rain["clock"] else None,
             "start_note": ("'지금'은 그날 비가 가장 많이 온 2시간이 시작하는 " + _when(start, True) + "이에요. 그 전에 내린 비도 계산에 들어 있어요") if rain["clock"] else "'지금'은 이 비를 넣기 시작할 때예요"}
    return dict(base, calc=True, rows=rows, inputs=inputs, calc_label=TR.get("calc_label"), frame=frame, shape_note=shape3d.note(u, TR),
                limits=["유입 면적 범위의 위쪽 끝에는 근거 없는 시험값(×1.3)이 들어 있어요",
                        "비가 내리는 즉시 모두 지하차도로 들어온다고 계산해요(흘러오는 시간과 빗물받이 효율은 넣지 않아요)",
                        "하천에서 넘어오는 물은 넣지 않아요",
                        f"비가 끝난 뒤 {AFTER_MIN}분까지만 계산해요"])


# ------------------------------------------------------------------ 만약 ~라면: 지점의 사실만 모은다
OSONG_RECORD = ["06:40 미호천교 계획홍수위(29.02m) 도달, 통제 요건 충족", "07:50경 임시제방 월류 시작", "08:09경 임시제방 붕괴", "08:27경 지하차도 유입 시작"]


def facts(u: dict, wl_station: dict | None, buf: dict | None) -> dict:
    """네 가지 '만약'에 대해 이 지점에서 아는 것과 모르는 것. 물의 양은 지어내지 않는다."""
    levees = sorted({x[0] for x in (buf or {}).get("levees", []) if x and x[0]})
    radius = ((_json("river_buffer.json").get("meta") or {}).get("radius_m"))
    if wl_station:
        th = [f"{n} {wl_station[k]}m" for n, k in (("관심", "att"), ("홍수주의보", "wrn"), ("홍수경보", "alm"), ("계획홍수위", "srs")) if wl_station.get(k) is not None]
        river = f"앱이 보는 수위 관측소: {wl_station.get('name')}" + (f" (관측소 수위 {', '.join(th)})" if th else "")
    else:
        river = "앱이 보는 하천 수위 관측소가 없어요. 위험이 없다는 뜻이 아니에요"
    lv = (f"반경 {radius}m 안 제방(자료에 있는 선): {', '.join(levees)}" if levees else f"반경 {radius}m 안에는 자료에 있는 제방 선이 없어요. 제방이 없다는 뜻이 아니에요")
    risk = f"바닥 높이 자료가 없어 외수 위험은 '{(buf or {}).get('outer_risk', '미확인')}'이에요"
    osong = {"title": "실제 기록: 오송 2023-07-15 (국무조정실 감찰 2023-07-28). 이 지점의 예측이 아니에요", "lines": OSONG_RECORD}
    return {
        "breach": {"title": "제방 붕괴", "calc": False, "why": "제방 높이, 무너지는 폭과 속도, 지하차도까지 거리의 자료가 없어 물을 계산하지 않아요",
                   "here": [lv, river, risk, "앱은 제방이 언제 무너질지 맞히지 않아요. 하천 수위가 높은지를 봐요"], "record": osong},
        "overflow": {"title": "하천 월류", "calc": False, "why": "하천 둑의 높이와 지하차도 바닥 높이 자료가 없어 넘어오는 물을 계산하지 않아요",
                     "here": [river, risk, "앱의 하천 규칙: 홍수경보 수위를 넘어 오르면 '우회 권장', 계획홍수위에 닿거나 지금 속도로 60분 안에 닿으면 '진입 자제 권고'"], "record": osong},
        "pump": {"title": "펌프 정지", "calc": True, "why": "아래 '극한 호우를 넣어 보기' 표의 '펌프 정지' 줄이 이 경우예요",
                 "here": ["앱은 펌프가 도는지 알 수 없어요. '배수가 안 돼요' 제보가 모이면 펌프 정지 조건으로 다시 계산해요"], "record": None},
        "gate": {"title": "수문 폐쇄", "calc": False, "why": "수문 상태와 닫혔을 때 물이 어디로 얼마나 넘치는지의 자료가 없어 계산하지 않아요",
                 "here": ["앱은 수문 상태를 받지 않아요. 이런 침수는 비 계산으로 미리 알 수 없고 하천과 현장 관측이 필요해요"],
                 "record": {"title": "보고값: 평택 세교 2024-07-18 (계측값 아님, 시각은 대략). 이 지점의 예측이 아니에요",
                            "lines": ["도일천 수문 폐쇄 뒤 농경지가 넘쳤다고 보고됨", "08:30 펌프 4대 가동", "09:35 약 15cm", "10:00 완전 침수"]}},
    }
