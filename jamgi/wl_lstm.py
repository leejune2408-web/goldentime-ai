"""하천 수위 딥러닝 보정(LSTM) — 서버에서 numpy 만으로 추론 (PyTorch 불필요)

· 학습: 클라우드에서 PyTorch 로 학습해 가중치를 models/wl_lstm_{관측소}.json 으로 내보냄
· 구조: 지난 12시간(10분 × 72칸) 대상·상류 수위 변화와 유역 평균 비 → LSTM(64) ⊕ 지금 상태 특성(릿지와 같은 35개) + 릿지 예측
        → 릿지 예측을 얼마나 고칠지(보정량)를 30·60·90·120·180분마다 출력
· 최종 예측 = 릿지 + 0.5 × 보정 (릿지와 LSTM 의 평균). 연도 제외 검증에서 고수위 오차가 릿지보다 작았던 관측소에만 파일을 둔다
· 입력이 모자라면(대상 관측소 현재값 없음 등) None → 릿지만 사용"""
from __future__ import annotations
import datetime as dt, json, math
from pathlib import Path
import numpy as np

MODELS = Path(__file__).resolve().parent.parent / "models"
STEP = dt.timedelta(minutes=10)
_cache: dict = {}


def load(code: str):
    if code in _cache:
        return _cache[code]
    p = MODELS / f"wl_lstm_{code}.json"
    m = None
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            W = {k: np.array(v, dtype=np.float32) for k, v in d["weights"].items()}
            m = dict(d, W=W, mu=np.array(d["mu"], np.float32), sd=np.array(d["sd"], np.float32),
                     ys=np.array(d["ys"], np.float32), bs=np.array(d["bs"], np.float32))
        except Exception:
            m = None
    _cache[code] = m
    return m


def _sig(x): return 1.0 / (1.0 + np.exp(-x))


def forward(m, seq: np.ndarray, stat: np.ndarray) -> np.ndarray:
    """seq: (L, 2C), stat: (F,) → (len(horizons),) 정규화된 보정량"""
    W = m["W"]; Hd = m["hidden"]
    Wih, Whh, b = W["rnn.weight_ih_l0"], W["rnn.weight_hh_l0"], W["rnn.bias_ih_l0"] + W["rnn.bias_hh_l0"]
    h = np.zeros(Hd, np.float32); c = np.zeros(Hd, np.float32)
    for x in seq:
        g = Wih @ x + Whh @ h + b
        i, f, gg, o = _sig(g[:Hd]), _sig(g[Hd:2 * Hd]), np.tanh(g[2 * Hd:3 * Hd]), _sig(g[3 * Hd:])
        c = f * c + i * gg; h = o * np.tanh(c)
    s = np.maximum(0, W["st.0.weight"] @ stat + W["st.0.bias"])
    z = np.maximum(0, W["out.0.weight"] @ np.concatenate([h, s]) + W["out.0.bias"])
    return W["out.2.weight"] @ z + W["out.2.bias"]


def correct(m, wl: dict, basin: dict, t: dt.datetime, x: list, ridge_delta: dict) -> dict | None:
    """x: 릿지 특성(v2, 35개), ridge_delta: {h: 릿지 예측 수위 − 지금 수위}. 반환 {h: 하이브리드 변화량} 또는 None"""
    try:
        chans = m["channels"]; L = m["L"]; H = m["horizons"]
        cur = [wl.get(c, {}).get(t) for c in chans]
        if cur[0] is None:
            return None
        S = np.zeros((L, len(chans) + 1), np.float32); M = np.zeros_like(S)
        for k in range(L):
            tk = t - (L - 1 - k) * STEP
            for j, c in enumerate(chans):
                v = wl.get(c, {}).get(tk)
                if v is None or cur[j] is None: M[k, j] = 1
                else: S[k, j] = v - cur[j]
            r = basin.get(tk)
            if r is None: M[k, -1] = 1
            else: S[k, -1] = r / 5.0
        seq = np.concatenate([S, M], 1)
        X = np.array([np.nan if v is None else v for v in x], np.float32)
        z = np.nan_to_num((X - m["mu"]) / m["sd"])
        base = np.array([ridge_delta[h] for h in H], np.float32)
        stat = np.concatenate([z, base / m["bs"]]).astype(np.float32)
        corr = forward(m, seq, stat) * m["ys"]
        bl = float(m.get("blend", 0.5))
        return {h: float(base[i] + bl * corr[i]) for i, h in enumerate(H)}
    except Exception:
        return None
