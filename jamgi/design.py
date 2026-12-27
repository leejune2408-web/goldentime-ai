"""국토부 「도로 배수시설 설계 및 관리지침」(2025.02) 6장 기준으로 지하차도 배수 규모를 추정한다.

- 설계빈도: 일반 50년, 하천 주변·저지대·침수위험지역 100년 (표 3.2.1)
- 유입량: 합리식 Q = C·I·A (식 3.3.1). C 는 아스팔트 포장 0.70~0.95 중 0.9
- I: 도달시간 10분(유입시간 산정이 어려울 때 쓰는 표준값) 강우강도 — data/idf_asos.json(기상청 ASOS 연최대치 굼벨 적합)
- 펌프: 각 펌프는 유입량의 50% 이하로 여러 대 + 예비 1대 이상(6.3) → 예비를 뺀 합계가 설계 유입량을 감당한다고 본다
실제 펌프 용량이 아니라 '지침대로 설계됐다면'의 추정값이다. 화면·문서에는 '지침 기준 추정'으로 표시한다."""
from __future__ import annotations
import json, math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IDF = ROOT / "data" / "idf_asos.json"
C_PAVE = 0.9
# 실제 보정: 오송 궁평2(청주 100년 빈도 10분 195mm/h, 집수 15,330㎡ → 지침 추정 0.75㎥/s) 실제 펌프는 4대×3톤/분=0.20㎥/s(기고 기준).
# 실제 펌프가 지침 추정의 약 27%라, 경보가 늦어지지 않도록(안전 쪽) 운영값은 지침 추정×0.27 을 쓴다. 근거 1건이라 자료가 늘면 다시 맞춘다.
REAL_RATIO = 0.27
_idf: list | None = None


def _load():
    global _idf
    if _idf is None:
        _idf = json.loads(IDF.read_text(encoding="utf-8")) if IDF.exists() else []
    return _idf


def km(a, b):
    return math.hypot((a[0] - b[0]) * 110.54, (a[1] - b[1]) * 111.32 * math.cos(math.radians(a[0])))


def intensity(lat: float, lon: float, T: int = 50):
    """가장 가까운 ASOS 관측소의 T년 빈도 10분 강우강도(mm/h). 10분 값이 없으면 60분 값으로 대신하고 표시."""
    rows = [r for r in _load() if r.get("lat") is not None and r.get("n10", 0) >= 20]   # 기록 20년 미만 관측소는 빼고(광양 15년 → 396mm/h 같은 튐 방지)
    if not rows:
        return None
    r = min(rows, key=lambda x: km((lat, lon), (x["lat"], x["lon"])))
    v = r.get(f"I10_{T}")
    basis = "10분"
    if v is None:
        v, basis = r.get(f"I60_{T}"), "60분(10분 자료 부족)"
    if v is None:
        return None
    return {"I": float(v), "T": T, "stn": r["name"], "km": round(km((lat, lon), (r["lat"], r["lon"])), 1), "dur": basis}


def pump_design(catchment_m2: float, lat: float, lon: float, near_river: bool = False):
    """지침대로 설계됐다면의 펌프 합계 용량(m³/s, 예비 제외)과 근거."""
    T = 100 if near_river else 50
    i = intensity(lat, lon, T)
    if not i:
        return None
    q = C_PAVE * i["I"] * catchment_m2 / 3.6e6
    return {"pump_capacity": round(q * REAL_RATIO, 3), "pump_guideline": round(q, 3), "design_T": T, "design_I": i["I"], "idf_stn": i["stn"], "idf_km": i["km"], "idf_dur": i["dur"],
            "C": C_PAVE, "basis": f"국토부 도로배수지침(2025) {T}년 빈도 · {i['stn']} 관측소 {i['dur']} {i['I']:.0f}mm/h · 합리식 {q:.2f}㎥/s × 오송 실측 보정 {REAL_RATIO}"}
