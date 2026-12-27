"""비 확인 등급 확률 — '이 지하차도에 지금 정말 센 비(1시간 30mm·3시간 60mm)가 오고 있나' (2026-11-20, 현장 의견 보완)

  주 우량계 + 보조 우량계 2곳의 1·3시간 비, 10분 전 1시간 비, 거리로 확률을 낸다(models/rain_grade.json, 부스팅 나무를 순수 파이썬으로 계산).
  검증: 전국 우량계 399곳(서울 50곳의 8배)을 한 곳씩 빼고 이웃 우량계만으로 맞히기. 학습은 2020~2023·다른 지역, 시험은 2024~2026.
    A(확률 0.94 이상): 전국 시험 93.1%, 서울시 자체 우량계 50곳(학습에 없던 외부 시험, 2016~2025) 91.8%  (예전 규칙 A+B: 전국 74.2%, 서울 69.1%)
    B(0.75 이상)     : 전국 81.5%, 서울 75.7%(포착 58% — 예전 규칙 A+B 56%보다 많이 잡고 더 정확)
  A 만 시민 소리 알림, B 는 시민 조용한 알림 + 담당자 확인, 그 아래(C)는 담당자 확인만.
  한계: 90%를 맞추려면 센 비의 일부(약 14%)만 A 가 된다 — 나머지는 B·C 로 담당자에게 간다(놓치는 게 아니라 '확실하지 않다'로 표시)."""
from __future__ import annotations
import json, math
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "models" / "rain_grade.json"
_m = None


def _load():
    global _m
    if _m is None:
        try:
            _m = json.loads(PATH.read_text(encoding="utf-8"))
        except Exception:
            _m = False
    return _m or None


def feats(g: list, month: int) -> list:
    """g: [(거리km, 1시간mm|None, 3시간mm|None, 10분 전 1시간mm|None)] 가까운 순 최대 3곳 (학습 tasks 와 같은 식)"""
    g = list(g)[:3] + [(99.0, None, None, None)] * (3 - min(3, len(g)))
    nan = float("nan")
    x = []
    for d, a1, a3, ap in g:
        x += [float(d), nan if a1 is None else float(a1), nan if a3 is None else float(a3), nan if ap is None else float(ap)]
    val = [(d, a1, a3) for d, a1, a3, _ in g if a1 is not None]
    w = [1 / max(d, 0.5) ** 2 for d, _, _ in val]
    if val:
        ws = sum(w)
        x += [sum(wi * a1 for wi, (_, a1, _) in zip(w, val)) / ws, sum(wi * (a3 or 0) for wi, (_, _, a3) in zip(w, val)) / ws,
              max(a1 for _, a1, _ in val), max((a3 if a3 is not None else -1) for _, _, a3 in val)]
    else:
        x += [nan, nan, nan, nan]
    hv = [(a1 or 0) >= 30 or (a3 or 0) >= 60 for _, a1, a3, _ in g if a1 is not None]
    h0 = g[0][1] is not None and ((g[0][1] or 0) >= 30 or (g[0][2] or 0) >= 60)
    x += [float(sum(hv)), float(len(val)), float(h0 and (g[0][3] or 0) >= 30), float(month)]
    return x


def score(g: list, month: int) -> float | None:
    m = _load()
    if not m:
        return None
    x = feats(g, month); s = m["base"]
    for t in m["trees"]:
        i = 0
        while not t[i][6]:
            f, th, ml, l, r = t[i][:5]
            v = x[f]
            i = (l if ml else r) if v != v else (l if v <= th else r)
        s += t[i][5]
    return 1.0 / (1.0 + math.exp(-s))


def thresholds() -> tuple:
    m = _load() or {}
    return m.get("th_A", 0.94), m.get("th_B", 0.75)
