"""
오송 궁평2지하차도 재현 v1 — 홍수통제소 실측 10분 수위·강우 사용

■ 실측/문헌 (출처)
  - 미호강교(3011665, 미호천교 = 임시제방 지점) 10분 수위, 영점표고 19.643m, 계획홍수위 9.38m  [홍수통제소 Open API]
  - 임시제방 마루 EL.29.74m, 사고 당일 제방 지점 수위 EL.29.87m                              [SBS 2023, 국회 제출자료 인용]
  - 공식 시각(국무조정실 감찰 결과 2023-07-28): 06:40 미호천교 계획홍수위 29.02m 도달(통제 요건), 07:50경 임시제방 월류 시작,
    08:09경 제방 붕괴, 08:27경 지하차도 유입 시작. 이 코드의 제방 값(도달 15분 등)은 바꾸지 않았다(예전 08:35 기록에 맞춘 값)
  - 총연장 685m·왕복4차로                                               [위키백과 궁평2지하차도 침수 사고]
  - BOX 구간 430m, 배수펌프 30HP 4대(3㎥/분), 통제 기준 5cm, 비상발전기 159kW                 [충청북도 정보공개 회신 2026.11]
    → 박스 길이를 300m(가정)에서 430m(회신)로 바꿔도 권고 시각(05:35 통제준비·07:00 진입 금지)은 같다(예전 기록). 모의 만수 08:35 는 관측 시각이 아니다
  - 강우: 세종시(농정원) 우량관측소(30114070, 약 6km) 10분 강우 (옥산 30114110은 당일 결측)                                         [홍수통제소 Open API]
■ 보정 1건 : 관측소 수위 → 제방 지점 수위 오프셋 = 29.87 − (관측소 최고 EL) ≈ +0.14m
■ 가정 (ASSUMED) : 지하차도 폭·박스부 길이·경사·깊이, 제방 유실 속도·폭, 제방→지하차도 도달시간
■ 판단 재생 원칙 : 각 시점 t 에서는 t 까지의 관측만 사용 (미래 값을 보지 않음)
"""
import json, os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from jamgi.engine import (Underpass, Levee, Thresholds, step_series, simulate, advise,
                          trend_nowcast, persistence_nowcast)

DATA = ROOT / "data" / "osong"
GDT = 19.643          # 미호강교 영점표고
CREST = 29.74         # 임시제방 마루
SITE_PEAK = 29.87     # 사고 당일 제방 지점 수위
OBS_FLOOD_START = 8 * 60 + 27   # 지하차도 유입 시작 08:27경(국무조정실 감찰 결과 2023-07-28). 예전에 쓰던 문헌 값 08:35 는 쓰지 않는다

UP = Underpass(name="궁평2지하차도", width=18.0, box_length=430.0, slope_in=0.05, slope_out=0.05,
               portal_depth=7.0, clearance=4.5, catchment_area=18.0 * 685 + 3000,
               pump_capacity=4 * 3 / 60, pump_fail_depth=1.0, lat=36.6147, lon=127.3868,
               source="박스 430m·펌프 4대×3㎥/분: 충청북도 정보공개 회신(2026.11) / 총연장·차로: 위키백과 / 폭·경사·깊이: 가정")
# 유실 속도·도달시간은 '침수 시작 08:35' 1건에 맞춘 보정값 — 권고 시각(07:00)은 이 값과 무관함을 sensitivity 로 확인
LEVEE = Levee(crest_elev=CREST, overflow_width=40.0, reach_fraction=0.6, travel_min=15.0,
              breach_rate=0.3, breach_floor=CREST - 3.0, source="마루: SBS / 나머지 가정")


def _load(name, field):
    p = DATA / f"{name}.json"
    if not p.exists():
        return None
    rows = json.loads(p.read_text(encoding="utf-8")).get("content", [])
    out = []
    for r in rows:
        ymdhm, v = r.get("ymdhm", ""), r.get(field, "")
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if ymdhm.startswith("20230715"):
            out.append((int(ymdhm[8:10]) * 60 + int(ymdhm[10:12]), v))
        elif ymdhm.startswith("20230714"):
            out.append((int(ymdhm[8:10]) * 60 + int(ymdhm[10:12]) - 1440, v))
    return sorted(out)


def load():
    wl = _load("wl_3011665", "wl")
    if wl is None:  # probe 결과로 대체
        p = ROOT / "out" / "probe" / "wl_10M_3011665.json"
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "wl_3011665.json").write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
        wl = _load("wl_3011665", "wl")
    gauge_el = [(t, GDT + v) for t, v in wl]
    offset = SITE_PEAK - max(v for _, v in gauge_el)
    stage = [(t, v + offset) for t, v in gauge_el]
    rf = _load("rf_30114070", "rf")            # 10분 강우 mm (세종시 농정원, 6km; 옥산은 당일 결측)
    rain = [(t, v * 6) for t, v in rf] if rf else [(t, 0.0) for t, _ in wl]   # → mm/h
    return stage, rain, offset, bool(rf)


def hhmm(m):
    return None if m is None else f"{int(m // 60) % 24:02d}:{int(m % 60):02d}"


def _ai_setup():
    """학습된 AI 모델 + 2023-07-15 상류 자료가 있으면 사용."""
    try:
        from jamgi import ai
        m = ai.WaterLevelAI.load()
        if m is None:
            return None
        wl, rf = ai.load_all()
        import datetime as dt
        if dt.datetime(2023, 7, 15, 6, 0) not in wl[ai.TARGET]:
            return None
        return m, wl, rf
    except Exception:
        return None


def replay(step_min=5, t_start=4 * 60, t_end=9 * 60 + 30, use_ai=True, decision="p90"):
    import datetime as dt
    th = Thresholds()
    stage, rain, offset, has_rain = load()
    AI = _ai_setup() if use_ai else None
    first_trend = {}
    first_alt = {}
    S_true, R_true = step_series(stage), step_series(rain)
    truth = simulate(UP, R_true, t_end + 60, levee=LEVEE, stage=S_true, th=th, t0=t_start)
    frames, first = [], {}
    t = t_start
    while t <= t_end:
        idx = int(round((t - t_start) * 6))
        s_fc = trend_nowcast(stage, t, window=30)
        ai_pred = ai_lo = ai_hi = None
        if AI:
            m, wlh, rfh = AI
            tt = dt.datetime(2023, 7, 15) + dt.timedelta(minutes=t)
            tt = tt.replace(minute=tt.minute - tt.minute % 10)
            got = m.nowcast(wlh, rfh, tt, base_min=t - (t % 10), offset=offset, gdt=GDT)
            if got:
                # 추세 기준 판단도 따로 기록 (비교용)
                fc_tr = simulate(UP, persistence_nowcast(rain, t, window=60), t + 180, levee=LEVEE, stage=s_fc, th=th, t0=t,
                                 h0=truth.depth[idx])
                lv_tr = advise(UP, t, fc_tr, levee=LEVEE, stage_now=S_true(t), th=th).level
                if lv_tr == "즉시통제" and "ours" not in first_trend:
                    first_trend["ours"] = t
                if lv_tr in ("통제준비", "즉시통제") and "ready" not in first_trend:
                    first_trend["ready"] = t
                ai_pred = got[1]
                mid, ai_lo, ai_hi = m.last_band
                got_hi = m.nowcast(wlh, rfh, tt, base_min=t - (t % 10), offset=offset, gdt=GDT, quantile="hi")
                # 판단 기준: decision="p90" 이면 P90 상한 수위(보수적), "point" 이면 점예측. 다른 쪽은 비교용으로 기록
                main, alt = (got_hi[0], got[0]) if (decision == "p90" and got_hi) else (got[0], got_hi[0] if got_hi else None)
                s_fc = main
                if alt is not None:
                    fc_alt = simulate(UP, persistence_nowcast(rain, t, window=60), t + 180, levee=LEVEE, stage=alt, th=th,
                                      t0=t, h0=truth.depth[idx])
                    lv_alt = advise(UP, t, fc_alt, levee=LEVEE, stage_now=S_true(t), th=th).level
                    if lv_alt == "즉시통제" and "ours" not in first_alt:
                        first_alt["ours"] = t
                    if lv_alt in ("통제준비", "즉시통제") and "ready" not in first_alt:
                        first_alt["ready"] = t
        r_fc = persistence_nowcast(rain, t, window=60)
        fc = simulate(UP, r_fc, t + 180, levee=LEVEE, stage=s_fc, th=th, t0=t, h0=truth.depth[idx])
        a = advise(UP, t, fc, levee=LEVEE, stage_now=S_true(t), th=th)
        a_depth = advise(UP, t, fc, th=th)   # 비교: 상류(제방) 정보 없이 지하차도 수심 예측만
        d = truth.depth[idx]
        cur = "통제" if d >= th.control_depth else "정상"
        for k, v in (("ours", a.level == "즉시통제"), ("ready", a.level in ("통제준비", "즉시통제")), ("current", cur == "통제"), ("current_15cm", d >= 0.15), ("depth_only", a_depth.level == "즉시통제")):
            if v and k not in first:
                first[k] = t
        # 시간대별 수심 예측(+0~180분, 1분 간격): 점예측 / P90 상한 / P10 하한 — 3D 상황판용
        fcd = None
        if AI and ai_pred and ai_lo and ai_hi:
            try:
                def _fd(sr):
                    f = simulate(UP, r_fc, t + 180, levee=LEVEE, stage=sr, th=th, t0=t, h0=truth.depth[idx])
                    return [round(f.depth[min(m * 6, len(f.depth) - 1)], 2) for m in range(0, 181)]   # 1분 간격
                pts_lo = [(0.0, 0.0)] + [(float(h), ai_lo[h] - ai_pred[h]) for h in sorted(ai_pred, key=lambda x: int(x))]
                dl = step_series(pts_lo)
                mid_s = got[0]
                fcd = {"mid": _fd(mid_s), "hi": _fd(got_hi[0] if got_hi else mid_s),
                       "lo": _fd(lambda tt, _m=mid_s, _t=t, _d=dl: _m(tt) + _d(tt - _t))}
            except Exception as e:  # 예측 곡선이 없어도 재현 자체는 계속
                fcd = None
        frames.append({"t": hhmm(t), "depth": round(d, 3), "fc": fcd, "stage": round(S_true(t), 3),
                       "gauge_wl": round(S_true(t) - offset - GDT, 2), "rain": round(R_true(t), 1),
                       "level": a.level, "reasons": a.reasons, "lead_control": a.lead_control_min,
                       "freeboard": None if a.freeboard is None else round(a.freeboard, 2), "current_rule": cur,
                       "ai_pred": {h: round(v + offset + GDT, 3) for h, v in ai_pred.items()} if ai_pred else None,
                       "ai_lo": {h: round(v + offset + GDT, 3) for h, v in ai_lo.items()} if ai_lo else None,
                       "ai_hi": {h: round(v + offset + GDT, 3) for h, v in ai_hi.items()} if ai_hi else None})
        t += step_min
    danger = truth.t_danger
    pfh_t = next((f["t"] for f in frames if f["gauge_wl"] >= 9.38), None)
    geom = {k: getattr(UP, k) for k in ("width", "box_length", "slope_in", "slope_out", "portal_depth", "clearance")}
    return {"underpass": "궁평2지하차도 (2023.7.15 실측 재현)", "crest": CREST, "assumed": True, "version": "v1",
            "geom": geom, "pfh_el": round(GDT + 9.38 + offset, 3), "pfh_time": pfh_t,
            "offset": round(offset, 3), "has_rain": has_rain,
            "facts": {"t_overtop": hhmm(truth.t_overtop), "t_control": hhmm(truth.t_control),
                      "t_danger": hhmm(danger), "t_full": hhmm(truth.t_full),
                      "observed_flood_start": hhmm(OBS_FLOOD_START)},
            "first": {k: hhmm(v) for k, v in first.items()},
            "forecaster": ("ai-" + AI[0].kind) if AI else "trend",
            "first_trend": {k: hhmm(v) for k, v in first_trend.items()} if AI else None,
            "decision": decision if AI and AI[0].band.get("q90") else "point",
            ("first_point" if decision == "p90" else "first_p90"): {k: hhmm(v) for k, v in first_alt.items()} if AI else None,
            "model": ({"version": AI[0].fs, **AI[0].meta} if AI else None),
            "lead_vs_observed_min": {k: OBS_FLOOD_START - v for k, v in first.items()},
            # 실제(모의) 수심 1분 간격 — 3D 상황판에서 물이 부드럽게 차오르도록
            "truth_1m": {"t0": hhmm(t_start), "depth": [round(truth.depth[min(m * 6, len(truth.depth) - 1)], 3)
                                                         for m in range(0, t_end - t_start + 61)]},
            "frames": frames}


if __name__ == "__main__":
    r = replay()
    print("수위 보정 오프셋", r["offset"], "| 강우자료", r["has_rain"])
    print("모의:", r["facts"])
    print("첫 권고:", r["first"], "| 지하차도 유입 시작(08:27, 감찰) 대비 앞선 분:", r["lead_vs_observed_min"])
    for f in r["frames"]:
        print(f["t"], f"관측소 {f['gauge_wl']:.2f}m", f"여유고 {f['freeboard']}", f"수심 {f['depth']:.2f}",
              f"현행:{f['current_rule']}", f"우리:{f['level']}", "/", "; ".join(f["reasons"]))
