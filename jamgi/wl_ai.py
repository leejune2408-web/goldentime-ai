"""전국 하천 수위 AI(확장) — 하천 옆 지하차도와 가까운 수위 관측소의 2시간 뒤 수위 예측 (riverwatch.py 가 사용)

· 모델 파일: models/wl_ai_global.json (클라우드에서 학습해 내보냄)
  - 관측소별 릿지(30·60·90·120·180분) + (연도 제외 검증에서 더 정확했던 관측소만) 공용 LSTM 과 평균
· 입력: 대상·상류 2곳 수위(최근 7일 최저 대비 높이, 10·30·60·120분 변화), 주변 우량계 평균·최대 강우(30분~12시간)
  관측소 영점이 바뀌어도 영향이 없도록 절대 수위 대신 '최근 7일 최저 대비 높이'와 변화량만 쓴다
· 7일 최저 수위는 하루 한 번만 받아 둔다(홍수통제소 호출 줄이기). 실시간 계산은 최근 13시간 자료만 받는다
· numpy 만 사용(서버에 PyTorch 불필요). 실패하면 None → 규칙 기반 감시만 동작"""
from __future__ import annotations
import datetime as dt, json, threading, time
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
MODEL = ROOT / "models" / "wl_ai_global.json"
STEP = dt.timedelta(minutes=10)
_m = {"t": 0.0, "v": None}
_low: dict = {}           # 관측소 → (날짜, 7일 최저)
_fc: dict = {}            # (관측소, 기준시각) → 예측
_fx: dict = {}            # (관측소, 기준시각) → (특성, 지금 수위, 180분까지 예측)
_lock = threading.Lock()


def model():
    if time.time() - _m["t"] > 3600:
        try:
            d = json.loads(MODEL.read_text(encoding="utf-8"))
            if d.get("lstm"):
                d["W"] = {k: np.array(v, np.float32) for k, v in d["lstm"].items()}
            _m["v"] = d
        except Exception:
            _m["v"] = None
        _m["t"] = time.time()
    return _m["v"]


def _series(kind, code, t0, t1, field):
    from . import live
    return dict(live._series(kind, code, t0, t1, field))


def _low7(code: str, now: dt.datetime):
    day = now.date()
    if code in _low and _low[code][0] == day:
        return _low[code][1]
    t1 = now.replace(second=0, microsecond=0) - dt.timedelta(minutes=now.minute % 10)
    s = _series("waterlevel", code, t1 - dt.timedelta(days=7), t1, "wl")
    v = min(s.values()) if s else None
    _low[code] = (day, v)
    return v


def _rsum(vals: list, n: int):
    v = [x for x in vals[-n:] if x is not None]
    return sum(v) * n / len(v) if len(v) >= max(1, n // 2) else float("nan")


def _sig(x): return 1.0 / (1.0 + np.exp(-x))


def _lstm(W, hid, seq, stat):
    Wih, Whh, b = W["rnn.weight_ih_l0"], W["rnn.weight_hh_l0"], W["rnn.bias_ih_l0"] + W["rnn.bias_hh_l0"]
    h = np.zeros(hid, np.float32); c = np.zeros(hid, np.float32)
    for x in seq:
        g = Wih @ x + Whh @ h + b
        i, f, gg, o = _sig(g[:hid]), _sig(g[hid:2 * hid]), np.tanh(g[2 * hid:3 * hid]), _sig(g[3 * hid:])
        c = f * c + i * gg; h = o * np.tanh(c)
    s = np.maximum(0, W["st.0.weight"] @ stat + W["st.0.bias"])
    z = np.maximum(0, W["out.0.weight"] @ np.concatenate([h, s]) + W["out.0.bias"])
    return W["out.2.weight"] @ z + W["out.2.bias"]


def forecast(code: str, now: dt.datetime | None = None) -> dict | None:
    """{분: 예측 수위(m, 관측소 수위 기준)} 30~120분. 모델·자료가 없으면 None"""
    M = model()
    if not M or code not in M.get("stations", {}):
        return None
    now = now or dt.datetime.now()
    t1 = now.replace(second=0, microsecond=0) - dt.timedelta(minutes=now.minute % 10)
    key = (code, t1)
    if key in _fc:
        return _fc[key]
    S = M["stations"][code]; L = M["L"]; H = M["horizons"]
    t0 = t1 - dt.timedelta(hours=13)
    tg = _series("waterlevel", code, t0, t1, "wl")
    if not tg:
        return None
    base = max(tg); w0 = tg[base]
    ups = [_series("waterlevel", u, t0, t1, "wl") for u in S["ups"]]
    rfs = [_series("rainfall", r, t0, t1, "rf") for r in S["rfs"]]
    times = [base - k * STEP for k in range(78, -1, -1)]
    def rain_at(t, how):
        v = [r[t] for r in rfs if t in r]
        return (sum(v) / len(v) if how == "mean" else max(v)) if v else None
    rain = [rain_at(t, "mean") for t in times]; rmax = [rain_at(t, "max") for t in times]
    lo = _low7(code, now)
    def g(s, k): return s.get(base - k * STEP)
    def dif(a, b): return float("nan") if a is None or b is None else a - b
    x = [w0 - lo if lo is not None else float("nan"), dif(w0, g(tg, 1)), dif(w0, g(tg, 3)), dif(w0, g(tg, 6)), dif(w0, g(tg, 12))]
    for j in range(2):
        if j < len(S["ups"]) and ups[j]:
            u = ups[j]; uv = u.get(base); ul = _low7(S["ups"][j], now)
            x += [dif(uv, ul), dif(uv, g(u, 3)), dif(uv, g(u, 6))]
        else:
            x += [float("nan")] * 3
    x += [_rsum(rain, 3), _rsum(rain, 6), _rsum(rain, 18), _rsum(rain, 36), _rsum(rain, 72), _rsum(rmax, 6)]
    X = np.array(x, np.float64)
    out = {}
    for i, h in enumerate(H):
        r = S["ridge"][str(h)]
        mu, sd, wv = np.array(r["mu"]), np.array(r["sd"]), np.array(r["w"])
        xf = np.where(np.isnan(X), mu, X)
        out[h] = float(np.r_[(xf - mu) / sd, 1.0] @ wv)
    if S.get("use_lstm") and M.get("W"):
        mu, sd, sc = np.array(S["mu"]), np.array(S["sd"]), np.array(S["scale"], np.float32)
        z = np.nan_to_num((X - mu) / sd)
        hr = base.hour + base.minute / 60
        stat = np.r_[z, np.sin(2 * np.pi * hr / 24), np.cos(2 * np.pi * hr / 24)].astype(np.float32)
        seq = np.zeros((L, 8), np.float32)
        chans = [tg] + [u for u in ups[:2]]
        for k in range(L):
            t = base - (L - 1 - k) * STEP
            for j, s in enumerate(chans):
                cur = s.get(base) if s else None; v = s.get(t) if s else None
                if v is not None and cur is not None:
                    seq[k, j] = (v - cur) / sc[1]; seq[k, 3 + j] = 1
            r = rain_at(t, "mean"); m = rain_at(t, "max")
            seq[k, 6] = (r or 0) / 5.0; seq[k, 7] = (m or 0) / 5.0
        p = _lstm(M["W"], M["hidden"], seq, stat) * sc
        out = {h: 0.5 * out[h] + 0.5 * float(p[i]) for i, h in enumerate(H)}
    res = {h: round(w0 + v, 2) for h, v in out.items() if h <= 120}
    with _lock:
        if len(_fc) > 2000:
            _fc.clear(); _fx.clear()
        _fc[key] = res
        _fx[key] = (x, w0, {h: w0 + v for h, v in out.items()})   # 둔치 사건 예측기(dunchi.py)가 같은 특성을 다시 쓴다
    return res


def features(code: str, now: dt.datetime | None = None):
    """(특성 17개, 지금 수위, {분: 예측 수위} 30~180분) — forecast 를 먼저 부른 뒤 캐시에서 꺼낸다. 없으면 None"""
    now = now or dt.datetime.now()
    t1 = now.replace(second=0, microsecond=0) - dt.timedelta(minutes=now.minute % 10)
    if (code, t1) not in _fx:
        forecast(code, now)
    return _fx.get((code, t1))
