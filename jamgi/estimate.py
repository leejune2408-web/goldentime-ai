"""화면 표시 전용 '만약 펌프가 멈추면' 시각 (2026-11-25). 공개 단계(관심, 주의, 우회 권장, 진입 자제)에는 절대 쓰지 않는다.

대상: 구체(박스) 연장이 공식(또는 등록) 값인데 펌프 용량을 모르는 지점. 박스 연장도 모르는 지점은 숫자를 내지 않는다.
계산: 펌프가 아예 안 돈다고 가정(펌프 0). 그래서 펌프 용량을 추정하지 않는다.
      유입 면적 = 노면 그대로(박스+램프)×폭(등록 값이 있으면 그 값). 앞으로의 비는 단계 계산에 쓴 것과 같은 값. 하천에서 넘어오는 물은 넣지 않는다.
결과: 지금부터 5cm(출동 준비 기준)에 닿는 분 하나. 180분 안에 닿지 않으면 아무것도 붙이지 않는다(화면에서 칸을 숨긴다. 안심 문구를 만들지 않는다).

주의: 지금 펌프가 멈췄다는 뜻이 아니다. 노면에 내리는 비만 넣으므로 주변에서 흘러드는 물이 있으면 더 빨리 찰 수 있고,
      비가 바로 다 들어온다고 보므로(흘러오는 시간 없음) 더 늦을 수도 있다. 실제 침수 시각과 맞는지는 검증하지 못했다.
(처음 판(upd69)은 설계 기준 펌프 값을 썼는데, 2023~2024 기록에서 숫자가 한 번도 나오지 않아 이 방식으로 바꿨다.)
격리: 단계를 정하는 계산이 모두 끝난 뒤(live._compute 의 맨 끝)에 부르고, st["estimate"] 만 새로 쓴다.
      이 값을 읽는 곳은 화면용 응답(server.citizen_view 의 'est')뿐이다. tests/preflight.py 의 '추정 숫자' 시험이 이를 막는다."""
from __future__ import annotations
import dataclasses
from . import tiers, shape3d
from .engine import Underpass, Thresholds, simulate

HORIZON = 180
KNOWN = ("공식", "등록", shape3d.G_MAP)        # 지도 측정: data/shape3d.json (화면용, 단계 계산에는 안 들어감)


def geometry(u: dict, TR: dict | None = None):
    """'펌프 정지' 계산에 쓸 제원. 대상이 아니면 None."""
    TR = shape3d.resolve(u, TR)
    if not TR or TR.get("ok"):                       # 펌프까지 확인된 곳은 진짜 물 계산을 하므로 추정하지 않는다
        return None
    inp = TR["inputs"]
    box = inp.get("box_length") or {}
    if box.get("value") is None or box.get("grade") not in KNOWN:
        return None
    if (inp.get("pump_capacity") or {}).get("value") is not None:
        return None
    rng = TR.get("display_range")
    if not rng:
        return None
    g = dict(rng["slow"])                            # 폭은 계산 구조가 쓰는 값, 유입 면적은 노면 그대로(범위 위쪽의 시험값 ×1.3 은 쓰지 않음)
    g["pump_capacity"] = 0.0                         # 펌프가 아예 안 돈다고 가정
    return g


def shape_only(u: dict):
    """3D 모양만 필요할 때(펌프를 아는 지점에서 모양 값이 비어 있는 경우): 펌프를 모르는 곳과 같은 방식(공식 박스 값 + 법정 상한 경사)의 모양.
    이 값으로 물을 계산하지 않는다."""
    g = {k: v for k, v in (u.get("geometry") or {}).items() if k != "pump_capacity"}
    u2 = dict(u, geometry=g)
    return geometry(u2, tiers.resolve(u2, {}))


def minutes(geom: dict, rain_next: list, sim=None):
    """rain_next: 지금부터 1분 간격 시간당 비(mm) 181개. 5cm 에 닿는 분(정수) 또는 None"""
    if max(rain_next) <= 0:                          # 앞으로 비가 없으면 물이 들어오지 않는다
        return None
    ok = {f.name for f in dataclasses.fields(Underpass)}
    up = Underpass(name="estimate", **{k: v for k, v in geom.items() if k in ok and k != "name"})

    def rain(t):
        return rain_next[min(max(int(t + 1e-9), 0), len(rain_next) - 1)]
    r = (sim or simulate)(up, rain, HORIZON, th=Thresholds(), dt_s=30.0)
    return None if r.t_control is None else int(round(r.t_control))


def apply(st: dict, u: dict) -> dict:
    """st 에 st["estimate"] 만 더한다(계산용 임시 값 rain_next 는 꺼낸다). 다른 값은 읽기만 한다."""
    rain_next = st.pop("rain_next", None)
    st.pop("estimate", None)
    if st.get("error") or st.get("calc_ok") or not rain_next:
        return st
    g = geometry(u)
    if g is None:
        return st
    m = minutes(g, rain_next)
    if m is not None:
        st["estimate"] = {"minutes": m, "tag": "만약",
                          "note": ("박스 길이는 지도에서 잰 값이에요. " if (shape3d.resolve(u).get("shape") or {}).get("grade") == shape3d.G_MAP else "") + "펌프가 아예 안 돈다고 가정한 참고 계산이에요. 지금 펌프가 멈췄다는 뜻이 아니에요. 노면에 내리는 비만 넣어서 주변에서 흘러드는 물이 있으면 더 빨리 찰 수 있어요. 단계와 알림에는 쓰지 않아요"}
    return st
