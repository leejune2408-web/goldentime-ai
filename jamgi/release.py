"""경보 해제 — 비가 그치고 하천 수위가 내려가면 '주의' 이상을 '관심'으로 낮춘다 (2026-11-25).

예전에는 해제 규칙이 따로 없어서, 하천이 관심 수위 위에 있기만 하면 비가 그치고 물이 빠지는 중이어도 '주의'가 계속 켜졌다
(2023~2024 재생: 켜진 시간의 91.9%가 '관심 수위 이상 3시간' 규칙, 40.6%는 비 1시간 0mm 이고 수위가 내려가는 중).

조건(새로 정한 숫자 없음. 앱이 이미 쓰는 '최근 1시간'과 관측소 기준 수위만 씀)
  · 비 멈춤: 그 지점 우량계의 가장 최근 값이 20분 안에 있고, 그 시각까지 1시간 합이 0mm
  · 하천이 연결된 곳은 추가로: 가장 최근 수위(20분 안)가 그보다 1시간 전 수위보다 낮음, 그리고 계획홍수위 아래
  · 하천 연결이 없는 곳은 비 멈춤만
풀지 않는 때: 자료가 없거나 늦음, 계획홍수위 이상, 실제 통제 정보(침수)나 주민 제보로 오른 단계.
낮춰도 '정상'이 아니라 '관심'이다. 위험이 없다는 뜻이 아니다.
고른 근거: 2023~2024 재생에서 후보 두 개 중, 침수 놓침이 늘지 않으면서 켜진 시간이 가장 짧은 것(기준을 결과 보기 전에 적음).
2025~2026 자료는 이 선택에 쓰지 않았다."""
from __future__ import annotations
import datetime as dt

LEVELS = ["정상", "관심", "주의", "통제준비", "즉시통제"]
FRESH = dt.timedelta(minutes=20)
HOUR = dt.timedelta(hours=1)


def dry(rain_rows: list, t1: dt.datetime) -> bool:
    """rain_rows: [(시각, 10분 mm)] 오래된 것부터"""
    rows = [(t, v) for t, v in rain_rows if t <= t1]
    if not rows or t1 - rows[-1][0] > FRESH:
        return False
    last = rows[-1][0]
    return sum(v for t, v in rows if t > last - HOUR) <= 1e-6


def falling(wl_rows: list, t1: dt.datetime):
    """(지금 수위, 1시간 전 수위) — 내려가는 중이 아니거나 자료가 모자라면 None"""
    rows = [(t, v) for t, v in wl_rows if t <= t1]
    if not rows or t1 - rows[-1][0] > FRESH:
        return None
    last, v = rows[-1]
    ago = dict(rows).get(last - HOUR)
    return (v, ago) if ago is not None and v < ago - 1e-4 else None


def river_of(u: dict):
    """(관측소 코드, 이름, 계획홍수위) — 하천 연결이 없으면 None"""
    from . import riverwatch
    rv = u.get("river") or {}
    if rv.get("wl_code"):
        st = riverwatch.station(rv["wl_code"])
        return rv["wl_code"], rv.get("wl_name") or rv["wl_code"], st.get("srs") or rv.get("pfh") or st.get("pfh")
    lk = riverwatch.links().get(u.get("id"))
    if not lk:
        return None
    st = riverwatch.station(lk["code"])
    return lk["code"], lk.get("name") or lk["code"], lk.get("srs") or st.get("srs") or lk.get("pfh") or st.get("pfh")


def decide(u: dict, now: dt.datetime):
    """풀 수 있으면 이유 문장, 아니면 None"""
    from . import live
    t1 = now.replace(second=0, microsecond=0) - dt.timedelta(minutes=now.minute % 10)
    rn = u.get("rain") or {}
    if not rn.get("rf_code"):
        return None
    if not dry(live._series("rainfall", rn["rf_code"], t1 - dt.timedelta(hours=live.RF_HOURS), t1, "rf"), t1):
        return None
    rv = river_of(u)
    if rv is None:
        return "최근 1시간 동안 비가 오지 않아 '관심'으로 낮췄어요(하천 연결이 없는 곳). 위험이 없다는 뜻은 아니에요"
    code, name, top = rv
    got = falling(live._series("waterlevel", code, t1 - dt.timedelta(hours=4), t1, "wl"), t1)
    if got is None or (top is not None and got[0] >= top - 1e-4):
        return None
    return f"최근 1시간 동안 비가 오지 않고 {name} 수위가 내려가는 중이라 '관심'으로 낮췄어요(1시간 전 {got[1]:.2f}m, 지금 {got[0]:.2f}m). 위험이 없다는 뜻은 아니에요"


def held_by_report(st: dict) -> bool:
    """실제 통제 정보(침수)나 주민 제보로 오른 단계는 풀지 않는다"""
    sf = st.get("safety") or {}
    rep = sf.get("reports") or sf.get("rep") or {}
    n = max([(rep.get(k) or {}).get("n", 0) if isinstance(rep.get(k), dict) else (rep.get(k) or 0) for k in ("water", "closed")] or [0])
    return bool(sf.get("control")) or n >= 2


def apply(st: dict, u: dict, now: dt.datetime | None = None) -> dict:
    """safety.apply 다음, rainconf.apply 전에 부른다."""
    if st.get("error") or st.get("level") not in LEVELS or LEVELS.index(st["level"]) < 2 or held_by_report(st):
        return st
    why = decide(u, now or dt.datetime.now())
    if why:
        st["released_from"] = st["level"]
        st["level"] = "관심"
        st["lead_control_min"] = None
        st["reasons"] = [why] + [x for x in (st.get("reasons") or []) if x != "예측 기간 내 위험 신호 없음"]
    return st
