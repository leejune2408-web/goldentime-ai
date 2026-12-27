"""
골든타임 AI — 지하차도 침수 선제통제 수리 엔진 (v0)

지하차도 1곳에 대해
  (1) 빗물 유입   : 합리식 Q = C·i·A
  (2) 하천 월류   : 광정위어 Q = Cd·B·H^1.5 (제방/임시제방 마루 초과 수두)
  (3) 배수펌프    : 정격 용량, 펌프실 침수 수심 이상이면 정지
  (4) 저류        : 종단 기하(양쪽 램프 + 평탄 박스부)로 만든 수위-용적 관계
를 시간 적분해서 최저점 수심 h(t)를 구하고,
  - T_통제 : 통제 기준 수심 도달 시각
  - T_위험 : 차량 운행 위험 수심 도달 시각
  - T_월류 : 하천 수위가 제방 마루를 넘는 시각 (지하차도가 아직 말라 있어도 위험의 출발점)
을 계산한다.

외부 의존성 없음(표준 라이브러리만) — 어느 PC에서나 그대로 돈다.
모든 입력 수치는 출처 등급(공식·등록·법정 상한 안전값·미확인(범위))과 함께 넣을 것(jamgi/tiers.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import sqrt
from typing import Callable, Optional

# ---------------------------------------------------------------- 제원


@dataclass
class Underpass:
    """지하차도 제원. 단위: m, m³/s"""
    name: str
    width: float                 # 차도 내부 폭
    box_length: float            # 최저부 평탄(박스) 구간 길이
    slope_in: float              # 진입 램프 경사 (예: 0.06 = 6%)
    slope_out: float             # 진출 램프 경사
    portal_depth: float          # 입구(지반) ~ 최저점 높이차 = 이 수심이면 입구까지 물이 참
    clearance: float = 4.5       # 박스부 내공 높이(천장). 넘으면 박스부는 만수
    catchment_area: float = 0.0  # 지하차도로 빗물이 모이는 면적 (램프 노면 + 주변), m²
    runoff_coef: float = 0.9     # 유출계수 C (포장면 0.85~0.95)
    pump_capacity: float = 0.0   # 배수펌프 총 정격 용량 m³/s
    pump_fail_depth: float = 1.0  # 이 수심 이상이면 펌프 정지(펌프실 침수). 자료 없음, 0.5~2.0m 범위에서 5cm·15cm 시각은 같음
    lat: Optional[float] = None
    lon: Optional[float] = None
    source: str = ""             # 제원 출처

    # 수심 h(최저점 기준) → 저류 용적 V
    def volume(self, h: float) -> float:
        if h <= 0:
            return 0.0
        W, L = self.width, self.box_length
        hb = min(h, self.clearance)
        # 박스부: 천장까지만 채워짐
        v_box = W * L * hb
        # 램프부: 수면이 램프를 따라 h/s 만큼 올라감 → 삼각형 단면 누적
        v_ramp = W * (h * h) / 2 * (1 / self.slope_in + 1 / self.slope_out)
        return v_box + v_ramp

    def depth(self, V: float) -> float:
        """용적 → 수심 (이분법, 단조 증가)"""
        if V <= 0:
            return 0.0
        lo, hi = 0.0, max(self.portal_depth, self.clearance) * 3
        for _ in range(60):
            mid = (lo + hi) / 2
            if self.volume(mid) < V:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2

    @property
    def full_volume(self) -> float:
        return self.volume(self.portal_depth)


@dataclass
class VBottomUnderpass(Underpass):
    """안전 쪽 보조 계산용: 박스 바닥이 가운데 최저점으로 모이는 V자(양쪽 기울기 floor_slope). 수심 h 는 최저점 기준.
    바닥 기울기는 자료가 없어 0.3%·0.5%·2% 범위로만 쓰고 어느 값이 맞는다고 말하지 않는다. 단독으로 통제 단계를 올리지 않는 '주의(보조)' 신호 전용."""
    floor_slope: float = 0.005

    def volume(self, h: float) -> float:
        if h <= 0:
            return 0.0
        W, L, sf = self.width, self.box_length, self.floor_slope
        H0 = sf * L / 2
        ramp = 1 / self.slope_in + 1 / self.slope_out
        if h <= H0:
            return W * h * h / sf
        hb = min(h, self.clearance)
        return W * (L * hb - sf * L * L / 4) + W * (h - H0) ** 2 / 2 * ramp


@dataclass
class Levee:
    """지하차도 쪽으로 넘칠 수 있는 제방(또는 임시제방)."""
    crest_elev: float            # 제방 마루 표고 (하천 수위와 같은 기준면), m
    overflow_width: float        # 월류/유실 폭 B, m
    weir_coef: float = 1.7       # 광정위어 계수 (SI, m^0.5/s)
    reach_fraction: float = 1.0  # 넘친 물 중 지하차도 입구로 가는 비율 (지형 자료 없음)
    travel_min: float = 0.0      # 제방 → 지하차도 입구 도달 시간, 분
    breach_rate: float = 0.0     # 월류 시작 후 제방 마루가 깎이는 속도 m/분 (0 = 붕괴 없음, 흙 임시제방은 >0)
    breach_floor: Optional[float] = None  # 붕괴가 멈추는 표고 (보통 제방 기초면)
    label: str = "제방 마루"     # 판단 문구에 쓰는 기준 이름 (실시간에서 계획홍수위를 기준으로 쓸 때 변경)
    source: str = ""

    def crest_at(self, t: float, t_overtop: Optional[float]) -> float:
        if t_overtop is None or self.breach_rate <= 0:
            return self.crest_elev
        floor = self.breach_floor if self.breach_floor is not None else self.crest_elev
        return max(floor, self.crest_elev - self.breach_rate * (t - t_overtop))


@dataclass
class Thresholds:
    control_depth: float = 0.05   # 통제 기준 수심 — 2026.5 발표 '5cm 차도 통제' 기준 (지자체별 확인)
    danger_depth: float = 0.30    # 차량 운행 위험 수심 (근거 자료 없음: 일반 승용차 하부·배기구 침수 수준. 단계 판정에는 쓰이지 않음)
    freeboard_watch: float = 1.0  # 제방 여유고가 이 값 미만이면 '관심'
    freeboard_ready: float = 0.5  # 이 값 미만이면 '통제준비'


# ---------------------------------------------------------------- 입력 시계열

Series = Callable[[float], float]   # t(분) → 값


def step_series(points: list[tuple[float, float]]) -> Series:
    """[(t분, 값), ...] 을 선형 보간하는 함수로. 범위 밖은 끝값 유지."""
    pts = sorted(points)

    def f(t: float) -> float:
        if t <= pts[0][0]:
            return pts[0][1]
        for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
            if t <= t1:
                return v0 + (v1 - v0) * (t - t0) / (t1 - t0) if t1 > t0 else v1
        return pts[-1][1]
    return f


# ---------------------------------------------------------------- 시뮬레이션


@dataclass
class Result:
    t: list[float] = field(default_factory=list)          # 분
    depth: list[float] = field(default_factory=list)      # m
    q_rain: list[float] = field(default_factory=list)     # m³/s
    q_levee: list[float] = field(default_factory=list)    # m³/s
    q_pump: list[float] = field(default_factory=list)     # m³/s
    stage: list[float] = field(default_factory=list)      # 하천 수위
    t_overtop: Optional[float] = None
    t_control: Optional[float] = None
    t_danger: Optional[float] = None
    t_full: Optional[float] = None

    def summary(self) -> dict:
        return {k: getattr(self, k) for k in ("t_overtop", "t_control", "t_danger", "t_full")} | {
            "max_depth": max(self.depth) if self.depth else 0.0}


def simulate(up: Underpass, rain_mmhr: Series, t_end: float, *,
             levee: Optional[Levee] = None, stage: Optional[Series] = None,
             th: Thresholds = Thresholds(), dt_s: float = 10.0, t0: float = 0.0,
             h0: float = 0.0) -> Result:
    """t0 ~ t_end(분) 구간을 dt_s 초 간격으로 적분."""
    r = Result()
    V = up.volume(h0)
    lag_buf: list[tuple[float, float]] = []   # (도달 시각, 유량)
    t = t0
    while t <= t_end + 1e-9:
        h = up.depth(V)
        # (1) 빗물
        q_rain = up.runoff_coef * rain_mmhr(t) * up.catchment_area / 3.6e6
        # (2) 하천 월류 → travel_min 뒤 도달
        q_lev_src, s = 0.0, None
        if levee and stage:
            s = stage(t)
            if r.t_overtop is None and s > levee.crest_elev:
                r.t_overtop = t
            head = s - levee.crest_at(t, r.t_overtop)
            if head > 0:
                q_lev_src = levee.weir_coef * levee.overflow_width * head ** 1.5 * levee.reach_fraction
            lag_buf.append((t + levee.travel_min, q_lev_src))
        q_lev = 0.0
        while lag_buf and lag_buf[0][0] <= t + 1e-9:
            q_lev = lag_buf.pop(0)[1]
        # (3) 펌프
        q_pump = up.pump_capacity if h < up.pump_fail_depth else 0.0
        # 기록
        r.t.append(t); r.depth.append(h); r.q_rain.append(q_rain)
        r.q_levee.append(q_lev); r.q_pump.append(min(q_pump, (V / dt_s) + q_rain + q_lev))
        r.stage.append(s if s is not None else float("nan"))
        if r.t_control is None and h >= th.control_depth:
            r.t_control = t
        if r.t_danger is None and h >= th.danger_depth:
            r.t_danger = t
        if r.t_full is None and h >= up.portal_depth:
            r.t_full = t
        # (4) 저류 갱신
        V = max(0.0, V + (q_rain + q_lev - q_pump) * dt_s)
        V = min(V, up.full_volume * 1.0001)  # 입구 넘으면 지하차도는 이미 만수
        t += dt_s / 60
    return r


# ---------------------------------------------------------------- 판단 (권고)

LEVELS = ["정상", "관심", "주의", "통제준비", "즉시통제"]


@dataclass
class Advice:
    level: str
    reasons: list[str]
    lead_control_min: Optional[float]   # 지금부터 통제 기준 도달까지 남은 분 (예측)
    lead_danger_min: Optional[float]
    freeboard: Optional[float]


def advise(up: Underpass, now_min: float, forecast: Result, *,
           levee: Optional[Levee] = None, stage_now: Optional[float] = None,
           th: Thresholds = Thresholds()) -> Advice:
    """
    핵심 아이디어: 지하차도 수심만 보면 제방 월류형 사고(오송)는 선행시간이 '0'이다
    (마른 상태 → 수 분 만에 만수). 그래서 두 개의 트리거를 함께 본다.
      A. 수심 트리거  : 예측 수심이 통제 기준에 도달하기까지 남은 시간
      B. 상류 트리거  : 하천 수위의 제방 여유고 + 예측 월류 시각
    둘 중 더 이른 쪽으로 권고한다.
    """
    reasons: list[str] = []
    lead_c = (forecast.t_control - now_min) if forecast.t_control is not None else None
    lead_d = (forecast.t_danger - now_min) if forecast.t_danger is not None else None
    fb = (levee.crest_elev - stage_now) if (levee and stage_now is not None) else None
    lead_ot = (forecast.t_overtop - now_min) if forecast.t_overtop is not None else None

    score = 0
    # A. 수심
    if lead_c is not None:
        if lead_c <= 0:
            score = max(score, 4); reasons.append("지금 출동 준비 기준 수심(5cm) 넘음(물 계산, 보조 신호)")
        elif lead_c <= 30:
            score = max(score, 4); reasons.append(f"{lead_c:.0f}분 뒤 출동 준비 기준 수심 도달 예측(물 계산, 보조 신호)")
        elif lead_c <= 60:
            score = max(score, 3); reasons.append(f"{lead_c:.0f}분 뒤 출동 준비 기준 수심 도달 예측(물 계산, 보조 신호)")
        else:
            score = max(score, 2); reasons.append(f"{lead_c:.0f}분 뒤 출동 준비 기준 수심 도달 예측(물 계산, 보조 신호)")
    # B. 상류
    if fb is not None:
        if fb <= 0:
            score = max(score, 4); reasons.append(f"하천 수위가 {levee.label} 이상 (초과 {max(0.0, -fb):.2f}m)")
        elif lead_ot is not None and lead_ot <= 60:
            score = max(score, 4); reasons.append(f"{lead_ot:.0f}분 뒤 {levee.label} 도달 예측" + (" — 월류 시 수 분 내 만수(오송 재현 값)" if levee.overflow_width > 0 else ""))
        elif lead_ot is not None and lead_ot <= 120:
            score = max(score, 3); reasons.append(f"{lead_ot:.0f}분 뒤 {levee.label} 도달 예측 — 통제 인력·차단시설 준비")
        elif lead_ot is not None:
            score = max(score, 2); reasons.append(f"{lead_ot:.0f}분 뒤 {levee.label} 도달 예측 — 순찰·차단시설 점검")
            if fb < th.freeboard_ready:
                score = max(score, 3); reasons.append(f"{levee.label}까지 여유 {fb:.2f}m (< {th.freeboard_ready}m)")
        elif fb < th.freeboard_ready:
            score = max(score, 3); reasons.append(f"{levee.label}까지 여유 {fb:.2f}m (< {th.freeboard_ready}m)")
        elif fb < th.freeboard_watch:
            score = max(score, 1); reasons.append(f"{levee.label}까지 여유 {fb:.2f}m (< {th.freeboard_watch}m)")
        # 예측 여유고: 앞으로 120분 안의 예측 최고 수위로 본 제방 여유 — 지금은 여유가 있어도 곧 줄어들면 미리 단계를 올림
        fut = [s for t, s in zip(forecast.t, forecast.stage) if now_min < t <= now_min + 120 and s == s]
        if fut and lead_ot is None:
            fb_fc = levee.crest_elev - max(fut)
            if fb_fc < th.freeboard_ready and fb >= th.freeboard_ready:
                score = max(score, 2); reasons.append(f"120분 안에 {levee.label}까지 여유 {fb_fc:.2f}m로 줄어들 예측")
            elif fb_fc < th.freeboard_watch and fb >= th.freeboard_watch:
                score = max(score, 1); reasons.append(f"120분 안에 {levee.label}까지 여유 {fb_fc:.2f}m로 줄어들 예측")
    if not reasons:
        reasons.append("예측 기간 내 위험 신호 없음")
    return Advice(LEVELS[score], reasons, lead_c, lead_d, fb)


# ---------------------------------------------------------------- 단기 예측 (v1: 추세 외삽)

def trend_nowcast(obs: list[tuple[float, float]], now: float, window: float = 30.0,
                  cap_rate: Optional[float] = None) -> Series:
    """now 까지의 관측만 사용. 최근 window 분 최소제곱 기울기로 외삽.
    (v1 기준선 — Phase 3 에서 AI 수위예측 모델로 교체, 같은 인터페이스 유지)"""
    past = [(t, v) for t, v in obs if t <= now + 1e-9]
    if not past:
        return lambda t: float("nan")
    recent = [(t, v) for t, v in past if t >= now - window]
    if len(recent) >= 2:
        n = len(recent); mt = sum(t for t, _ in recent) / n; mv = sum(v for _, v in recent) / n
        den = sum((t - mt) ** 2 for t, _ in recent)
        slope = sum((t - mt) * (v - mv) for t, v in recent) / den if den else 0.0
    else:
        slope = 0.0
    if cap_rate is not None:
        slope = max(-cap_rate, min(cap_rate, slope))
    hist = step_series(past) if len(past) > 1 else (lambda t, v=past[0][1]: v)
    t_last, v_last = past[-1]

    def f(t: float) -> float:
        return hist(t) if t <= t_last else v_last + slope * (t - t_last)
    return f


def persistence_nowcast(obs: list[tuple[float, float]], now: float, window: float = 60.0) -> Series:
    """강우: now 이전 window 분 평균 강도가 유지된다고 보는 기준선(v1)."""
    past = [(t, v) for t, v in obs if t <= now + 1e-9]
    recent = [v for t, v in past if t > now - window]
    mean = sum(recent) / len(recent) if recent else 0.0
    hist = step_series(past) if len(past) > 1 else (lambda t: mean)
    return lambda t: hist(t) if t <= now else mean
