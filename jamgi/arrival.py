"""도달시간(유입 지연)·빗물받이 효율 — 새 함수 모음. 기존 engine.simulate·live 는 이 파일을 쓰지 않는다(연결 안 함, 검증용).

· 도달시간 Tc : Kirpich 식  Tc[분] = 0.0195 · L^0.77 · S^-0.385   (L 유역 길이 m, S 평균 경사 m/m)
  유역 길이·경사 자료가 없는 지점은 값을 만들지 않고 '미확인(범위)'로 두고 범위로 계산한다.
    L 하한 = 도로를 따라 입구에서 최저점까지 거리 = (박스 연장 + 2×램프 길이)/2   (램프 길이 = 내공 높이 ÷ 법정 경사)
    L 상한 = L 하한 + √(유입 면적 상한)   (도로 밖 노면에서 도로까지 흘러오는 거리를 정사각형 유역으로 본 값)
    S = 낙차(내공 높이) ÷ L
· 빗물받이 효율 η : 자료 없음 → 범위 시험값 0.5~1.0 (근거 없는 시험 범위). 유입량 = η·C·i·A.
· 지연 유입 : 시간-면적법. 비 세기를 Tc 동안 이동평균한 값을 유역 전체가 내는 유입으로 본다(선형으로 면적이 늘어나는 유역).
"""
from __future__ import annotations
import math

EFF_RANGE = (0.5, 1.0)


def kirpich_min(L_m: float, S: float) -> float:
    return 0.0195 * (L_m ** 0.77) * (S ** -0.385)


def tc_range(box_length: float, clearance: float, slope: float, area_high: float) -> tuple:
    """(Tc 하한, Tc 상한) 분. 입력은 모두 jamgi.tiers 가 낸 값(공식·법정 상한 안전값·범위 상한)."""
    ramp = clearance / slope
    l_lo = (box_length + 2 * ramp) / 2
    l_hi = l_lo + math.sqrt(max(area_high, 0.0))
    return kirpich_min(l_lo, clearance / l_lo), kirpich_min(l_hi, clearance / l_hi)


def tc_from_tiers(TR: dict):
    """tiers.resolve 결과에서 (Tc 하한, Tc 상한). 계산할 수 없으면 None."""
    if not TR or not TR.get("ok"):
        return None
    g, s = TR["general"], TR["safe"]
    return tc_range(g["box_length"], g["clearance"], g["slope_in"], s["catchment_area"])


def delayed(rain, steps: int):
    """rain(리스트·배열)을 steps 칸 이동평균(과거 쪽). steps<=1 이면 그대로."""
    import numpy as np
    x = np.nan_to_num(np.asarray(rain, dtype=np.float64))
    if steps <= 1:
        return x
    c = np.concatenate([[0.0], np.cumsum(x)])
    out = np.empty_like(x)
    for i in range(len(x)):
        a = max(0, i + 1 - steps)
        out[i] = (c[i + 1] - c[a]) / steps
    return out


def area_weights(tc_min: float, step_min: float = 10.0):
    """시간-면적법 가중치 w[j]: 'j칸 전에 내린 비'가 이번 칸 유입에 차지하는 비율. 비는 한 칸 안에서 일정하다고 본다.
    Tc 가 한 칸(10분)보다 짧아도 지연이 0 으로 사라지지 않는다. 합은 1, Tc=0 이면 [1]."""
    import numpy as np
    if tc_min <= 1e-9:
        return np.array([1.0])
    n = 2000
    tau = (np.arange(n) + 0.5) / n * step_min               # 이번 칸 [0, step] 안의 시각들
    J = int(math.ceil(tc_min / step_min)) + 1
    w = np.empty(J)
    for j in range(J):
        a, b = -j * step_min, -(j - 1) * step_min           # j칸 전 비가 내린 구간
        overlap = np.clip(np.minimum(tau, b) - np.maximum(tau - tc_min, a), 0.0, None)
        w[j] = overlap.mean() / tc_min
    return w[: max(1, int(np.nonzero(w > 1e-12)[0].max()) + 1)]


def lead_with_arrival(rain_mm, kq: float, pump: float, v_thr: float, w=None, horizon: int = 18, step_min: float = 10.0):
    """도달시간을 반영한 (저류량 V[㎥], 5cm 까지 남은 분(최대 180)). rain_mm: 한 여름처럼 이어진 10분 강우(mm) 배열.
    kq = η·C·A/3.6e6 (비 mm/h → ㎥/s). 예측은 '앞으로 비가 최근 60분 평균으로 계속된다' + 이미 내렸지만 아직 도착하지 않은 물까지 흘려 보낸다.
    각 시각의 값은 그 시각까지의 비만 쓴다. w=[1] 이면 도달시간을 반영하지 않은 계산과 같다."""
    import numpy as np
    r = np.nan_to_num(np.asarray(rain_mm, dtype=np.float64))
    n = len(r)
    w = np.array([1.0]) if w is None else np.asarray(w, dtype=np.float64)
    J = len(w)
    sec = step_min * 60.0
    per_h = 60.0 / step_min                                   # mm/칸 → mm/h
    q_in = np.convolve(r, w)[:n]
    S = np.cumsum((kq * q_in * per_h - pump) * sec)
    V = S - np.minimum.accumulate(np.minimum(S, 0.0))
    c = np.concatenate([[0.0], np.cumsum(r)])
    lo = np.maximum(np.arange(n) + 1 - 6, 0)
    m6 = (c[1:] - c[lo]) / 6.0
    lead = np.where(V >= v_thr, 0.0, 180.0)
    done = V >= v_thr
    cur = V.copy()
    done_w = 0.0
    for m in range(1, horizon + 1):
        done_w += w[m - 1] if m - 1 < J else 0.0              # 앞으로 올 비(m6) 중 m번째 칸에 도착하는 몫
        inflow = done_w * m6
        for j in range(m, J):                                 # 이미 내린 비 가운데 아직 도착 중인 몫
            shift = j - m
            past = r if shift == 0 else np.concatenate([np.zeros(shift), r[:-shift]])
            inflow = inflow + w[j] * past
        nxt = np.maximum(cur + (kq * inflow * per_h - pump) * sec, 0.0)
        hit = (~done) & (nxt >= v_thr)
        if hit.any():
            frac = (v_thr - cur[hit]) / np.maximum(nxt[hit] - cur[hit], 1e-12)
            lead[hit] = np.minimum((m - 1 + frac) * step_min, 180.0)
            done |= hit
        cur = nxt
    return V, lead
