"""헛알림 줄이기 — '앞으로 2시간 안에 통제될 만한 비인가' 점수 (2026-11-17)
호우 도로 통제 1,003건(2020~2026 여름, 654곳)으로 학습한 부스팅 나무를 순수 파이썬으로 계산한다.
입력: 우량계 1곳의 최근 10분·1·3·6·12시간 비(mm)와 시각. 근거: dl/fa_final.py, dl/fa_final_total.json
7개 연도 제외 검증(사건 911건): 비 양 규칙 대비
  관심(소리 없음) 알림 8,721 → 6,995 (−20%), 맞힌 사건 368 → 398
  주의(소리)     알림 4,532 → 4,030 (−11%), 맞힌 사건 296 → 313
※ 과거 통제 이력(그 지점·주변 15km)을 넣는 시험은 정답이 새는 착시가 있었고, 앞선 해만 쓰는 정직한 검증에서는
  효과가 없어서(dl/fa_hist3.py) 넣지 않았다. 모델 파일에 'sites'가 있을 때만 이력을 입력으로 쓴다.
모델 파일이 없거나 계산이 실패하면 None → 예전 규칙 그대로 쓴다."""
from __future__ import annotations
import json, math
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "models" / "ctrl_gate.json"
_m = None


def _load():
    global _m
    if _m is None:
        try:
            _m = json.loads(PATH.read_text(encoding="utf-8"))
        except Exception:
            _m = False
    return _m or None


def score(x: list) -> float | None:
    m = _load()
    if not m:
        return None
    s = m["base"]
    for t in m["trees"]:
        i = 0
        while not t[i][6]:
            f, th, ml, l, r = t[i][:5]
            v = x[f]
            i = (l if ml else r) if v is None or v != v else (l if v <= th else r)
        s += t[i][5]
    return 1.0 / (1.0 + math.exp(-s))


_hist: dict = {}


def history(lat, lon) -> tuple:
    """(그 지점 0.3km 안 과거 통제 연평균, 반경 15km 안 과거 통제 연평균) — 재난문자 호우 통제 2020~2026"""
    key = (round(lat, 4), round(lon, 4))
    if key in _hist:
        return _hist[key]
    m = _load(); own = nb = 0
    for la, lo, n in m["sites"]:
        d = math.hypot((la - lat) * 111.0, (lo - lon) * 88.0)
        if d <= m["nb_km"]:
            nb += n
            if d <= m["own_km"]:
                own += n
    _hist[key] = (own / m["years"], nb / m["years"])
    return _hist[key]


def gate(r10: float, r1: float, r3: float, r6: float, r12: float, hour: int, lat: float = 0.0, lon: float = 0.0) -> dict | None:
    """{'p': 점수, 'interest': 관심 기준 넘음, 'caution': 주의 기준 넘음, 'own','nb': 과거 통제 연평균} 또는 None(모델 없음)"""
    try:
        if not _load():
            return None
        x = [r10, r1, r3, r6, r12, float(hour)]
        own = nb = None
        if _load().get("sites"):
            own, nb = history(lat, lon); x += [own, nb]
        p = score(x)
    except Exception:
        return None
    if p is None:
        return None
    m = _load()
    return {"p": round(p, 4), "interest": p >= m["th_interest"], "caution": p >= m["th_caution"], "own": own, "nb": nb}
