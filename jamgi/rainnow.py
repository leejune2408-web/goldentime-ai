"""실시간 강우 예측 v4 — 우량계(v3 공동 모델) + 레이더(이동·보정) 평균, 그리고 경보 상향용 '큰 값' 안전장치

근거: docs/07 (4사례, 오송·서울·부산·대구) — v4 가 v3 보다 60분 뒤 RMSE 4사례 모두 개선, 안전장치(큰 값)는 강한 비 탐지율 최고
구성
  · 우량계 자료: 홍수통제소 10분 강우. 처음에 관측소별로 7시간치를 받아 채우고(백그라운드), 이후 전체 최신값 한 번 호출로 갱신
  · 레이더: 기상청 API허브 HSR 합성(5분 자료 중 10분 간격 7장), 전국 1장을 받아 지점별로 ±60km 잘라 보관
  · 특성/레이더 계산은 tasks/rain_nowcast_v3.py · tasks/radar_eval3.py 와 같은 식 (tasks/rainnow_check.py 가 일치 확인)
결과 get(rf_code): {ok, base, p30, p60(v4 또는 v3), v3_30, v3_60, safe30, safe60, source, ...} 또는 None(준비 안 됨)
실패하면 호출한 쪽(live.py)이 기상청 초단기예보로 대체한다. 키 값은 출력하지 않는다."""
from __future__ import annotations
import datetime as dt, json, math, os, pickle, struct, threading, time, urllib.parse, urllib.request, warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from . import sources as S

warnings.filterwarnings("ignore")
ROOT = S.ROOT
MODELS = ROOT / "models"
RADAR_DIR = ROOT / "data" / "radar"
H = {30: 3, 60: 6}
HEAVY = 20.0                      # 60분 20mm 를 강한 비 기준으로 (30분은 10mm)
R_CELLS = 120                     # 레이더 잘라내기 반지름 (500m × 120 = 60km)
WIN = 48                          # 특성 계산용 시간축 (10분 × 48 = 8시간)
EPOCH = dt.datetime(2020, 1, 1)


def slot_of(t: dt.datetime) -> int: return int((t - EPOCH).total_seconds() // 600)
def time_of(s: int) -> dt.datetime: return EPOCH + dt.timedelta(minutes=10 * s)


# ================================================================ 특성 (tasks/rain_nowcast_v3.py 와 같은 식)
def rsum(x, n):
    v = np.nan_to_num(x); c = (~np.isnan(x)).astype(np.float32)
    cv = np.cumsum(v, 0); cc = np.cumsum(c, 0); pad = np.zeros((n,) + x.shape[1:], dtype=cv.dtype)
    sv = cv - np.concatenate([pad, cv[:-n]], 0); sc = cc - np.concatenate([pad, cc[:-n]], 0)
    out = np.where(sc >= max(1, math.ceil(n / 2)), sv * n / np.maximum(sc, 1), np.nan); out[: n - 1] = np.nan
    return out.astype(np.float32)


def lag(x, k): return np.concatenate([np.full((k,) + x.shape[1:], np.nan, dtype=np.float32), x[: len(x) - k]], 0)


def nmean(a, w=None):
    if w is None:
        c = (~np.isnan(a)).sum(1); return np.where(c > 0, np.nansum(a, 1) / np.maximum(c, 1), np.nan)
    m = ~np.isnan(a); ww = np.where(m, w, 0); c = ww.sum(1)
    return np.where(c > 0, (np.nan_to_num(a) * ww).sum(1) / np.maximum(c, 1e-9), np.nan)


def rmax(x, n):
    out = np.full_like(x, np.nan)
    for k in range(n): out = np.fmax(out, lag(x, k) if k else x)
    return out


def build_features(A, hour, lat, lon, j):
    """A: (T, 우량계수) 10분 강우, hour: (T,) 시각, lat/lon: (우량계수,), j: 대상 우량계 열. 반환 (X[T,F], 특성이름) 또는 None"""
    T = A.shape[0]
    R1, R3, R6 = rsum(A, 1), rsum(A, 3), rsum(A, 6); R3L = lag(R3, 3)
    gx = (lon - lon[j]) * 111.32 * math.cos(math.radians(lat[j])); gy = (lat - lat[j]) * 110.54; gd = np.hypot(gx, gy)
    ring = np.where((gd >= 8) & (gd <= 70))[0]
    if len(ring) < 6: return None
    gx, gy, gd = gx[ring], gy[ring], gd[ring]
    sec = (((np.degrees(np.arctan2(gx, gy)) + 360 + 22.5) % 360) // 45).astype(int); far = gd > 30
    y0 = A[:, j]; t1, t3, t6 = R1[:, j], R3[:, j], R6[:, j]
    r1, r3, r6, r3l = R1[:, ring], R3[:, ring], R6[:, ring], R3L[:, ring]
    F, N = [], []
    def add(n, v): F.append(v.astype(np.float32)); N.append(n)
    add("t10", t1); add("t30", t3); add("t60", t6); add("t120", rsum(y0, 12)); add("t180", rsum(y0, 18)); add("t360", rsum(y0, 36))
    add("t_trend30", t3 - lag(t3, 3)); add("t_max10_60", rmax(y0, 6))
    m3 = nmean(r3); add("ring_mean10", nmean(r1)); add("ring_mean30", m3); add("ring_mean60", nmean(r6))
    add("ring_max30", np.where(np.all(np.isnan(r3), 1), np.nan, np.nanmax(np.where(np.isnan(r3), -1, r3), 1)))
    add("ring_trend30", m3 - lag(m3, 3)); add("ring_wet30", nmean(np.where(np.isnan(r3), np.nan, (r3 > 0.5).astype(np.float32))))
    near_w = np.exp(-gd / 25.0)[None, :]
    add("ring_near30", nmean(r3, np.repeat(near_w, T, 0)))
    for k in range(8):
        for band, bm in (("n", ~far), ("f", far)):
            m = (sec == k) & bm
            add(f"s{k}{band}_now", nmean(r3[:, m]) if m.any() else np.full(T, np.nan))
            add(f"s{k}{band}_lag", nmean(r3l[:, m]) if m.any() else np.full(T, np.nan))
    def cen(rr):
        w = np.nan_to_num(np.clip(rr, 0, None)); s = w.sum(1)
        return np.where(s > 0.5, (w * gx).sum(1) / np.maximum(s, 1e-9), np.nan), np.where(s > 0.5, (w * gy).sum(1) / np.maximum(s, 1e-9), np.nan)
    cx, cy = cen(r3); px, py = cen(r3l); vx, vy = cx - px, cy - py; rr_ = np.hypot(cx, cy); appr = np.hypot(px, py) - rr_
    add("c_dist", rr_); add("c_appr", appr); add("c_speed", np.hypot(vx, vy)); add("c_eta_inv", np.where(appr > 0, 1 / (1 + rr_ / np.maximum(appr, 0.3)), 0))
    sp = np.hypot(vx, vy); mx_ = np.where(sp > 0.5, vx / np.maximum(sp, 1e-9), np.nan); my_ = np.where(sp > 0.5, vy / np.maximum(sp, 1e-9), np.nan)
    dotg = (gx[None, :] * mx_[:, None] + gy[None, :] * my_[:, None]) / gd[None, :]
    add("upwind30", nmean(np.where(dotg < -0.4, r3, np.nan), np.repeat(np.exp(-gd / 30.0)[None, :], T, 0)))
    add("hsin", np.sin(2 * np.pi * hour / 24)); add("hcos", np.cos(2 * np.pi * hour / 24))
    return np.stack(F, 1), N


# ================================================================ 레이더 (tasks/radar_eval3.py 와 같은 식)
def to_rate(dbz100):
    d = dbz100.astype(np.float32) / 100.0
    r = np.where(d <= -200, 0.0, (10 ** (np.clip(d, -200, 80) / 10) / 200) ** (1 / 1.6))
    return np.clip(r, 0, 100).astype(np.float32)


def to_rate2(dbz100):
    d = dbz100.astype(np.float32) / 100.0
    r = np.where(d <= -200, 0.0, (10 ** (np.clip(d, -200, 80) / 10) / 300) ** (1 / 1.4))
    return np.clip(r, 0, 100).astype(np.float32)


def coarse(R, f=4):
    n = R.shape[0] // f; return R[: n * f, : n * f].reshape(n, f, n, f).mean((1, 3))


def smooth3(C):
    P = np.pad(C, 1, mode="edge"); s = np.zeros_like(C)
    for a in range(3):
        for b in range(3): s += P[a:a + C.shape[0], b:b + C.shape[1]]
    return s / 9


def motion(C0, C1, S_=8):
    if C1.mean() < 0.05 or C0.mean() < 0.05: return (0, 0)
    a0, a1 = np.sqrt(C0), np.sqrt(C1); n = a0.shape[0]; best, bv = None, 1e9
    for dy in range(-S_, S_ + 1):
        for dx in range(-S_, S_ + 1):
            y0, y1 = max(0, dy), min(n, n + dy); x0, x1 = max(0, dx), min(n, n + dx)
            if y1 - y0 < n // 2 or x1 - x0 < n // 2: continue
            e = np.mean((a1[y0:y1, x0:x1] - a0[y0 - dy:y1 - dy, x0 - dx:x1 - dx]) ** 2)
            if e < bv: bv, best = e, (dy, dx)
    return best


def advect_sum(Cs, pos, vec, steps):
    n = Cs.shape[0]; tot = 0.0
    for k in range(1, steps + 1):
        y, x = pos[0] - k * vec[0], pos[1] - k * vec[1]
        if 0 <= y < n and 0 <= x < n: tot += float(Cs[y, x]) * (10 / 60)
    return tot


def radar_core(frames, tpos, gpos, g60):
    """frames: 7장(0=기준시각 … 6=60분 전) 잘라낸 dBZ×100 배열, tpos: 대상 우량계 칸(y,x), gpos: 범위 안 우량계 칸 목록,
    g60: 그 우량계들의 최근 60분 강우 합(mm). 반환 {30:{'rc','rr2'}, 60:{...}, 'vec', 'B', 'B2'}"""
    Rf = [to_rate(a) for a in frames]; Rf2 = [to_rate2(a) for a in frames]
    cs = [coarse(r) for r in Rf]
    vec = [motion(cs[k + 1], cs[k]) for k in range(3)]
    v = (int(np.median([q[0] for q in vec])), int(np.median([q[1] for q in vec])))
    def at(R): return np.array([R[y - 1:y + 2, x - 1:x + 2].mean() for y, x in gpos]) if gpos else np.zeros(0)
    r60 = sum(float(at(Rf[k]).sum()) * (10 / 60) for k in range(6)); B = float(np.clip((g60 + 1) / (r60 + 1), 0.4, 3.0))
    r60b = sum(float(at(Rf2[k]).sum()) * (10 / 60) for k in range(6)); B2 = float(np.clip((g60 + 1) / (r60b + 1), 0.4, 3.0))
    Cs = smooth3(cs[0]); Cs2 = smooth3(coarse(Rf2[0])); cpos = (tpos[0] // 4, tpos[1] // 4)
    out = {"vec": v, "B": round(B, 3), "B2": round(B2, 3)}
    for hz, n in H.items():
        out[hz] = {"rc": advect_sum(Cs, cpos, v, n) * B, "rr2": advect_sum(Cs2, cpos, v, n) * B2}
    return out


def combine(v3, rad):
    """v3 = {30: mm, 60: mm} (없으면 None), rad = radar_core 결과(없으면 None) → v4 예측과 안전장치(큰 값)"""
    out = {}
    for hz in H:
        a = v3.get(hz) if v3 else None; r = rad[hz] if rad else None
        if a is not None and r is not None:
            out[hz] = {"p": 0.5 * a + 0.5 * r["rr2"], "safe": max(a, r["rc"]), "v3": a, "rc": r["rc"], "rr2": r["rr2"], "src": "v4"}
        elif a is not None:
            out[hz] = {"p": a, "safe": a, "v3": a, "rc": None, "rr2": None, "src": "v3"}
        else:
            out[hz] = None
    return out


# ================================================================ 실시간 운영
class RainNow:
    def __init__(self, targets: dict[str, tuple[float, float]], now_fn=None):
        """targets: {우량계코드: (lat, lon)} — 예측을 낼 우량계(지하차도에 연결된 곳)"""
        self.targets = dict(targets); self.lock = threading.Lock(); self.res: dict = {}; self.state = "대기"; self.err = ""
        self.models: dict = {}; self.codes: list = []; self.lat = self.lon = None; self.store: dict = {}; self.frames: dict = {}
        self.last_slot = -1; self.thread = None; self.cells: dict = {}; self.synced = 0.0

    # ---- 준비
    def load(self):
        for hz in H:
            p = MODELS / f"rain_v4_{hz}.pkl"
            if not p.exists(): raise FileNotFoundError(f"모델 없음 {p.name}")
            with open(p, "rb") as fh: self.models[hz] = pickle.load(fh)
        m = self.models[30]; self.codes = list(m["gauges"]); self.names = list(m["features"])
        st = {s["code"]: s for s in json.loads((ROOT / "data" / "stations" / "hrfco_rf.json").read_text(encoding="utf-8"))}
        self.lat = np.array([st[c]["lat"] for c in self.codes]); self.lon = np.array([st[c]["lon"] for c in self.codes])
        self.ci = {c: i for i, c in enumerate(self.codes)}
        self.targets = {t: v for t, v in self.targets.items() if t in self.ci}      # 학습에 없는 우량계는 대상에서 뺀다(수도권 확장 지점 중 일부)
        if not self.targets: raise KeyError("예측 가능한 우량계 대상이 없음")
        # 대상별 필요한 우량계 = 대상 + 8~70km
        need = set()
        for t in self.targets:
            j = self.ci[t]
            gx = (self.lon - self.lon[j]) * 111.32 * math.cos(math.radians(self.lat[j])); gy = (self.lat - self.lat[j]) * 110.54; gd = np.hypot(gx, gy)
            need |= {self.codes[i] for i in np.where(((gd >= 8) & (gd <= 70)) | (gd == 0))[0]}
        self.need = sorted(need)

    # ---- 우량계
    def _put(self, code, ymdhm, rf):
        try: x = float(rf)
        except (TypeError, ValueError): return
        if not (0 <= x < 80): return
        t = dt.datetime.strptime(ymdhm, "%Y%m%d%H%M")
        if t.minute % 10: return
        self.store.setdefault(code, {})[slot_of(t)] = x

    def backfill(self, t_end: dt.datetime):
        t0 = t_end - dt.timedelta(hours=8)
        def one(c):
            try:
                d = S.hrfco(f"rainfall/list/10M/{c}/{t0:%Y%m%d%H%M}/{t_end:%Y%m%d%H%M}.json")
                for r in d.get("content", []): self._put(c, r["ymdhm"], r.get("rf", ""))
            except Exception as e:
                self.err = S.mask(f"우량계 {c} 이력: {type(e).__name__}")[:120]
        with ThreadPoolExecutor(4) as ex: list(ex.map(one, self.need))
        self.synced = time.time()

    def latest(self):
        d = S.hrfco("rainfall/list/10M.json"); rows = d.get("content", []); slots = {}
        for r in rows:
            if r.get("rfobscd") in self.ci: self._put(r["rfobscd"], r["ymdhm"], r.get("rf", ""))
            slots[r.get("ymdhm")] = slots.get(r.get("ymdhm"), 0) + 1
        top = max(slots, key=slots.get) if slots else None
        return dt.datetime.strptime(top, "%Y%m%d%H%M") if top else None

    def matrix(self, s_end: int):
        T = WIN; A = np.full((T, len(self.codes)), np.nan, dtype=np.float32)
        for c, d in self.store.items():
            j = self.ci.get(c)
            if j is None: continue
            for k in range(T):
                v = d.get(s_end - (T - 1 - k))
                if v is not None: A[k, j] = v
        hour = np.array([(time_of(s_end - (T - 1 - k)).hour + time_of(s_end - (T - 1 - k)).minute / 60) for k in range(T)])
        return A, hour

    # ---- 레이더
    def _grid(self):
        if "g" not in self.cells:
            z = np.load(RADAR_DIR / "grid_latlon.npz"); self.cells["g"] = (z["lat"], z["lon"])
        return self.cells["g"]

    def fetch_frame(self, t: dt.datetime):
        """전국 1장 → 대상별 잘라낸 배열 {코드: (crop, lat2, lon2)} 또는 None
        · 레이더 격자 파일(data/radar/grid_latlon.npz)이 없으면 내려받지 않고 바로 None (헛된 대량 호출 방지)
        · 실패한 시각은 5분 동안 다시 받지 않음(대상 수 × 7장만큼 같은 실패를 반복하지 않게)"""
        key = slot_of(t)
        if key in self.frames: return self.frames[key]
        self.fail = getattr(self, "fail", {})
        if time.time() - self.fail.get(key, 0) < 300: return None
        try:
            LAT, LON = self._grid()
        except Exception as e:
            self.radar_state = "격자 파일 없음"; self.err = f"레이더 격자 파일 없음({type(e).__name__}) — data/radar/grid_latlon.npz"
            self.fail[key] = time.time(); return None
        hub = S.ENV.get("KMA_APIHUB_KEY", "")
        if not hub:
            self.radar_state = "키 없음"; self.err = "레이더 키(KMA_APIHUB_KEY) 없음"; self.fail[key] = time.time(); return None
        q = urllib.parse.urlencode(dict(tm=t.strftime("%Y%m%d%H%M"), cmp="HSR", qcd="MSK", obs="ECHO", map="HB", disp="B", authKey=hub))
        url = "https://apihub.kma.go.kr/api/typ01/cgi-bin/url/nph-rdr_cmp1_api?" + q
        try:
            raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "jamgi/0.1"}), timeout=60).read()
            nx, ny = struct.unpack("<hh", raw[:4]); g = np.frombuffer(raw[4:4 + 2 * nx * ny], "<i2").reshape(ny, nx)
            if g.shape != LAT.shape: raise ValueError(f"격자 크기 불일치 {g.shape} vs {LAT.shape}")
        except Exception as e:
            self.err = S.mask(f"레이더 {t:%H%M}: {type(e).__name__}")[:120]; self.fail[key] = time.time(); return None
        out = {}
        for c, (la, lo) in self.targets.items():
            if c not in self.cells:
                d = (LAT - la) ** 2 + ((LON - lo) * 0.8) ** 2; j, i = np.unravel_index(d.argmin(), d.shape); self.cells[c] = (int(j), int(i))
            j, i = self.cells[c]; sl = (slice(j - R_CELLS, j + R_CELLS), slice(i - R_CELLS, i + R_CELLS))
            out[c] = (g[sl].copy(), LAT[sl], LON[sl])          # 위·경도 격자는 모든 장·대상이 같은 배열의 보기(view)를 공유
        self.frames[key] = out; self.radar_state = "정상"; self.radar_ok_at = time.time()
        for k in [k for k in self.frames if k < key - 12]: self.frames.pop(k, None)
        for k in [k for k in self.fail if k < key - 12]: self.fail.pop(k, None)
        return out

    def radar_for(self, c: str, s_end: int, A):
        """대상 c 의 레이더 계산 (7장 필요). 없으면 None"""
        fr = []
        for k in range(7):
            f = self.fetch_frame(time_of(s_end - k))
            if f is None: return None
            fr.append(f[c])
        crop0, lat2, lon2 = fr[0]
        self.gcache = getattr(self, "gcache", {})
        if c not in self.gcache:                                  # 대상 칸과 범위 안 우량계 칸은 늘 같으므로 한 번만 계산
            la, lo = self.targets[c]
            d = (lat2 - la) ** 2 + ((lon2 - lo) * 0.8) ** 2; ty, tx = np.unravel_index(d.argmin(), d.shape)
            near = []
            for code in self.need:
                j = self.ci[code]; dd = (lat2 - self.lat[j]) ** 2 + ((lon2 - self.lon[j]) * 0.8) ** 2; y, x = np.unravel_index(dd.argmin(), dd.shape)
                if dd.min() < 0.01 ** 2 and 8 <= y < lat2.shape[0] - 8 and 8 <= x < lat2.shape[1] - 8:
                    near.append((j, int(y), int(x)))
            self.gcache[c] = ((int(ty), int(tx)), near)
        tpos, near = self.gcache[c]
        gpos = [(y, x) for _, y, x in near]
        g60 = sum(float(np.nan_to_num(rsum(A[:, j:j + 1], 6)[-1, 0])) for j, _, _ in near)
        return radar_core([f[0] for f in fr], tpos, gpos, g60)

    # ---- 한 번 갱신
    def step(self):
        t_end = self.latest()
        if t_end is None: return
        s_end = slot_of(t_end)
        if s_end <= self.last_slot: return
        if self.last_slot >= 0 and s_end - self.last_slot > 1: self.backfill(t_end)      # 중간에 빠진 구간(서버 정지 등)은 다시 채움
        A, hour = self.matrix(s_end); res = {}
        for c in self.targets:
            j = self.ci[c]; v3 = None; why = ""
            b = build_features(A, hour, self.lat, self.lon, j)
            if b is not None and list(b[1]) != self.names: raise RuntimeError("특성 이름 순서가 모델과 다름")
            if b is not None and not np.isnan(b[0][-1, 2]):            # 최근 60분 자료가 있어야 예측
                x = b[0][-1:]
                v3 = {hz: max(0.0, float(self.models[hz]["reg"].predict(x)[0])) for hz in H}
            else: why = "대상 우량계 최근 60분 자료 없음"
            rad = None
            try: rad = self.radar_for(c, s_end, A)
            except Exception as e: self.err = S.mask(f"레이더 계산 {type(e).__name__}")[:120]
            comb = combine(v3, rad)
            if comb[30] is None: res[c] = {"ok": False, "why": why or "예측 불가", "base": t_end.strftime("%H:%M")}; continue
            res[c] = {"ok": True, "base": t_end.strftime("%H:%M"), "source": comb[60]["src"],
                      "p30": comb[30]["p"], "p60": comb[60]["p"], "safe30": comb[30]["safe"], "safe60": comb[60]["safe"],
                      "v3_30": comb[30]["v3"], "v3_60": comb[60]["v3"], "rc_30": comb[30]["rc"], "rc_60": comb[60]["rc"],
                      "vec": rad["vec"] if rad else None, "bias": rad["B2"] if rad else None, "asof": time.time()}
        # 레이더가 아직 안 올라온 대상이 있으면(발표 지연) 12분까지는 2분마다 다시 시도
        self.first_try = getattr(self, "first_try", {}); t_first = self.first_try.setdefault(s_end, time.time())
        retry = any(r.get("ok") and r.get("source") == "v3" for r in res.values()) and time.time() - t_first < 12 * 60
        for k in [k for k in self.first_try if k < s_end - 6]: self.first_try.pop(k, None)
        with self.lock:
            self.res = res
            if not retry: self.last_slot = s_end

    def loop(self):
        try:
            self.state = "모델 불러오는 중"; self.load()
            t_end = self.latest() or dt.datetime.now()
            self.state = "우량계 이력 채우는 중"; self.backfill(t_end)
            self.state = "실행"
            while True:
                try:
                    self.step()
                except Exception as e: self.err = S.mask(f"{type(e).__name__}: {e}")[:160]
                time.sleep(120)
        except Exception as e:
            self.state = "중단"; self.err = S.mask(f"{type(e).__name__}: {e}")[:160]

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self.loop, daemon=True, name="rainnow"); self.thread.start()

    def get(self, code: str):
        self.start()
        with self.lock: r = self.res.get(code)
        if r and r.get("ok") and time.time() - r.get("asof", 0) > 30 * 60: return None     # 30분 넘게 갱신 안 되면 쓰지 않음
        return r


_inst: RainNow | None = None


def get(rf_code: str, lat: float | None = None, lon: float | None = None):
    """live.py 가 부르는 입구. 처음 부르면 백그라운드로 준비를 시작하고, 준비되기 전에는 None."""
    global _inst
    if os.environ.get("JAMGI_RAINNOW", "1") == "0": return None
    if _inst is None:
        try:
            from . import cfg as _C
            cfg = _C.load_all()                      # 시범 지점 + 수도권 확장 지점
            st = {s["code"]: s for s in json.loads((ROOT / "data" / "stations" / "hrfco_rf.json").read_text(encoding="utf-8"))}
            tg = {u["rain"]["rf_code"]: (st[u["rain"]["rf_code"]]["lat"], st[u["rain"]["rf_code"]]["lon"])
                  for u in cfg if "rain" in u and u["rain"]["rf_code"] in st}
            _inst = RainNow(tg)
        except Exception:
            return None
    if rf_code not in _inst.targets: return None
    return _inst.get(rf_code)


def status() -> dict:
    if not _inst: return {"state": "시작 전", "err": "", "targets": 0}
    res = dict(_inst.res); src = {}
    for r in res.values(): src[r.get("source", "불가") if r.get("ok") else "불가"] = src.get(r.get("source", "불가") if r.get("ok") else "불가", 0) + 1
    return {"state": _inst.state, "err": _inst.err, "targets": len(_inst.targets), "radar": getattr(_inst, "radar_state", "-"), "sources": src}
