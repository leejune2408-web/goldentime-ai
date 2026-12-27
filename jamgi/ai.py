"""
AI 하천 수위 예측 (Phase 3)

대상: 미호강교(3011665) 수위를 30~180분 앞까지 예측
입력(특성): 대상·상류 관측소의 현재 수위와 최근 변화량, 유역 강우 누적(30분/1/3/6시간)
모델: 예측 시간(horizon)마다 1개 — 표준화 + 릿지 회귀 (추론은 순수 파이썬, 어디서나 동작)
  v1 : 특성 21개, 균등 가중
  v2 : 특성 35개(가속도·상류 10분/2시간 변화·12/24시간 선행강우·1시간 최대강우·상류 상승 합) +
       고수위 가중 학습 + 고수위 전용 모델(현재 수위가 기준의 70% 이상일 때) + 불확실성 구간(P10/P90)
학습/검증: 연도 제외 교차검증(Leave-one-year-out). 2023년은 학습에서 완전히 제외하고 오송 사고일 검증에만 사용.
저장: models/wl_model.json (v2 이면 "fs": "v2")
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
import pickle
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HIST = ROOT / "data" / "hist"
MODELS = ROOT / "models"
TARGET = "3011665"
UPSTREAM = ["3011628", "3011635", "3011645", "3011650", "3011660"]
RAIN = ["30114030", "30114060", "30114040", "30114010", "30114020", "30114070", "30114120"]
HORIZONS = [30, 60, 90, 120, 180]
STEP = dt.timedelta(minutes=10)


# ---------------------------------------------------------------- 데이터

# 관측소 영점(기준면) 변경 보정 — 2026-01-01 00:00 에 10분 사이 계단 변화 (홍수통제소 원자료로 확인, tasks/dump_step.py)
# 변경 전 자료에 delta 를 더해 현재 기준면으로 맞춘다. 경보 기준 수위(info.json)는 현재 기준면 값.
DATUM_SHIFTS = {
    "3301645": [(dt.datetime(2026, 1, 1), -2.50)],   # 완주군(하리교)
    "3301640": [(dt.datetime(2026, 1, 1), -1.10)],   # 완주군(제2소양교)
    "3301665": [(dt.datetime(2026, 1, 1), +1.40)],   # 전주시(미산교)
    "3011660": [(dt.datetime(2026, 1, 1, 0, 10), +0.99)],   # 미호강 상류 3011660 (00:10 자료부터 변경)
}


def load_station(code: str) -> dict:
    p = HIST / f"{code}.csv"
    out = {}
    if not p.exists():
        return out
    shifts = DATUM_SHIFTS.get(code, [])
    with open(p, encoding="utf-8") as fh:
        for row in csv.reader(fh):
            if len(row) < 2:
                continue
            try:
                t, v = dt.datetime.strptime(row[0], "%Y%m%d%H%M"), float(row[1])
            except ValueError:
                continue
            for when, delta in shifts:
                if t < when:
                    v += delta
            out[t] = round(v, 3)
    return out


def load_all():
    wl = {c: load_station(c) for c in [TARGET] + UPSTREAM}
    rf = {c: load_station(c) for c in RAIN}
    return wl, rf


def load_set(wl_codes, rf_codes):
    return {c: load_station(c) for c in wl_codes}, {c: load_station(c) for c in rf_codes}


def _get(series: dict, t: dt.datetime):
    return series.get(t)


def features(wl: dict, rf: dict, t: dt.datetime):
    """시각 t 까지의 값만 사용. 필수값(대상 현재/30분 전) 없으면 None."""
    tg = wl[TARGET]
    now = _get(tg, t)
    if now is None:
        return None
    x = [now]
    for lag in (1, 3, 6, 12):  # 10, 30, 60, 120분 변화
        p = _get(tg, t - lag * STEP)
        x.append(now - p if p is not None else float("nan"))
    for c in UPSTREAM:
        s = wl.get(c, {})
        v = _get(s, t)
        p3 = _get(s, t - 3 * STEP)
        p6 = _get(s, t - 6 * STEP)
        x += [v if v is not None else float("nan"),
              (v - p3) if v is not None and p3 is not None else float("nan"),
              (v - p6) if v is not None and p6 is not None else float("nan")]
    # 유역 평균 강우 누적
    for n in (3, 6, 18, 36):  # 30분, 1h, 3h, 6h
        tot, cnt = 0.0, 0
        for c in RAIN:
            s = rf.get(c, {})
            vals = [_get(s, t - k * STEP) for k in range(n)]
            vals = [v for v in vals if v is not None]
            if vals:
                tot += sum(vals); cnt += 1
        x.append(tot / cnt if cnt else float("nan"))
    return x


FEATURE_NAMES = (["wl", "d10", "d30", "d60", "d120"] +
                 [f"{c}_{k}" for c in UPSTREAM for k in ("wl", "d30", "d60")] +
                 ["rain30m", "rain1h", "rain3h", "rain6h"])


def dataset(wl, rf, years, horizon):
    X, y, ts = [], [], []
    tg = wl[TARGET]
    for t in sorted(tg):
        if t.year not in years:
            continue
        fut = _get(tg, t + dt.timedelta(minutes=horizon))
        if fut is None:
            continue
        x = features(wl, rf, t)
        if x is None:
            continue
        X.append(x); y.append(fut - x[0]); ts.append(t)   # 목표: 수위 '변화량'
    return X, y, ts


# ---------------------------------------------------------------- 특성 v2

UPSTREAM2 = ["3011635", "3011645", "3011650", "3011660"]   # 3011628 은 2024년 신설 → 제외


def feature_names_v2(upstream=UPSTREAM2):
    return (["wl", "d10", "d30", "d60", "d120"] +
            [f"{c}_{k}" for c in upstream for k in ("wl", "d30", "d60")] +
            ["rain30m", "rain1h", "rain3h", "rain6h", "acc", "d30_prev"] +
            [f"{c}_{k}" for c in upstream for k in ("d10", "d120")] +
            ["rain12h", "rain24h", "rmax1h", "up_d30_sum"])


FEATURE_NAMES_V2 = feature_names_v2()
NAN = float("nan")


class FeatureBuilder:
    """v2 특성. 유역 강우 = 시각별 관측소 평균(결측 제외) → 누적합으로 구간 합을 O(1) 로 계산.
    시각 t 까지의 값만 사용한다."""

    def __init__(self, wl: dict, rf: dict, target: str = TARGET, upstream=UPSTREAM2, rain=RAIN):
        self.wl, self.target, self.upstream = wl, target, list(upstream)
        basin = {}
        for c in rain:
            for t, v in rf.get(c, {}).items():
                basin.setdefault(t, []).append(v)
        self.basin = {t: sum(v) / len(v) for t, v in basin.items()}
        self.t0 = min(self.basin) if self.basin else None
        n = int((max(self.basin) - self.t0) / STEP) + 1 if self.basin else 0
        self.cs, self.cn = [0.0] * (n + 1), [0] * (n + 1)
        for i in range(n):
            v = self.basin.get(self.t0 + i * STEP)
            self.cs[i + 1] = self.cs[i] + (v or 0.0)
            self.cn[i + 1] = self.cn[i] + (v is not None)
        self.n = n

    def _i(self, t):
        return int((t - self.t0) / STEP) if self.t0 is not None else -1

    def rsum(self, t, n):
        i = min(self._i(t), self.n - 1)
        if i < 0:
            return NAN
        a = max(0, i - n + 1)
        cnt = self.cn[i + 1] - self.cn[a]
        return self.cs[i + 1] - self.cs[a] if cnt >= max(1, n // 2) else NAN

    def rmax(self, t, n):
        vals = [self.basin.get(t - k * STEP) for k in range(n)]
        vals = [v for v in vals if v is not None]
        return max(vals) if vals else NAN

    def x(self, t):
        tg = self.wl[self.target]
        now = tg.get(t)
        if now is None:
            return None
        g = lambda s, k: s.get(t - k * STEP)
        dif = lambda a, b: (a - b) if a is not None and b is not None else NAN
        x = [now] + [dif(now, g(tg, k)) for k in (1, 3, 6, 12)]
        up_d30 = []
        for c in self.upstream:
            s = self.wl.get(c, {}); v = g(s, 0)
            x += [v if v is not None else NAN, dif(v, g(s, 3)), dif(v, g(s, 6))]
            up_d30.append(x[-2])
        x += [self.rsum(t, 3), self.rsum(t, 6), self.rsum(t, 18), self.rsum(t, 36)]
        p1, p2 = g(tg, 1), g(tg, 2)
        x.append((now - 2 * p1 + p2) if p1 is not None and p2 is not None else NAN)   # 가속도
        x.append(dif(g(tg, 3), g(tg, 6)))                                             # 직전 30분 변화
        for c in self.upstream:
            s = self.wl.get(c, {}); v = g(s, 0)
            x += [dif(v, g(s, 1)), dif(v, g(s, 12))]
        x += [self.rsum(t, 72), self.rsum(t, 144), self.rmax(t, 6)]
        x.append(NAN if not up_d30 or any(math.isnan(v) for v in up_d30) else sum(up_d30))
        return x


# ---------------------------------------------------------------- 릿지 회귀 (순수 파이썬)

class Ridge:
    def __init__(self, alpha=1.0):
        self.alpha = alpha

    def fit(self, X, y):
        n, d = len(X), len(X[0])
        cols = list(zip(*X))
        self.fill = [(_nanmean(c) if not math.isnan(_nanmean(c)) else 0.0) for c in cols]
        Xf = [[(v if not math.isnan(v) else self.fill[j]) for j, v in enumerate(r)] for r in X]
        cols = list(zip(*Xf))
        self.mu = [sum(c) / n for c in cols]
        self.sd = [max(1e-9, math.sqrt(sum((v - m) ** 2 for v in c) / n)) for c, m in zip(cols, self.mu)]
        Z = [[(v - self.mu[j]) / self.sd[j] for j, v in enumerate(r)] + [1.0] for r in Xf]
        k = d + 1
        A = [[0.0] * k for _ in range(k)]
        b = [0.0] * k
        for r, t in zip(Z, y):
            for i in range(k):
                ri = r[i]
                b[i] += ri * t
                Ai = A[i]
                for j in range(i, k):
                    Ai[j] += ri * r[j]
        for i in range(k):
            for j in range(i):
                A[i][j] = A[j][i]
            if i < d:
                A[i][i] += self.alpha * n / 100
        self.w = _solve(A, b)
        return self

    def predict_one(self, x):
        z = [((v if not math.isnan(v) else self.fill[j]) - self.mu[j]) / self.sd[j] for j, v in enumerate(x)] + [1.0]
        return sum(a * b for a, b in zip(z, self.w))

    def to_json(self):
        return {"kind": "ridge", "alpha": self.alpha, "fill": self.fill, "mu": self.mu, "sd": self.sd, "w": self.w}

    @classmethod
    def from_json(cls, d):
        m = cls(d["alpha"]); m.fill, m.mu, m.sd, m.w = d["fill"], d["mu"], d["sd"], d["w"]; return m


def _nanmean(c):
    v = [x for x in c if not math.isnan(x)]
    return sum(v) / len(v) if v else float("nan")


def _solve(A, b):
    n = len(b)
    M = [row[:] + [bb] for row, bb in zip(A, b)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[p] = M[p], M[c]
        if abs(M[c][c]) < 1e-12:
            continue
        for r in range(n):
            if r != c:
                f = M[r][c] / M[c][c]
                if f:
                    M[r] = [a - f * bb for a, bb in zip(M[r], M[c])]
    return [M[i][n] / M[i][i] if abs(M[i][i]) > 1e-12 else 0.0 for i in range(n)]


# ---------------------------------------------------------------- 평가

def metrics(y_true_level, y_pred_level):
    n = len(y_true_level)
    if n == 0:
        return {}
    m = sum(y_true_level) / n
    sse = sum((a - b) ** 2 for a, b in zip(y_true_level, y_pred_level))
    sst = sum((a - m) ** 2 for a in y_true_level) or 1e-9
    return {"n": n, "rmse_m": round(math.sqrt(sse / n), 4), "nse": round(1 - sse / sst, 4),
            "mae_m": round(sum(abs(a - b) for a, b in zip(y_true_level, y_pred_level)) / n, 4)}


# ---------------------------------------------------------------- 예측기 (추세 외삽과 같은 인터페이스)

class WaterLevelAI:
    def __init__(self, models: dict, kind: str, keep=None, fs: str = "v1", band: dict | None = None, meta: dict | None = None,
                 target: str = TARGET, upstream=UPSTREAM2, rain=RAIN):
        self.models, self.kind, self.keep, self.fs = models, kind, keep, fs
        self.band = band or {}          # {"q10": {h: m}, "q90": {h: m}}
        self.meta = meta or {}
        self.target, self.upstream, self.rain = target, list(upstream), list(rain)
        self._fb = self._fb_rf = None
        self.decision = self.meta.get("decision", "p90")   # 실시간 판단 기준: "p90"(상한) | "point"(점예측)

    @staticmethod
    def path_for(code: str) -> Path:
        """미호강교(3011665)는 기존 파일명 유지, 그 밖의 관측소는 wl_model_{코드}.json"""
        return MODELS / ("wl_model.json" if code == TARGET else f"wl_model_{code}.json")

    @classmethod
    def for_station(cls, code: str):
        p = cls.path_for(code)
        return cls.load(p) if p.exists() else None

    @classmethod
    def load(cls, path: Path | None = None):
        js = path or (MODELS / "wl_model.json")
        pk = MODELS / "wl_model.pkl"
        if path is None and pk.exists():
            try:
                d = pickle.loads(pk.read_bytes())
                return cls(d["models"], "gbm", d["keep"])
            except Exception:
                pass
        if js.exists():
            d = json.loads(js.read_text(encoding="utf-8"))
            fs = d.get("fs", "v1")
            band = {q: {int(h): v for h, v in d.get("band", {}).get(q, {}).items()} for q in ("q10", "q90")}
            meta = {k: d[k] for k in ("train", "weighting", "cv", "name", "decision", "level_stats", "datum_shift") if k in d}
            obj = cls({int(h): Ridge.from_json(m) for h, m in d["models"].items()}, "ridge" if fs == "v1" else "ridge-v2",
                      d.get("keep"), fs, band, meta, d.get("target", TARGET), d.get("upstream", UPSTREAM2), d.get("rain", RAIN))
            obj.models_hi = {int(h): Ridge.from_json(m) for h, m in d.get("models_hi", {}).items()}
            obj.regime_lo = d.get("regime_lo")
            return obj
        return None

    def datum_check(self, wl: dict, tol: float = 0.3) -> dict:
        """최근 자료의 최저 수위가 학습 기간 1% 수위보다 tol 이상 낮으면 영점(기준면) 변경 의심 → {코드: 차이}"""
        bad = {}
        for c, st in self.meta.get("level_stats", {}).items():
            v = [x for x in wl.get(c, {}).values()]
            if v and min(v) < st["p01"] - tol:
                bad[c] = round(min(v) - st["p01"], 2)
        return bad

    def features(self, wl, rf, t: dt.datetime):
        if self.fs == "v2":
            if self._fb is None or self._fb.wl is not wl or self._fb_rf is not rf:
                self._fb = FeatureBuilder(wl, rf, self.target, self.upstream, self.rain); self._fb_rf = rf
            return self._fb.x(t)
        return features(wl, rf, t)

    def predict(self, x):
        out = {}
        xk = [x[j] for j in self.keep] if self.keep else x
        hi = getattr(self, "models_hi", None) and self.regime_lo is not None and x[0] >= self.regime_lo
        for h, m in self.models.items():
            if self.kind == "gbm":
                out[h] = x[0] + float(m.predict([xk])[0])
            else:
                mm = self.models_hi.get(h, m) if hi else m      # 고수위면 고수위 전용 모델
                out[h] = x[0] + mm.predict_one(xk)
        return out

    def predict_band(self, x):
        """(점예측, P10, P90) — 구간이 없는 모델이면 P10=P90=점예측"""
        p = self.predict(x)
        lo = {h: v + self.band.get("q10", {}).get(h, 0.0) for h, v in p.items()}
        hi = {h: v + self.band.get("q90", {}).get(h, 0.0) for h, v in p.items()}
        return p, lo, hi

    def nowcast(self, wl, rf, t: dt.datetime, base_min: float, offset: float = 0.0, gdt: float = 0.0, quantile: str = "mid"):
        """engine.simulate 에 넣을 수 있는 Series(분→EL) 반환. 관측 이후는 예측점을 선형 보간.
        quantile: "mid"(점예측) | "hi"(P90 상한, 보수적 판단용)"""
        x = self.features(wl, rf, t)
        if x is None:
            return None
        mid, lo, hi = self.predict_band(x)
        self.hybrid = False
        if self.fs == "v2":                                   # 딥러닝(LSTM) 보정이 있는 관측소면 릿지와 평균
            try:
                from . import wl_lstm
                lm = wl_lstm.load(self.target)
                if lm is not None:
                    got = wl_lstm.correct(lm, wl, self._fb.basin, t, x, {h: v - x[0] for h, v in mid.items()})
                    if got:
                        shift = {h: (x[0] + got[h]) - mid[h] for h in mid if h in got}
                        mid = {h: v + shift.get(h, 0.0) for h, v in mid.items()}
                        lo = {h: v + shift.get(h, 0.0) for h, v in lo.items()}
                        hi = {h: v + shift.get(h, 0.0) for h, v in hi.items()}
                        self.hybrid = True
            except Exception:
                self.hybrid = False
        pred = hi if quantile == "hi" else mid
        self.last_band = (mid, lo, hi)
        tg = wl[self.target] if self.fs == "v2" else wl[TARGET]
        pts = [(base_min - k * 10, gdt + offset + tg[t - k * STEP])
               for k in range(12, -1, -1) if (t - k * STEP) in tg]
        pts += [(base_min + h, gdt + offset + v) for h, v in sorted(pred.items())]
        pts.sort()

        def f(m):
            if m <= pts[0][0]:
                return pts[0][1]
            for (a, va), (b, vb) in zip(pts, pts[1:]):
                if m <= b:
                    return va + (vb - va) * (m - a) / (b - a)
            a, va = pts[-2]; b, vb = pts[-1]
            return vb + (vb - va) / (b - a) * (m - b) if b > a else vb
        return f, pred
