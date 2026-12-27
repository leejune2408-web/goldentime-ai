"""전국 하천 수위 딥러닝(공용 LSTM) — 하천 옆 지하차도와 가까운 수위 관측소들을 한 모델로 학습
· 자료: out/wl_pack.npz (홍수통제소 10분 수위·강우, 2018~2026 6~9월)
· 입력(지난 6시간, 10분 간격): 대상 수위 변화, 상류 2곳 수위 변화, 주변 우량계 평균·최대 강우 + 지금 상태(평소보다 얼마나 높은지, 최근 변화, 누적 비)
  ※ 관측소 영점이 바뀌어도 영향이 없도록 수위는 '지금 값 기준 변화'와 '최근 7일 최저 대비 높이'만 쓴다
· 출력: 30·60·90·120·180분 뒤 수위 변화
· 검증: 연도 제외 — 큰 비가 있던 2020·2022·2023·2025 년을 하나씩 통째로 빼고 학습해 그 해를 예측(모든 관측소 공통)
· 비교: 지속(변화 없음), 추세 외삽, 관측소별 릿지(같은 입력), LSTM, 릿지+LSTM 평균
· 평가 구간: 관측소마다 '평소보다 높은 물' 상위 1% 시각(고수위), 그중 수위가 오르는 중(상승기)
결과: lstm_global.json, 모델: wl_ai_models/ (numpy 로 서버에서 추론)"""
import json, math, os, sys, time, datetime as dt
import numpy as np, torch, torch.nn as nn
torch.set_num_threads(2); torch.manual_seed(0); np.random.seed(0)
T0 = time.time()
PK = np.load(sys.argv[1] if len(sys.argv) > 1 else "./work/wl_pack.npz")
EX = json.load(open("./work/wl_expand.json"))
WLINFO = {s["code"]: s for s in json.load(open("./data/stations/hrfco_wl.json"))}
H = [30, 60, 90, 120, 180]; HS = [h // 10 for h in H]; L = 36
times = []
for y in range(2018, 2027):
    t = dt.datetime(y, 6, 1)
    while t < dt.datetime(y, 10, 1): times.append(t); t += dt.timedelta(minutes=10)
N = len(times); yr = np.array([t.year for t in times]); hour = np.array([t.hour + t.minute / 60 for t in times])
cont = np.ones(N, bool); cont[1:] = np.diff(np.array(times, dtype="datetime64[m]")).astype(int) == 10; cont[0] = False
# 같은 해 안에서만 이어지는 과거 인덱스(연도 경계 넘지 않게)
seg = np.cumsum(~cont)


def get(kind, c):
    k = f"{kind}_{c}"
    return PK[k].astype(np.float32) if k in PK.files else None


def lagv(x, k):
    out = np.full_like(x, np.nan); out[k:] = x[:-k]
    s = np.full(N, -1); s[k:] = seg[:-k]; out[s != seg] = np.nan
    return out


def leadv(x, k):
    out = np.full_like(x, np.nan); out[:-k] = x[k:]
    s = np.full(N, -1); s[:-k] = seg[k:]; out[s != seg] = np.nan
    return out


def rsum(x, n):
    v = np.nan_to_num(x); c = (~np.isnan(x)).astype(np.float32)
    cv, cc = np.cumsum(v), np.cumsum(c)
    sv = cv - np.concatenate([np.zeros(n), cv[:-n]]); sc = cc - np.concatenate([np.zeros(n), cc[:-n]])
    return np.where(sc >= max(1, n // 2), sv * n / np.maximum(sc, 1), np.nan).astype(np.float32)


def rolling_min(x, n):
    out = np.full_like(x, np.nan)
    for s in np.unique(seg):
        idx = np.where(seg == s)[0]; v = x[idx]
        from collections import deque
        q = deque(); res = np.full(len(v), np.nan)
        for i in range(len(v)):
            if not np.isnan(v[i]):
                while q and v[q[-1]] >= v[i]: q.pop()
                q.append(i)
            while q and q[0] <= i - n: q.popleft()
            if q: res[i] = v[q[0]]
        out[idx] = res
    return out


targets = list(dict.fromkeys(EX["targets"]))
pilot = {"3011665": (["3011635", "3011645", "3011650", "3011660"][:2], ["30114030", "30114060", "30114070"]),
         "3301645": (["3301630", "3301640"], ["33014110", "33014010", "33014100"])}
ST = {}
for c in targets:
    w = get("wl", c)
    if w is None or (~np.isnan(w)).sum() < 30000: continue
    ups, rfs = pilot.get(c, (EX["upstream"].get(c, []), EX["rain"].get(c, [])))
    U = [get("wl", u) for u in ups[:2]]; U = [u for u in U if u is not None and (~np.isnan(u)).sum() > 20000]
    R = [get("rf", r) for r in rfs]; R = [r for r in R if r is not None and (~np.isnan(r)).sum() > 20000]
    rain = np.nanmean(np.stack(R), 0) if R else np.full(N, np.nan, np.float32)
    rmax = np.nanmax(np.stack(R), 0) if R else np.full(N, np.nan, np.float32)
    low = rolling_min(w, 7 * 144); rel = w - low
    Y = np.stack([leadv(w, k) - w for k in HS], 1)
    # 고수위: 관측소마다 '최근 7일 최저 대비 높이' 상위 1%
    q99 = np.nanpercentile(rel, 99); q90 = np.nanpercentile(rel, 90)
    d30 = w - lagv(w, 3)
    feats = [rel, w - lagv(w, 1), d30, w - lagv(w, 6), w - lagv(w, 12)]
    for u in U + [None] * (2 - len(U)):
        if u is None: feats += [np.full(N, np.nan, np.float32)] * 3
        else: feats += [u - rolling_min(u, 7 * 144), u - lagv(u, 3), u - lagv(u, 6)]
    feats += [rsum(rain, 3), rsum(rain, 6), rsum(rain, 18), rsum(rain, 36), rsum(rain, 72), rsum(rmax, 6)]
    X = np.stack(feats, 1).astype(np.float32)
    seqch = [w] + U + [None] * (2 - len(U))
    ST[c] = {"w": w, "rel": rel, "X": X, "Y": Y, "q99": q99, "q90": q90, "d30": d30, "seq": seqch, "rain": rain, "rmax": rmax,
             "ups": [u for u in ups[:2]], "rfs": rfs, "n_up": len(U), "n_rf": len(R)}
print(f"관측소 {len(ST)}곳 준비 ({time.time()-T0:.0f}s)", flush=True)


def seq_of(c, rows):
    S = ST[c]; out = np.zeros((len(rows), L, 8), np.float32)
    idx = rows[:, None] - (L - 1 - np.arange(L))[None, :]
    valid = (idx >= 0) & (seg[np.clip(idx, 0, N - 1)] == seg[rows][:, None])
    idx = np.clip(idx, 0, N - 1)
    for k, s in enumerate(S["seq"]):
        if s is None: continue
        v = s[idx] - s[rows][:, None]; m = valid & ~np.isnan(v)
        out[:, :, k] = np.where(m, v, 0); out[:, :, 3 + k] = m
    out[:, :, 6] = np.where(valid, np.nan_to_num(S["rain"][idx]), 0) / 5.0
    out[:, :, 7] = np.where(valid, np.nan_to_num(S["rmax"][idx]), 0) / 5.0
    return out


class Net(nn.Module):
    def __init__(s, nf):
        super().__init__()
        s.rnn = nn.LSTM(8, 64, batch_first=True)
        s.st = nn.Sequential(nn.Linear(nf, 64), nn.ReLU())
        s.out = nn.Sequential(nn.Linear(128, 64), nn.ReLU(), nn.Linear(64, len(H)))
    def forward(s, q, x):
        _, (h, _) = s.rnn(q)
        return s.out(torch.cat([h[-1], s.st(x)], 1))


def ridge_fit(X, y, w, lam=1.0):
    mu = np.nanmean(X, 0); mu = np.where(np.isnan(mu), 0, mu); Xf = np.where(np.isnan(X), mu, X); sd = Xf.std(0); sd[sd < 1e-9] = 1
    Z = np.c_[(Xf - mu) / sd, np.ones(len(X))]; A = (Z * w[:, None]).T @ Z; b = (Z * w[:, None]).T @ y
    R = np.eye(Z.shape[1]) * lam * w.sum() / 100; R[-1, -1] = 0
    return {"mu": mu, "sd": sd, "w": np.linalg.solve(A + R, b)}


def ridge_pred(m, X):
    Xf = np.where(np.isnan(X), m["mu"], X); return np.c_[(Xf - m["mu"]) / m["sd"], np.ones(len(X))] @ m["w"]


def weights(c, rows):
    S = ST[c]; r = S["rel"][rows]
    return (1 + 4 * (r >= S["q90"]) + 15 * (r >= S["q99"])).astype(np.float32)


def scale(c):
    S = ST[c]; hi = S["rel"] >= S["q90"]; s = np.nanstd(S["Y"][hi], 0); s[~(s > 1e-3)] = 0.05; return s.astype(np.float32)


def rows_of(c, mask):
    S = ST[c]; ok = ~np.isnan(S["w"]) & ~np.isnan(S["d30"]) & mask
    return np.where(ok)[0]


TEST_YEARS = [int(x) for x in os.environ.get("YEARS", "2020,2022,2023,2025").split(",")]
EPOCHS = int(os.environ.get("EP", "8")); KEEPQ = float(os.environ.get("KEEPQ", "93")); LOWF = float(os.environ.get("LOWF", "0.03"))
codes = list(ST)
NF = ST[codes[0]]["X"].shape[1] + 2
P = {k: {c: np.full((N, len(H)), np.nan, np.float32) for c in codes} for k in ("ridge", "lstm")}


def train_lstm(train_mask):
    qs, xs, ys, ms, ws = [], [], [], [], []
    norm = {}
    for c in codes:
        S = ST[c]; r = rows_of(c, train_mask)
        keep = (S["rel"][r] >= np.nanpercentile(S["rel"], KEEPQ)) | (np.random.rand(len(r)) < LOWF); r = r[keep]
        if not len(r): continue
        mu = np.nanmean(S["X"][r], 0); mu = np.where(np.isnan(mu), 0, mu); sd = np.nanstd(S["X"][r], 0); sd[~(sd > 1e-6)] = 1
        norm[c] = (mu, sd); sc = scale(c)
        x = np.nan_to_num((S["X"][r] - mu) / sd); x = np.c_[x, np.sin(2 * np.pi * hour[r] / 24), np.cos(2 * np.pi * hour[r] / 24)]
        y = S["Y"][r] / sc; m = ~np.isnan(y)
        w = weights(c, r) * np.where(S["rel"][r] >= np.nanpercentile(S["rel"], KEEPQ), 1, 1 / LOWF / 6)
        qs.append(seq_of(c, r) / np.r_[np.repeat(sc[1], 3), np.ones(5)].astype(np.float32)); xs.append(x.astype(np.float32))
        ys.append(np.nan_to_num(y)); ms.append(m); ws.append(w)
    q = torch.tensor(np.concatenate(qs)); x = torch.tensor(np.concatenate(xs)); y = torch.tensor(np.concatenate(ys), dtype=torch.float32)
    m = torch.tensor(np.concatenate(ms), dtype=torch.float32); w = torch.tensor(np.concatenate(ws), dtype=torch.float32)
    net = Net(NF); opt = torch.optim.Adam(net.parameters(), 2e-3, weight_decay=1e-5); n = len(y)
    print(f"    학습 표본 {n}", flush=True)
    for ep in range(EPOCHS):
        perm = torch.randperm(n)
        for b in range(0, n, 1024):
            k = perm[b:b + 1024]
            l = (((net(q[k], x[k]) - y[k]) ** 2) * m[k]).sum(1) * w[k]
            opt.zero_grad(); (l.sum() / w[k].sum()).backward(); opt.step()
        if ep == int(EPOCHS * 0.7):
            for g in opt.param_groups: g["lr"] = 5e-4
    net.eval()
    return net, norm


def lstm_pred(net, norm, c, rows):
    S = ST[c]; mu, sd = norm[c]; sc = scale(c)
    x = np.nan_to_num((S["X"][rows] - mu) / sd); x = np.c_[x, np.sin(2 * np.pi * hour[rows] / 24), np.cos(2 * np.pi * hour[rows] / 24)].astype(np.float32)
    q = seq_of(c, rows) / np.r_[np.repeat(sc[1], 3), np.ones(5)].astype(np.float32)
    out = []
    with torch.no_grad():
        for b in range(0, len(rows), 8192):
            out.append(net(torch.tensor(q[b:b + 8192]), torch.tensor(x[b:b + 8192])).numpy())
    return np.concatenate(out) * sc


for Yt in TEST_YEARS:
    tr = (yr != Yt); te = (yr == Yt)
    net, norm = train_lstm(tr)
    for c in codes:
        r_te = rows_of(c, te)
        if not len(r_te) or c not in norm: continue
        P["lstm"][c][r_te] = lstm_pred(net, norm, c, r_te)
        S = ST[c]; r_tr = rows_of(c, tr)
        for j in range(len(H)):
            ok = r_tr[~np.isnan(S["Y"][r_tr, j])]
            if len(ok) < 500: continue
            mdl = ridge_fit(S["X"][ok], S["Y"][ok, j], weights(c, ok))
            P["ridge"][c][r_te, j] = ridge_pred(mdl, S["X"][r_te])
    print(f"  {Yt} 끝 ({time.time()-T0:.0f}s)", flush=True)

res = {"stations": {}, "overall": {}}
agg = {k: {h: [] for h in H} for k in ("persistence", "trend", "ridge", "lstm", "mean")}
aggr = {k: {h: [] for h in H} for k in agg}
for c in codes:
    S = ST[c]; te = np.isin(yr, TEST_YEARS)
    hi = te & (S["rel"] >= S["q99"]) & ~np.isnan(S["w"]); rise = hi & (S["d30"] > 0)
    preds = {"persistence": np.zeros((N, len(H))), "trend": np.nan_to_num(S["d30"])[:, None] / 30 * np.array(H)[None, :],
             "ridge": P["ridge"][c], "lstm": P["lstm"][c], "mean": (P["ridge"][c] + P["lstm"][c]) / 2}
    res["stations"][c] = {"name": WLINFO.get(c, {}).get("name", c), "n_hi": int(hi.sum()), "n_up": S["n_up"], "n_rf": S["n_rf"]}
    for k, p in preds.items():
        e = p - S["Y"]
        res["stations"][c][k] = {}
        for j, h in enumerate(H):
            m = hi & ~np.isnan(e[:, j]); mr = rise & ~np.isnan(e[:, j])
            if m.sum() < 20: continue
            res["stations"][c][k][h] = round(float(np.sqrt((e[m, j] ** 2).mean())), 4)
            agg[k][h].append(e[m, j]); aggr[k][h].append(e[mr, j])
for k in agg:
    res["overall"][k] = {h: {"hi": round(float(np.sqrt((np.concatenate(agg[k][h]) ** 2).mean())), 4) if agg[k][h] else None,
                             "rise": round(float(np.sqrt((np.concatenate(aggr[k][h]) ** 2).mean())), 4) if aggr[k][h] else None} for h in H}
win = {}
for h in H:
    win[h] = sum(1 for c in codes if res["stations"][c].get("mean", {}).get(h) is not None and res["stations"][c]["mean"][h] < res["stations"][c]["ridge"].get(h, 9))
res["mean_beats_ridge_stations"] = win; res["n_stations"] = len(codes); res["test_years"] = TEST_YEARS
for h in H: print(h, {k: res["overall"][k][h] for k in agg}, "평균이 릿지보다 나은 관측소", win[h], "/", len(codes))
json.dump(res, open("./work/lstm_global.json", "w"), ensure_ascii=False, indent=1)
print("done", round(time.time() - T0))

# ---------------------------------------------------------------- 내보내기: 모든 해로 다시 학습 → models/wl_ai_global.json
if os.environ.get("EXPORT") == "1":
    allm = np.ones(N, bool)
    net, norm = train_lstm(allm)
    out = {"kind": "wl-ai-global", "L": L, "hidden": 64, "horizons": H, "test_years": TEST_YEARS,
           "made": dt.datetime.now().isoformat(timespec="minutes"), "stations": {},
           "lstm": {k: v.detach().numpy().tolist() for k, v in net.state_dict().items()}}
    for c in codes:
        S = ST[c]; r = rows_of(c, allm); st = {"ups": S["ups"][:S["n_up"]] if S["n_up"] else [], "rfs": S["rfs"], "ridge": {}}
        # 상류는 실제로 쓴 관측소만(자료가 있던 순서 그대로)
        st["ups"] = [u for u in S["ups"] if get("wl", u) is not None and (~np.isnan(get("wl", u))).sum() > 20000][:2]
        for j, h in enumerate(H):
            ok = r[~np.isnan(S["Y"][r, j])]
            m = ridge_fit(S["X"][ok], S["Y"][ok, j], weights(c, ok))
            st["ridge"][str(h)] = {"mu": m["mu"].tolist(), "sd": m["sd"].tolist(), "w": m["w"].tolist()}
        cv = res["stations"][c]
        better = sum(1 for h in (60, 90, 120) if cv.get("mean", {}).get(h) is not None and cv["mean"][h] < cv.get("ridge", {}).get(h, 9))
        st["use_lstm"] = better >= 2
        mu, sd = norm[c]; st["mu"] = np.asarray(mu).tolist(); st["sd"] = np.asarray(sd).tolist(); st["scale"] = scale(c).tolist()
        st["cv"] = {k: cv.get(k) for k in ("ridge", "lstm", "mean", "trend")}; st["name"] = cv["name"]
        out["stations"][c] = st
    json.dump(out, open("./work/wl_ai_global.json", "w"))
    print("내보내기:", len(out["stations"]), "곳, LSTM 함께 쓰는 곳", sum(1 for v in out["stations"].values() if v["use_lstm"]))
