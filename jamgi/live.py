"""실시간 판단: 홍수통제소 최근 10분 자료 → 하천 수위 예측 → 3시간 모의 → 권고

하천 수위 예측
  · AI v2 모델이 학습된 관측소(미호강교 3011665)는 AI 예측 사용 — 대상·상류 4곳 수위 + 우량계 7곳, 최근 25시간
    판단은 P90 상한 수위(보수적), 화면에는 점예측과 P10~P90 구간을 함께 표시
  · 나머지 관측소, 또는 AI 입력 자료가 모자라면 최근 30분 추세 외삽 (기존 방식)"""
from __future__ import annotations
import datetime as dt, json, threading, time
from pathlib import Path
from .engine import Underpass, Levee, Thresholds, Result, simulate, advise, trend_nowcast, persistence_nowcast
from . import sources as S
from . import cfg as C

CFG = S.ROOT / "data" / "underpasses.json"
_cache: dict = {}
TTL = 300
RF_HOURS = 12
_lock = threading.Lock()


_station: dict = {}


_fail_until: dict = {}
ERR: dict = {}


RAIN_10M_MAX = 70.0          # 10분 강우 상한(mm). 국내 관측 최고 기록을 넘는 값은 계기 오류로 본다


def _series(kind, code, t0, t1, field):
    key = (kind, code, t0, t1)
    if key in _station:
        return _station[key]
    if key in _fail_until and time.time() < _fail_until[key]:
        return []                                        # 방금 실패한 관측소는 1분 동안 다시 부르지 않음(성공 값만 캐시에 남김)
    d = None
    for k in range(3):                                   # 동시 호출이 많으면 가끔 실패 → 짧게 쉬었다 두 번 더
        try:
            d = S.hrfco(f"{kind}/list/10M/{code}/{t0:%Y%m%d%H%M}/{t1:%Y%m%d%H%M}.json")
            break
        except Exception as e:
            ERR[key] = f"{type(e).__name__}"
            if k < 2:
                time.sleep(0.4 * (k + 1))
    if d is None:
        _fail_until[key] = time.time() + 60
        return []
    rows = []
    for r in d.get("content", []):
        try:
            v = float(r.get(field, ""))
        except (TypeError, ValueError):
            continue
        if kind == "rainfall" and not 0 <= v <= RAIN_10M_MAX:      # 계기 오류값(예: 10분에 수백 mm)은 버린다 — 2026-10-22 실제 기록에서 발견
            continue
        t = dt.datetime.strptime(r["ymdhm"], "%Y%m%d%H%M")
        rows.append((t, v))
    _station[key] = sorted(rows)
    return _station[key]


_ai_models: dict = {}


def _model(code: str):
    if code not in _ai_models:
        from . import ai
        _ai_models[code] = ai.WaterLevelAI.for_station(code)
    return _ai_models[code]


def ai_forecast(rv: dict, t1: dt.datetime):
    """AI 수위 예측. 반환: (Series 분→EL[기준=AI 기준시각] — P90 상한, 화면용 dict, 기준시각) 또는 (None, 사유, None)"""
    from . import ai
    m = _model(rv.get("wl_code", ""))
    if m is None or m.fs != "v2":
        return None, "AI 모델 대상 아님", None
    t0 = t1 - dt.timedelta(hours=25)
    wl = {c: dict(_series("waterlevel", c, t0, t1, "wl")) for c in [m.target] + m.upstream}
    rf = {c: dict(_series("rainfall", c, t0, t1, "rf")) for c in m.rain}
    tg = wl[m.target]
    if not tg:
        return None, "대상 관측소 자료 없음", None
    bad = m.datum_check(wl)                                  # 영점 변경 의심 관측소
    if m.target in bad:
        return None, f"대상 관측소 수위가 학습 범위보다 {-bad[m.target]:.2f}m 낮음(영점 변경 의심) → 추세 외삽 사용", None
    for c in bad:                                            # 상류 관측소는 빼고(결측 처리) 진행
        wl[c] = {}
    base = max(tg)
    x = m.features(wl, rf, base)
    if x is None or any(v != v for v in x[:3]):          # 현재 수위·10분·30분 변화가 없으면 예측 불가
        return None, "AI 입력 자료 부족(최근 30분)", None
    missing = [n for n, v in zip(ai.feature_names_v2(m.upstream), x) if v != v]
    up_missing = [c for c in m.upstream if f"{c}_wl" in missing]
    if len(up_missing) > len(m.upstream) // 2:                # 상류 절반 넘게 끊기면 평균 대체가 위험 → 추세로 대체
        return None, f"상류 관측소 {len(up_missing)}곳 자료 없음 → 추세 외삽 사용", None
    got = m.nowcast(wl, rf, base, base_min=0, offset=0.0, gdt=rv["gdt"], quantile="hi" if m.decision == "p90" else "mid")
    mid, lo, hi = m.last_band
    view = {"model": "v2+LSTM" if getattr(m, "hybrid", False) else "v2", "base": base.strftime("%H:%M"), "decision": "P90 상한" if m.decision == "p90" else "점예측",
            "mid": {h: round(v, 3) for h, v in mid.items()}, "lo": {h: round(v, 3) for h, v in lo.items()},
            "hi": {h: round(v, 3) for h, v in hi.items()}, "missing_inputs": missing,
            "datum_suspect": sorted(bad)}
    return got[0], view, base


def _inputs_view(TR):
    """화면용: 입력별 값·범위·등급·출처"""
    if not TR:
        return None
    out = {}
    for k, v in TR["inputs"].items():
        out[k] = {kk: v[kk] for kk in ("label", "value", "low", "high", "grade", "source", "unit")}
    return out


FLOOR_SLOPES = (0.003, 0.005, 0.02)


def _aux_signal(up, TR, rfc, lev, s_fc, th, fc, linked):
    """보조 신호(단계를 올리지 않는다).
    ① 범위 상한 값(유입 면적 ×1.3, 펌프 비율 최소)이 일반 값보다 먼저 5cm에 닿으면 '범위 안에서 더 빨라질 수 있음'을 보조로 표시한다.
    ② 바닥이 V자로 모이는 경우(기울기 0.3·0.5·2% 범위, 어느 것이 맞는지는 모른다).
    비가 거의 없으면 계산하지 않는다. 등록하지 않은 지점은 '참고용 (제원 미등록)', 등록한 지점만 '정밀 계산'이라고 쓴다."""
    if max(rfc(t) for t in (0, 15, 45, 90)) < 1.0 or TR is None or not TR["ok"]:
        return None
    from .engine import VBottomUnderpass
    import dataclasses
    _ok = {f.name for f in dataclasses.fields(Underpass)}
    gs = TR["safe"]
    up_s = Underpass(name=up.name, **{k: v for k, v in gs.items() if k in _ok and k != "name"})
    r_s = simulate(up_s, rfc, 180, levee=lev, stage=s_fc, th=th, t0=0, dt_s=30.0)
    vs = {}
    for sf in FLOOR_SLOPES:
        vu = VBottomUnderpass(**{**{f: getattr(up, f) for f in _ok}, "floor_slope": sf})
        r_v = simulate(vu, rfc, 180, levee=lev, stage=s_fc, th=th, t0=0, dt_s=30.0)
        vs[f"{sf*100:.1f}%"] = None if r_v.t_control is None else round(r_v.t_control)
    got = [v for v in vs.values() if v is not None]
    lead_s = None if r_s.t_control is None else round(r_s.t_control)
    lead_g = None if fc.t_control is None else round(fc.t_control)
    wider = bool(TR["ranged"] and lead_s is not None and (lead_g is None or lead_s < lead_g))
    label = TR.get("calc_label", "참고용 (제원 미등록)")
    txt = f"{label}: 물 계산(보조)으로 5cm 도달 " + (f"{lead_g}분 뒤 예측" if lead_g is not None else "예측 값 없음")
    if wider:
        txt += f". 범위 안에서 더 빨라질 수 있음(유입 면적 ×1.3, 펌프 비율 최소일 때 {lead_s}분 뒤)"
    if got:
        txt += f". 바닥이 V자로 모이면(기울기 0.3~2% 범위) {min(got)}~{max(got)}분 뒤"
    return {"lead_general": lead_g, "lead_range_top": lead_s, "wider": wider, "v_bottom": vs, "calc_label": label,
            "flag": "주의(보조)" if (wider or got) else None, "text": txt + ". 단계는 올리지 않는 참고 신호예요"}


_REASSURE = "예측 기간 내 위험 신호 없음"
NO_CALC = "펌프 용량 등 제원이 확인되지 않아 물 계산은 하지 않고, 비와 하천 규칙만 봐요"

# 2026-11-25: 월류폭·도달 비율·도달 시간·유실 속도는 오송 2023-07-15 한 건에 맞춘 값이라 '오송 재현용 시범 지점'에만 쓴다
LEVEE_REPLAY_ID = "osong-gungpyeong2"
LEVEE_REPLAY = dict(overflow_width=40.0, reach_fraction=0.6, travel_min=15.0, breach_rate=0.3)
LEVEE_REPLAY_NOTE = "오송 재현용 시범 지점이에요. 넘치는 물은 오송 사고 한 건에 맞춘 제방 값으로 계산해요. 다른 지점에는 쓰지 않아요"


def levee_for(u: dict, rv: dict):
    """하천 연결 지점의 제방. 오송 재현 지점만 넘치는 물까지 계산하고, 다른 지점은 '계획홍수위까지 남은 높이' 규칙만 쓴다(넘치는 물 0)."""
    crest = rv["trigger_crest_el"]
    if u.get("id") == LEVEE_REPLAY_ID:
        return Levee(crest_elev=crest, breach_floor=crest - 3, label="계획홍수위", **LEVEE_REPLAY)
    return Levee(crest_elev=crest, overflow_width=0.0, label="계획홍수위")


def _river_only(lev, s_fc):
    """물 계산을 하지 않는 지점. 수심은 만들지 않고, 하천 연결(제방 값)이 있으면 수위 예측과 월류 시각만 담는다(advise 의 하천 여유고 규칙용)."""
    r = Result()
    for k in range(361):
        t = k * 0.5
        s = s_fc(t) if (lev and s_fc) else float("nan")
        if lev and s_fc and r.t_overtop is None and s > lev.crest_elev:
            r.t_overtop = t
        r.t.append(t); r.stage.append(s)
    return r


def _label_reasons(st: dict):
    """물 계산만으로 나온 '위험 신호 없음' 문구는 안심 신호로 보이지 않게 바꾼다(다른 모듈이 이 문구를 걸러 낸 뒤에 부른다)."""
    rs = st.get("reasons")
    if rs and _REASSURE in rs:
        lab = st.get("calc_label") or "참고용 (제원 미등록)"
        txt = f"{lab}: " + (NO_CALC if st.get("calc_ok") is False else "물 계산(보조)에서 5cm 도달 예측 값 없음")
        st["reasons"] = [(txt if x == _REASSURE else x) for x in rs]


def status(u: dict, now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now()
    t1 = now.replace(second=0, microsecond=0) - dt.timedelta(minutes=now.minute % 10)
    t0 = t1 - dt.timedelta(hours=3)
    rv, rn = u.get("river"), u["rain"]          # rv 가 없으면 '빗물 기반' 지점(수도권 확장): 하천 수위 없이 강우·수심 예측으로만 판단
    wl = _series("waterlevel", rv["wl_code"], t0, t1, "wl") if rv else []
    rf12 = _series("rainfall", rn["rf_code"], t1 - dt.timedelta(hours=RF_HOURS), t1, "rf")   # 헛알림 줄이기 AI(ctrlgate)는 최근 12시간 비를 본다
    rf = [(t, v) for t, v in rf12 if t > t0]                                                    # 아래 기존 계산은 그대로 3시간
    if rv and not wl:
        return {"id": u["id"], "error": "수위 자료 없음", "checked": now.isoformat(timespec="minutes")}
    if not rv and not rf:
        return {"id": u["id"], "error": "강우 자료 없음", "checked": now.isoformat(timespec="minutes")}
    base = wl[-1][0] if rv else rf[-1][0]
    m = lambda t: (t - base).total_seconds() / 60
    stage = [(m(t), rv["gdt"] + v) for t, v in wl] if rv else []
    rain = [(m(t), v * 6) for t, v in rf] or [(0.0, 0.0)]
    g = u["geometry"]
    import dataclasses
    _ok = {f.name for f in dataclasses.fields(Underpass)}          # 제원 출처(sources)·설계 근거(design) 같은 설명용 키는 엔진에 넘기지 않음
    # 2026-11-24 3단계 입력 구조(jamgi/tiers.py): 등록값 > 공식값 > 법정 상한 안전값·범위. 일반 값 계산이 단계에 반영되고, 안전 쪽·V자 바닥은 보조 신호로만 쓴다.
    from . import tiers
    TR = None
    try:
        TR = tiers.resolve(u)
    except Exception:
        TR = None
    # 2026-11-25: 제원이 확인되지 않은 지점은 기본값(폭·박스 길이·깊이·유입 면적·펌프)으로 채우지 않고 물 계산 자체를 하지 않는다. 단계는 비·하천 규칙만으로 정한다.
    physics = bool(TR and TR["ok"])
    up = Underpass(name=u["name"], **{k: v for k, v in TR["general"].items() if k in _ok and k != "name"}) if physics else None
    linked = rv.get("linked", True) if rv else False
    lev = levee_for(u, rv) if linked else None
    th = Thresholds()
    # 강우 예측: 기상청 초단기예보(향후 6시간 RN1) 우선, 실패 시 최근 1시간 지속 가정
    rain_src, rfc = "지속 가정", persistence_nowcast(rain, 0)
    fc_rows = []
    try:
        from . import kma
        fc_rows = kma.ultra_fcst_rain(u["lat"], u["lon"], now)
    except Exception:
        fc_rows = []
    if fc_rows:
        pts = [(t, v) for t, v in rain if t <= 0] + [(m(t) - 30, v) for t, v in fc_rows]   # 예보 1시간 구간의 중앙
        rain_src = "기상청 초단기예보"
        from .engine import step_series
        rfc = step_series(sorted(pts))
    # v4 강우 예측(우량계 공동 모델 + 레이더) — 준비되어 있으면 앞 1시간을 이것으로, 1시간 뒤부터는 초단기예보(없으면 60분 값 유지)
    v4 = None
    try:
        from . import rainnow
        v4 = rainnow.get(rn["rf_code"])
    except Exception:
        v4 = None
    if v4 and v4.get("ok"):
        from .engine import step_series
        r1, r2 = v4["p30"] * 2, max(0.0, v4["p60"] - v4["p30"]) * 2
        later = [(m(t) - 30, v) for t, v in fc_rows if m(t) - 30 > 60] or [(90.0, v4["p60"])]
        rfc = step_series(sorted([(t, v) for t, v in rain if t <= 0] + [(15.0, r1), (45.0, r2)] + later))
        rain_src = "v4(우량계+레이더)" if v4["source"] == "v4" else "v3(우량계, 레이더 없음)"
    s_fc, ai_view, forecaster = None, None, "추세 외삽"
    if linked:
        try:
            s_fc, ai_view, ai_base = ai_forecast(rv, t1)
        except Exception as e:
            s_fc, ai_view = None, f"AI 예측 실패: {type(e).__name__}"
        if s_fc is not None:
            shift = (ai_base - base).total_seconds() / 60     # AI 기준 시각과 수위 자료 최신 시각 차이(보통 0)
            f_ai = s_fc
            s_fc = lambda t, f=f_ai, d=shift: f(t - d)
            forecaster = f"AI v2 ({ai_view['decision']})"
        else:
            s_fc = trend_nowcast(stage, 0)
    fc = simulate(up, rfc, 180, levee=lev, stage=s_fc, th=th, t0=0) if physics else _river_only(lev, s_fc)
    aux = None
    try:
        aux = _aux_signal(up, TR, rfc, lev, s_fc, th, fc, linked) if physics else None
    except Exception:
        aux = None
    # 최악 조건: 펌프가 멈췄다면(정전·고장·배수구 막힘). 비가 올 때만 계산. '배수가 안 돼요' 제보가 있으면 이 결과로 판단
    pump_off, drain_rep = None, False
    try:
        from . import safety
        drain_rep = safety.drain_reported(u["id"])
    except Exception:
        drain_rep = False
    # 서울 하수관로 수위(jamgi/sewer.py): 근처 하수관이 거의 찼고 지금 비가 오면, 펌프가 물을 내보낼 곳이 없는 조건으로 계산(제보와 같은 방식)
    sew = None
    try:
        from . import sewer
        sew = sewer.for_site(u, now)
    except Exception:
        sew = None
    r1_obs = sum(v for t, v in rf if t > base - dt.timedelta(hours=1))
    sewer_full = bool(sew and sew.get("high")) and (r1_obs >= 5.0 or max(rfc(t) for t in (0, 15, 45)) >= 5.0)
    if physics and up.pump_capacity > 0 and (drain_rep or sewer_full or max(rfc(t) for t in (0, 15, 45, 90)) >= 1.0):
        up_off = dataclasses.replace(up, pump_capacity=0.0)
        fc_off = simulate(up_off, rfc, 180, levee=lev, stage=s_fc, th=th, t0=0)
        if fc_off.t_control is not None and (fc.t_control is None or fc_off.t_control < fc.t_control):
            pump_off = round(fc_off.t_control)
        if drain_rep:
            up, fc = up_off, fc_off
    a = advise(up, 0, fc, levee=lev, stage_now=stage[-1][1] if linked else None, th=th)
    if drain_rep and physics:
        a.reasons.append("'배수가 안 돼요' 제보가 있어 펌프가 멈춘 조건으로 계산했어요")
    elif drain_rep:
        a.reasons.append("'배수가 안 돼요' 제보가 있어요. 제원이 확인되지 않아 물 계산은 하지 않아요")
    elif sewer_full and not physics:
        a.reasons.append(f"근처 하수관이 거의 찼어요(평소보다 +{sew['rise']:.1f}m, {sew['dist_m']}m 거리 수위계). 제원이 확인되지 않아 물 계산은 하지 않아요")
    elif sewer_full and up.pump_capacity > 0:
        # 하수관 기준값은 아직 실제 통제와 맞춰 보지 못한 가정 → 이 신호만으로는 '통제준비'까지만 올린다(즉시통제는 물 계산·제보·통제 정보로만)
        _LV = ["정상", "관심", "주의", "통제준비", "즉시통제"]
        a_s = advise(up_off, 0, fc_off, levee=lev, stage_now=stage[-1][1] if linked else None, th=th)
        cur, lv_s = (_LV.index(a.level) if a.level in _LV else 0), min(_LV.index(a_s.level) if a_s.level in _LV else 0, 3)
        if lv_s > cur:
            a.level, a.reasons = _LV[lv_s], list(a_s.reasons)
            a.lead_control_min, a.lead_danger_min = a_s.lead_control_min, a_s.lead_danger_min
            fc = fc_off
        a.reasons.append(f"근처 하수관이 거의 찼어요(평소보다 +{sew['rise']:.1f}m, {sew['dist_m']}m 거리 수위계) — 펌프 물이 빠지지 못하는 조건으로 계산했어요")
    reasons = list(a.reasons); level = a.level
    depth_fc = stage_fc = None
    try:                                           # 시민 화면 '앞으로 물이 얼마나 찰까요?' — 지금·10·30·60·120분 뒤 예상 수심(같은 모의 결과에서 뽑음)
        def _near(m):
            return min(range(len(fc.t)), key=lambda i: abs(fc.t[i] - m))
        depth_fc = {str(m): round(max(fc.depth[_near(m)], 0.0), 2) for m in (0, 10, 30, 60, 120)} if physics else None
        if linked and s_fc is not None:
            stage_fc = {str(m): round(float(s_fc(m)), 2) for m in (0, 10, 30, 60, 120)}
    except Exception:
        depth_fc = stage_fc = None
    # 2026-11-19 현장 의견 반영: 예전의 '모르면 일찍'(제원 추정·관측소 멀면 기준을 낮춰 시민에게 먼저 알림, jamgi 2026-11-15)은 없앴다.
    #   모르는 곳은 시민에게 일찍 알리는 대신 담당자에게 '확인 요청'(CCTV 먼저 볼 곳)으로 올린다 — jamgi/rainconf.py.
    #   (관측소가 멀수록 센 비를 놓치는 비율이 늘어난다는 2026-11-15 검증은 그대로 유효 → rain_ev.watch_far 로 담당자에게만 알림)
    km_g = rn.get("km")
    K = 1.0
    cautious = False
    CNOTE = ""
    rmax = max([v for _, v in fc_rows], default=0.0)
    if rmax >= 30 * K and level == "정상":
        level = "관심"; reasons = [f"기상청 초단기예보: 향후 6시간 최대 시간당 {rmax:.0f}mm" + (CNOTE if cautious and rmax < 30 else "")]
    elif rmax >= 30 * K:
        reasons.append(f"기상청 초단기예보: 향후 6시간 최대 시간당 {rmax:.0f}mm")
    v4info = None
    if v4 and v4.get("ok"):
        s30, s60 = v4["safe30"], v4["safe60"]
        v4info = {"source": v4["source"], "base": v4["base"], "p30": round(v4["p30"], 1), "p60": round(v4["p60"], 1),
                  "v3_30": round(v4["v3_30"], 1), "v3_60": round(v4["v3_60"], 1), "safe30": round(s30, 1), "safe60": round(s60, 1), "vec": v4.get("vec")}
        if s60 >= 10.0 * K or s30 >= 5.0 * K:          # 안전장치: 우량계·레이더 중 큰 값이 '강한 비 기준의 50%' 이상이면 경보 단계만 올림(내리지 않음)
            msg = "기상청 레이더에 강한 비구름이 이 지역으로 다가오는 모습이 보여요(관측 기준, 기상청 예보는 따로 확인하세요)"
            if level == "정상":
                level = "관심"; reasons = [msg]
            else:
                reasons.append(msg)
    # 관측 비 안전장치(2026-10-18 실측 반영): 지금 실제로 내린 비가 세면 단계를 올림(내리지 않음).
    # 기준은 기상청 호우 기준을 빌린 값이라 실측으로 계속 보정 예정.
    r1 = sum(v for t, v in rf if t > base - dt.timedelta(hours=1))
    r3 = sum(v for _, v in rf)
    # 10분 전 같은 계산(2회 연속 확인용, 현장 의견 반영 2026-11-19) — 한 번 튄 값으로 단계를 올리지 않는다
    sm = lambda h, off=0: sum(v for t, v in rf12 if base - dt.timedelta(hours=h, minutes=off) < t <= base - dt.timedelta(minutes=off))
    r1p, r3p = sm(1, 10), sm(3, 10)
    pt_r1, pt_note = None, ""
    from . import rainconf
    near_heavy = r1 >= 15 or r3 >= 30 or rmax >= 15 or (v4 and v4.get("ok") and v4.get("safe60", 0) >= 15)   # 센 비 조짐이 있을 때만 보조 근거를 받는다(호출 폭주 방지)
    second, alts_txt = [], []
    grade_g = [(km_g if km_g is not None else 99.0, r1, r3, r1p)]      # 비 확인 등급 확률용(jamgi/raingrade.py): 가까운 순 우량계 (거리, 1h, 3h, 10분 전 1h)
    if near_heavy:
        try:
            from . import kma
            pt_r1 = kma.ultra_ncst_rain(u["lat"], u["lon"], now)         # 그 지점 격자의 기상청 실황 비(근거로만 쓴다)
        except Exception:
            pt_r1 = None
        for a_ in rainconf.alts(u["id"]):
            try:
                ar = _series("rainfall", a_["code"], t1 - dt.timedelta(hours=RF_HOURS), t1, "rf")
            except Exception:
                ar = []
            if not ar:
                continue
            a1 = sum(v for t, v in ar if t > base - dt.timedelta(hours=1)); a3 = sum(v for t, v in ar if t > base - dt.timedelta(hours=3))
            a1p = sum(v for t, v in ar if base - dt.timedelta(hours=1, minutes=10) < t <= base - dt.timedelta(minutes=10))
            grade_g.append((float(a_["km"]), a1, a3, a1p))
            alts_txt.append(f"보조 {a_['name']} {a_['km']:.1f}km · 1시간 {a1:.0f}mm")
            if a1 >= 15 or a3 >= 30:
                second.append(f"{a_['name']}({a_['km']:.1f}km, 1시간 {a1:.0f}mm)")
        if pt_r1 is not None and pt_r1 >= 15:
            second.append(f"기상청 실황({pt_r1:.0f}mm)")
        if v4 and v4.get("ok") and v4.get("source") == "v4" and v4.get("safe60", 0) >= 20:
            second.append("레이더 예측")
    heavy_now, heavy_prev = rainconf.heavy(r1, r3), rainconf.heavy(r1p, r3p)
    k_old = 1.0 if (km_g is None or km_g <= 6) else 0.8 if km_g <= 10 else 0.65
    r6 = sm(6) if rf12 else r3
    rain_ev = {"rf_name": rn.get("rf_name", ""), "km": km_g, "r1": round(r1, 1), "r3": round(r3, 1), "r6": round(r6, 1), "r1p": round(r1p, 1), "r3p": round(r3p, 1), "heavy_now": heavy_now, "two": heavy_now and heavy_prev,
               "pre_two": bool(rainconf.pre(r1, r3) and rainconf.pre(r1p, r3p)),
               "second": second, "alts_txt": alts_txt, "pt_r1": pt_r1,
               "watch_far": bool(k_old < 1.0 and not heavy_now and rainconf.heavy(r1, r3, k_old)), "watch_k": k_old}
    if near_heavy:
        try:
            from . import kmaaws                      # 기상청 AWS(좌표 파일이 있을 때만) — 우량계가 먼 지하차도 보완
            for a_ in kmaaws.near(u["lat"], u["lon"]):
                grade_g.append(a_)
                if a_[1] >= 15:
                    second.append(f"기상청 AWS({a_[0]:.1f}km, 1시간 {a_[1]:.0f}mm)")
        except Exception:
            pass
        try:
            from . import raingrade
            p_ = raingrade.score(sorted(grade_g), base.month)
            rain_ev["p_heavy"] = None if p_ is None else round(p_, 3)
        except Exception:
            pass
    LV = ["정상", "관심", "주의", "통제준비", "즉시통제"]
    obs_lv, obs_msg = 0, ""
    # 헛알림 줄이기(2026-11-17, jamgi/ctrlgate.py): 관측소가 가깝고 제원이 확인된 곳은 '비 양 규칙' 대신
    # 실제 통제 1,003건으로 학습한 점수로 단계를 정한다(12시간 비의 흐름까지 봄). 큰 비(주의 규칙)는 점수가 낮아도 최소 '관심'.
    # 불확실한 곳(cautious)은 '모르면 일찍' 원칙대로 예전 규칙(기준 ×K)을 그대로 쓴다. 모델이 없으면 예전 규칙.
    gate = gate_p = None
    try:                                           # 2026-11-19: 제원·관측소 거리와 상관없이 모든 지점에 적용(예전엔 '확실한 곳'만)
        from . import ctrlgate
        last10 = rf12[-1][1] if rf12 else 0.0
        prev10 = next((v for t, v in rf12 if t == base - dt.timedelta(minutes=10)), 0.0)
        gate = ctrlgate.gate(last10, r1, r3, sm(6), sm(12), base.hour, u["lat"], u["lon"])
        gate_p = ctrlgate.gate(prev10, r1p, r3p, sm(6, 10), sm(12, 10), (base - dt.timedelta(minutes=10)).hour, u["lat"], u["lon"])
    except Exception:
        gate = gate_p = None
    big = (r1 >= 50 and r1p >= 50) or (r3 >= 60 and r3p >= 60)          # 10분 간격으로 2번 연속 넘어야 인정
    if gate is not None and gate_p is not None:
        if gate["caution"] and gate_p["caution"]:
            obs_lv, obs_msg = 2, f"지금 내리는 비가 과거 실제 통제 때와 비슷해요(최근 1시간 {r1:.0f}mm · 3시간 {r3:.0f}mm · 12시간 {sm(12):.0f}mm)"
        elif (gate["interest"] and gate_p["interest"]) or big:
            obs_lv, obs_msg = 1, f"지금 강한 비가 오고 있어요(최근 1시간 {r1:.0f}mm · 3시간 {r3:.0f}mm)"
    elif big:
        obs_lv, obs_msg = 2, f"지금 실제로 많은 비가 오고 있어요(최근 1시간 {r1:.0f}mm · 3시간 {r3:.0f}mm)"
    elif r1 >= 30 and r1p >= 30:
        obs_lv, obs_msg = 1, f"지금 강한 비가 오고 있어요(최근 1시간 {r1:.0f}mm)"
    if obs_lv:
        cur = LV.index(level) if level in LV else 0
        if obs_lv > cur:
            reasons = [obs_msg] if cur == 0 else [obs_msg] + reasons; level = LV[obs_lv]
        else:
            reasons.append(obs_msg)
    if sew and sew.get("rising") and not sewer_full and (r1_obs >= 1.0 or max(rfc(t) for t in (0, 15, 45)) >= 1.0):   # 비가 없을 때 오르는 건 공사·자료 이상일 수 있어 알리지 않음
        reasons.append(f"근처 하수관 수위가 오르고 있어요(평소보다 +{sew['rise']:.1f}m, 30분 새 +{sew['rate30']:.1f}m · {sew['dist_m']}m 거리 수위계)")
    a.level, a.reasons = level, reasons
    return {"id": u["id"], "name": u["name"], "group": u.get("group", ""), "linked": linked,
            "wl_name": rv["wl_name"] if rv else "", "rf_name": rn["rf_name"], "obs_time": base.strftime("%m-%d %H:%M"),
            "wl": wl[-1][1] if wl else None, "wl_el": round(stage[-1][1], 2) if stage else None, "pfh": rv["pfh"] if rv else None,
            "to_pfh": round(rv["pfh"] - wl[-1][1], 2) if (rv and wl) else None,
            "rain_1h": round(sum(v for t, v in rf if t > base - dt.timedelta(hours=1)), 1),
            "level": a.level, "reasons": a.reasons, "trigger_note": rv["trigger_note"] if rv else "하천 수위 없이 강우·수심 예측으로 판단",
            "history": [{"t": t.strftime("%H:%M"), "wl": v} for t, v in wl],
            "rain_source": rain_src, "rain_fcst": [{"t": t.strftime("%H:%M"), "mm": v} for t, v in fc_rows],
            "rain_fcst_max": max([v for _, v in fc_rows], default=0.0),
            "forecaster": forecaster if linked else "하천 비연결(빗물만)",
            "ai": ai_view if isinstance(ai_view, dict) else None,
            "ai_note": ai_view if isinstance(ai_view, str) else None,
            "rain_v4": v4info,
            "lead_control_min": a.lead_control_min, "lead_danger_min": a.lead_danger_min, "lead_control_pump_off": pump_off,
            "depth_fc": depth_fc, "stage_fc": stage_fc, "cautious": cautious, "caution_k": K, "gauge_km": km_g, "point_rain_1h": pt_r1, "ctrl_gate": gate, "rain_ev": rain_ev,
            "sewer": sew, "sewer_full": sewer_full,
            "levee_replay": u.get("id") == LEVEE_REPLAY_ID,
            "rain_next": None if physics else [round(float(rfc(t)), 3) for t in range(181)],      # 화면용 추정(jamgi/estimate.py)에만 씀
            "tier": TR["tier"] if TR else None, "tier_name": TR["tier_name"] if TR else "입력 확인 실패", "calc_ok": physics,
            "inputs": _inputs_view(TR), "aux": aux,
            "calc_label": TR.get("calc_label") if TR else "참고용 (제원 미등록)",
            "calc_note": "지하차도 물 계산은 보조 신호예요. 경고는 하천 수위와 강우 관측 규칙이 중심이에요" if physics else NO_CALC,
            "checked": now.isoformat(timespec="minutes")}



def caution_k(u: dict, km_g) -> float:
    """(옛) 불확실한 지점의 기준 배수. 2026-11-19 현장 의견에 따라 더 이상 기준을 낮추지 않는다 → 항상 1.0.
    거리별 놓침 근거(out/k_check.json)는 담당자 화면 '확인 요청'(rainconf.watch_far)에만 쓴다."""
    return 1.0


def prefetch(cfgs: list, now: dt.datetime | None = None, workers: int = 8, hr_workers: int = 3) -> dict:
    """수백 곳을 순서대로 받으면 오래 걸리므로, 겹치는 관측소·예보 격자를 한 번씩만 동시에 받아 둔다. 실패해도 조용히 넘어간다."""
    from concurrent.futures import ThreadPoolExecutor
    now = now or dt.datetime.now()
    t1 = now.replace(second=0, microsecond=0) - dt.timedelta(minutes=now.minute % 10)
    t0 = t1 - dt.timedelta(hours=3)
    jobs, cells = set(), {}
    for u in cfgs:
        if "rain" not in u:
            continue
        jobs.add(("rainfall", u["rain"]["rf_code"]))
        if u.get("river"):
            jobs.add(("waterlevel", u["river"]["wl_code"]))
        try:
            from . import kma
            cells.setdefault(kma.latlon_to_grid(u["lat"], u["lon"]), (u["lat"], u["lon"]))
        except Exception:
            pass

    def one(j):
        _series(j[0], j[1], t0 if j[0] == "waterlevel" else t1 - dt.timedelta(hours=RF_HOURS), t1, "wl" if j[0] == "waterlevel" else "rf")

    def fc(ll):
        from . import kma
        try:
            kma.ultra_fcst_rain(ll[0], ll[1], now)
        except Exception:
            pass
    with ThreadPoolExecutor(min(workers, hr_workers)) as ex:      # 홍수통제소는 동시 호출에 약해 적게
        list(ex.map(one, sorted(jobs)))
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(fc, list(cells.values())))
    return {"series": len(jobs), "grids": len(cells)}


def all_status() -> list:
    """5분 캐시 + 동시 요청 한 번만 계산(공개 시 외부 API 호출 폭주·키 한도 소진 방지). 오류 문장은 화면에 내보내지 않는다.
    대상 = 시범 지점 + 수도권 확장 지점(data/metro_underpasses.json)."""
    if _cache.get("t", 0) > time.time() - TTL:
        return _cache["v"]
    if "v" in _cache:                              # 이미 계산해 둔 값이 있으면 바로 돌려주고, 새 계산은 뒤에서 한다
        if not _bg.get("on"):                      # (전국 1,000곳 계산이 30초를 넘으면 화면 요청이 끊기므로 기다리게 하지 않는다)
            _bg["on"] = True
            def _run():
                try:
                    _compute()
                finally:
                    _bg["on"] = False
            threading.Thread(target=_run, daemon=True).start()
        return _cache["v"]
    return _compute()


_bg: dict = {}


def _compute() -> list:
    with _lock:
        if _cache.get("t", 0) > time.time() - TTL:
            return _cache["v"]
        out = []
        cfgs = [u for u in C.load_all() if "rain" in u]
        try:
            prefetch(cfgs)
        except Exception:
            pass
        try:
            from . import kmawarn
            _wcur = kmawarn.now()                          # 기상청 호우특보 — 한 번만 받아 모든 지하차도에 씀
        except Exception:
            _wcur = None
        for u in cfgs:
            try:
                st = status(u)
                try:
                    from . import kmawarn
                    kmawarn.apply(st, u, _wcur or {})
                except Exception:
                    pass
                try:
                    from . import riverwatch, safety
                    riverwatch.apply(st, u)
                    safety.apply(st)
                except Exception:
                    pass
                try:
                    from . import release
                    release.apply(st, u)                   # 2026-11-25 경보 해제: 비가 그치고 하천 수위가 내려가면 '관심'으로
                except Exception:
                    pass
                try:
                    from . import rainconf
                    rainconf.apply(st, u)                  # 비 확인 등급 A/B/C · 시민 표시 단계 · 담당자 확인 요청(현장 의견 반영 2026-11-19)
                except Exception:
                    pass
                _label_reasons(st)
                try:                                   # 화면 표시 전용 추정 시각. 단계 계산이 모두 끝난 뒤에 붙인다
                    from . import estimate
                    estimate.apply(st, u)
                except Exception:
                    st.pop("rain_next", None)
                out.append(st)
            except Exception as e:
                out.append({"id": u["id"], "name": u["name"], "error": "계산 실패", "_detail": S.mask(f"{type(e).__name__}: {e}")})
        _station.clear()
        try:
            from . import opslog
            opslog.log_all(out)
        except Exception:
            pass
        _cache.update(t=time.time(), v=out)
        return _cache["v"]
