"""AI 수위 예측 v2 학습·검증 (관측소 공통) — tasks/train_ai.py(미호강교), tasks/train_jeonju.py(전주)에서 호출

- 특성 v2 + 고수위 가중 릿지 회귀, 예측 시간 30·60·90·120·180분
- 검증: 연도 제외 교차검증(LOYO). 각 해는 '그 해를 뺀 나머지'로 학습한 모델로만 예측
- 비교: 지속(현재값 유지) · 추세 외삽 · v1(상류 수위·강우 기본 특성, 균등 가중)
- 불확실성 구간: 연도 제외 예측 잔차(고수위 상승기)의 10%·90% 분위수 → P10/P90
- test_year 를 주면 그 해는 어떤 학습에도 넣지 않음 (오송 2023 재현용)
필요: numpy
"""
import json, time
import numpy as np
from . import ai

LAM = 1.0


def fit(X, y, sw):
    mu = np.nanmean(X, 0); mu = np.where(np.isnan(mu), 0, mu)
    Xf = np.where(np.isnan(X), mu, X); sd = Xf.std(0); sd[sd < 1e-9] = 1
    Z = np.c_[(Xf - mu) / sd, np.ones(len(X))]
    A = (Z * sw[:, None]).T @ Z; b = (Z * sw[:, None]).T @ y
    R = np.eye(Z.shape[1]) * LAM * sw.sum() / 100; R[-1, -1] = 0
    return dict(mu=mu, sd=sd, w=np.linalg.solve(A + R, b))


def pred(m, X):
    Xf = np.where(np.isnan(X), m["mu"], X)
    return np.c_[(Xf - m["mu"]) / m["sd"], np.ones(len(X))] @ m["w"]


def to_json(m):
    return {"kind": "ridge", "alpha": LAM, "fill": m["mu"].tolist(), "mu": m["mu"].tolist(), "sd": m["sd"].tolist(), "w": m["w"].tolist()}


def rmse_bias(e, mask):
    e = e[mask]
    return {"rmse_m": round(float(np.sqrt((e ** 2).mean())), 4), "bias_m": round(float(e.mean()), 4), "n": int(mask.sum())} if len(e) else {}


def v1_features(fb, t):
    """v1 기준선: 대상 수위·변화 + 상류 수위·30/60분 변화 + 강우 30분~6시간 (v2 의 앞부분과 같음)"""
    x = fb.x(t)
    return None if x is None else x[:5 + 3 * len(fb.upstream) + 4]


def train(cfg: dict, log=print):
    """cfg: name, target, upstream, rain, w_levels(가중 기준 2개), flood(평가 기준 수위), alarm_levels[(수위, 이름)],
            test_year(None 가능), out(모델 파일), metrics(결과 파일)"""
    TEST = cfg.get("test_year")
    WL1, WL2 = cfg["w_levels"]; FLOOD = cfg["flood"]
    RLO = cfg.get("regime_frac", 0.7) * FLOOD     # 이 수위 이상이면 고수위 전용 모델 사용

    def fit_v2(X, y, w):
        """일반 모델(고수위 가중) + 고수위 전용 모델(RLO 이상 자료만) 한 쌍"""
        hi = w >= RLO
        return fit(X, y, weights(w)), (fit(X[hi], y[hi], np.ones(hi.sum())) if hi.sum() > 200 else None)

    def pred_v2(mm, X):
        m_all, m_hi = mm
        p = pred(m_all, X)
        return p if m_hi is None else np.where(X[:, 0] >= RLO, pred(m_hi, X), p)

    def weights(wl):
        return 1 + 4 * (wl >= WL1) + 15 * (wl >= WL2)

    t0 = time.time()
    wl, rf = ai.load_set([cfg["target"]] + cfg["upstream"], cfg["rain"])
    tg = wl[cfg["target"]]
    T = sorted(tg)
    fb = ai.FeatureBuilder(wl, rf, cfg["target"], cfg["upstream"], cfg["rain"])
    X2 = np.array([fb.x(t) for t in T], float)
    X1 = X2[:, :5 + 3 * len(cfg["upstream"]) + 4]
    yr = np.array([t.year for t in T]); W = X2[:, 0]; D30 = X2[:, 2]
    Y = {h: np.array([tg.get(t + ai.dt.timedelta(minutes=h), np.nan) for t in T]) - W for h in ai.HORIZONS}
    years = sorted(set(yr.tolist()))
    log(f"자료 {years[0]}~{years[-1]} {len(T)}행, 특성 v2 {X2.shape[1]}개 / v1 {X1.shape[1]}개, {time.time()-t0:.0f}s")

    okx = ~np.isnan(W) & ~np.isnan(D30)
    flood = okx & (W >= FLOOD)
    rise = flood & (D30 > 0)
    cv, oof = {}, {}
    for h in ai.HORIZONS:
        y = Y[h]; ok = okx & ~np.isnan(y)
        P = {k: np.full(len(T), np.nan) for k in ("v1", "v2")}
        for yt in years:
            tr, te = ok & (yr != yt) & (yr != TEST), okx & (yr == yt)   # 2023 은 어떤 학습에도 넣지 않음
            P["v1"][te] = pred(fit(X1[tr], y[tr], np.ones(tr.sum())), X1[te])
            P["v2"][te] = pred_v2(fit_v2(X2[tr], y[tr], W[tr]), X2[te])
        P["persistence"] = np.zeros(len(T)); P["trend"] = np.nan_to_num(D30) / 30 * h
        oof[h] = P["v2"]
        cv[h] = {}
        for k, p in P.items():
            e = p - y
            cv[h][k] = {"flood5_all_years": rmse_bias(e, flood & ~np.isnan(e)),
                        "rising5_all_years": rmse_bias(e, rise & ~np.isnan(e)),
                        "flood5_test": rmse_bias(e, flood & (yr == TEST) & ~np.isnan(e)),
                        "flood5_by_year": {int(y_): rmse_bias(e, flood & (yr == y_) & ~np.isnan(e)).get("rmse_m") for y_ in years if (flood & (yr == y_)).any()}}
        log(f"h={h:3d}  고수위 RMSE  v1 {cv[h]['v1']['flood5_all_years']['rmse_m']:.3f} → v2 {cv[h]['v2']['flood5_all_years']['rmse_m']:.3f}"
              f"  (추세 {cv[h]['trend']['flood5_all_years']['rmse_m']:.3f}) | 상승기 편향 v1 {cv[h]['v1']['rising5_all_years']['bias_m']:+.3f} → v2 {cv[h]['v2']['rising5_all_years']['bias_m']:+.3f}")

    # 불확실성 구간 (2023 제외 잔차) + 적중률
    band = {"q10": {}, "q90": {}}; cover = {}
    for h in ai.HORIZONS:
        res = Y[h] - oof[h]; m = rise & ~np.isnan(res) & (yr != TEST)
        band["q10"][h], band["q90"][h] = float(np.quantile(res[m], .1)), float(np.quantile(res[m], .9))
        m23 = rise & ~np.isnan(res) & (yr == TEST)
        cover[h] = {"q90_coverage_test": round(float((res[m23] <= band["q90"][h]).mean()), 3) if m23.any() else None,
                    "q10_q90_m": [round(band["q10"][h], 3), round(band["q90"][h], 3)]}
    log("P90 상한 폭(m)", {h: round(v, 2) for h, v in band["q90"].items()}, "| 2023 적중률", {h: c["q90_coverage_test"] for h, c in cover.items()})

    # 경보 평가: "120분 안에 기준 수위 도달" 예측 — 점예측 vs P90 상한, v1 vs v2 (모두 연도 제외 예측)
    oof1 = {}
    for h in ai.HORIZONS:
        y = Y[h]; ok = okx & ~np.isnan(y); p = np.full(len(T), np.nan)
        for yt in years:
            tr, te = ok & (yr != yt) & (yr != TEST), okx & (yr == yt)
            p[te] = pred(fit(X1[tr], y[tr], np.ones(tr.sum())), X1[te])
        oof1[h] = p
    Tn = np.array(T, dtype="datetime64[m]")


    def alarm_eval(O, level, upper, hmax=120):
        hit = np.zeros(len(T), bool)
        for h in ai.HORIZONS:
            if h > hmax:
                continue
            q = np.zeros(len(T))
            if upper:   # 그 해를 뺀 잔차로 구간 보정
                for yt in years:
                    res = Y[h] - O[h]; m = rise & ~np.isnan(res) & (yr != yt) & (yr != TEST)
                    q[yr == yt] = np.quantile(res[m], .9)
            hit |= (W + np.nan_to_num(O[h], nan=-99) + q >= level)
        hit &= okx & (W < level) & (W >= level - 2)
        up = np.r_[False, (W[1:] >= level) & ~(W[:-1] >= level)]
        ev = []
        for t in Tn[up]:
            if not ev or t - ev[-1] > np.timedelta64(24, "h"):
                ev.append(t)
        ts = Tn[hit]; al, last = [], None
        for t in ts:
            if last is None or t - last > np.timedelta64(6, "h"):
                al.append(t); last = t
        leads = []
        for e in ev:
            c = ts[(ts >= e - np.timedelta64(6, "h")) & (ts <= e)]
            if len(c):
                leads.append(int((e - c.min()) / np.timedelta64(1, "m")))
        false = [a for a in al if not any(e - np.timedelta64(6, "h") <= a <= e + np.timedelta64(1, "h") for e in ev)]
        return {"events": len(ev), "caught": len(leads), "lead_min": leads, "lead_median": int(np.median(leads)) if leads else None,
                "false_alarms": len(false), "event_days": [str(e)[:10] for e in ev]}


    alarms = {}
    for level, label in cfg["alarm_levels"]:
        alarms[label] = {"v1_point": alarm_eval(oof1, level, False), "v2_point": alarm_eval(oof, level, False),
                         "v2_p90": alarm_eval(oof, level, True)}
        log(label, {k: (v["caught"], v["events"], v["lead_median"], v["false_alarms"]) for k, v in alarms[label].items()}, "(포착/사상/선행 중앙값 분/오경보)")
    # 판단 기준 자동 선택: 판단 수위(decision_level)에서 P90 이 오경보를 늘리지 않으면 P90(보수적), 늘리면 점예측
    dl = cfg.get("decision_level")
    dlab = next((lab for lv, lab in cfg["alarm_levels"] if lv == dl), None)
    if dlab:
        a_pt, a_hi = alarms[dlab]["v2_point"], alarms[dlab]["v2_p90"]
        decision = "p90" if a_hi["false_alarms"] <= a_pt["false_alarms"] and a_hi["caught"] >= a_pt["caught"] else "point"
    else:
        decision = "p90"
    log(f"판단 기준: {decision} (기준 수위 {dl})")
    (ai.MODELS / cfg["alarm"]).write_text(json.dumps(alarms, ensure_ascii=False, indent=1), encoding="utf-8")

    # 최종 모델: 2023 제외 전 기간
    models, models_hi = {}, {}
    for h in ai.HORIZONS:
        y = Y[h]; tr = okx & ~np.isnan(y) & (yr != TEST)
        m_all, m_hi = fit_v2(X2[tr], y[tr], W[tr])
        models[h] = to_json(m_all)
        if m_hi is not None:
            models_hi[h] = to_json(m_hi)
    train_years = [y_ for y_ in years if y_ != TEST]
    ai.MODELS.mkdir(exist_ok=True)
    # 관측소별 학습 수위 분포 — 실시간에서 영점(기준면) 변경을 감지하는 데 씀
    level_stats = {}
    for c in [cfg["target"]] + cfg["upstream"]:
        v = np.array([x for t, x in wl[c].items() if t.year != TEST], float)
        if len(v):
            level_stats[c] = {"p01": round(float(np.quantile(v, .01)), 3), "p50": round(float(np.median(v)), 3),
                              "p99": round(float(np.quantile(v, .99)), 3)}
    names = ai.feature_names_v2(cfg["upstream"])
    (ai.MODELS / cfg["out"]).write_text(json.dumps({"fs": "v2", "name": cfg["name"], "target": cfg["target"], "upstream": cfg["upstream"],
                                                   "rain": cfg["rain"], "features": names, "models": models, "models_hi": models_hi, "regime_lo": RLO, "band": band, "decision": decision, "level_stats": level_stats, "datum_shift": cfg.get("datum_shift", {}),
                                                   "train": train_years, "weighting": f"{WL1}m↑×5, {WL2}m↑×20", "cv": "leave-one-year-out"}),
                                        encoding="utf-8")
    (ai.MODELS / cfg["metrics"]).write_text(json.dumps({"version": "v2", "name": cfg["name"], "target": cfg["target"], "features": names,
                                                        "train": train_years, "test": [TEST] if TEST else [],
                                                        "validation": "leave-one-year-out" + (f" ({TEST} 은 학습에서 항상 제외)" if TEST else ""),
                                                        "cv": cv, "band": cover, "alarms": alarms, "decision": decision}, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"saved ({time.time()-t0:.0f}s)")
    return {"cv": cv, "band": cover, "alarms": alarms}
