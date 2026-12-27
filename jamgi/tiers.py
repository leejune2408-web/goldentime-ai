"""입력 값 3단계 구조 (2026-11-24 개편)

① 법정 상한 안전 계산 — 값이 없는 곳은 '추정'을 쓰지 않고 근거가 있는 안전값이나 범위로 계산한다.
② 도로대장 등록 — 지자체가 등록한 값(jamgi/registry.py)은 항상 ①보다 우선하고, 있으면 그 지점은 정밀 계산으로 바뀐다.
③ 보정 — 실제 통제·침수 기록으로 보정할 자리(calibration)만 만들어 두었다. 지금 값은 바꾸지 않는다.

출처 등급(화면에 그대로 쓴다): 공식 / 등록 / 법정 상한 안전값 / 미확인(범위)   (확인이 안 된 값은 '확인 필요')

규칙
  · 경사   : 도로의 구조·시설 기준에 관한 규칙 제25조 제1항 표(지하차도는 '산지등' 열) + 1%. 설계속도를 모르면 표에서 가장 가파른 값(16%+1%).
  · 깊이   : 내공 높이 이상(= 내공 높이). 5cm·15cm 도달 시각에는 영향이 없고 만수 이후 계산에만 쓰인다(3-1 확인).
  · 내공 높이: 공식 값이 없으면 도로 건축한계 높이 4.5m.
  · 펌프   : 등록·공식 값만 단계용 물 계산에 쓴다. 없으면 추정하지 않고 단계용 물 계산을 하지 않는다(2026-11-25).
             실제÷지침 비율(data/pump_ratio.json, 표본 4곳)은 '만약 ~라면' 화면에서 범위의 양 끝을 보여 줄 때만 쓴다.
  · 유입 면적: 하한은 노면(박스+램프)×폭 그대로(×1.0). 상한은 옛 추정(×1.3, 램프 6%·깊이+1.5m)을 '근거 없는 시험값'으로 범위 끝에만 쓴다.
  · 폭     : 공식 자료가 있을 때만 쓴다. 없고 펌프·면적도 추정이면 폭은 계산 결과에 영향이 없어 기준 폭 1m 로 계산한다.
             펌프나 면적이 등록되어 폭이 결과에 영향을 주면 공식 폭 분포(중앙값~90분위)를 범위로 쓴다(미확인(범위)).
"""
from __future__ import annotations
import json, math, os, statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RATIO_FILE = ROOT / "data" / "pump_ratio.json"
G_OFFICIAL, G_REG, G_LEGAL, G_RANGE, G_CHECK = "공식", "등록", "법정 상한 안전값", "미확인(범위)", "확인 필요"
GRADES = (G_OFFICIAL, G_REG, G_LEGAL, G_RANGE)
AREA_HIGH_K = 1.3          # 옛 추정(근거 없음). 범위의 상한으로만 쓴다
CLEARANCE_LEGAL = 4.5      # 도로 건축한계 높이(차도)

# 규칙 제25조 제1항 최대 종단경사(%) 중 '산지등' 열의 도로 구분별 최댓값. 지하차도는 산지등 기준을 쓴다(조문 비고). 1%를 더해 쓸 수 있다.
SLOPE_BY_SPEED = {120: 4, 110: 5, 100: 6, 90: 6, 80: 9, 70: 10, 60: 13, 50: 14, 40: 15, 30: 16, 20: 16}
SLOPE_SRC = "도로의 구조·시설 기준에 관한 규칙 제25조 제1항(산지등)+1%"


def legal_slope(speed=None):
    """(경사 비율, 근거 문장). 설계속도를 모르면 가장 가파른 값."""
    if speed:
        ks = [k for k in SLOPE_BY_SPEED if k >= speed]
        k = min(ks) if ks else 120
        return (SLOPE_BY_SPEED[k] + 1) / 100, f"{SLOPE_SRC}: 속도 {k}km/h 이하 {SLOPE_BY_SPEED[k]}%+1% = {SLOPE_BY_SPEED[k]+1}% (표시 제한속도 {speed}km/h 사용)"
    m = max(SLOPE_BY_SPEED.values())
    return (m + 1) / 100, f"{SLOPE_SRC}: 설계속도를 몰라 표에서 가장 가파른 {m}%+1% = {m+1}%"


_ratio = {"v": None}


def pump_ratio() -> dict:
    if _ratio["v"] is None:
        try:
            _ratio["v"] = json.loads(RATIO_FILE.read_text(encoding="utf-8"))
        except Exception:
            _ratio["v"] = {}
    return _ratio["v"]


_wd = {"v": None}


def width_dist() -> tuple:
    """공식 폭이 있는 지점들의 폭 분포(중앙값, 90분위)"""
    if _wd["v"] is None:
        try:
            from . import cfg
            ws = sorted(float(u["geometry"]["width"]) for u in cfg.load_base()
                        if _official_val(u, "width") is not None)
            _wd["v"] = (statistics.median(ws), ws[int(0.9 * (len(ws) - 1))], len(ws)) if ws else (None, None, 0)
        except Exception:
            _wd["v"] = (None, None, 0)
    return _wd["v"]


_OFF_WORDS = ("공식", "지도 실측", "항공사진 실측")


def _grade_of(u, f):
    g = u.get("geometry") or {}
    gr = g.get("grade")
    src = (g.get("sources") or {}).get(f, "")
    if isinstance(gr, dict) and gr.get(f):
        return gr[f]
    if f in ("box_length", "pump_capacity", "width", "clearance") and "추정" not in src and "가정" not in src and "지침" not in src             and any(w in src for w in ("정보공개", "국토부", "행안부", "현황")):
        return "공식"
    return None


def _official_val(u, f):
    """공식(또는 실측) 값이면 값, 아니면 None. 폭은 '차로수 환산(역산)'도 공식 차로수에서 나온 값이라 인정한다."""
    g = u.get("geometry") or {}
    v = g.get(f)
    gr = _grade_of(u, f)
    if v is None or gr is None:
        return None
    if f == "width" and gr == "역산":
        return v
    if f == "pump_capacity" and gr in ("역산",):
        return None            # 출력(kW)에 경험식을 곱한 값이라 실제 용량으로 보지 않는다
    return v if any(w in gr for w in _OFF_WORDS) else None


def _src(u, f, default=""):
    return ((u.get("geometry") or {}).get("sources") or {}).get(f, default)


def resolve(u: dict, reg: dict | None = None) -> dict:
    """한 지점의 입력을 등급·범위와 함께 풀고, 엔진에 넣을 일반/안전 두 가지 제원을 만든다."""
    if reg is None:
        try:
            from . import registry
            reg = registry.get(u.get("id")) or {}
        except Exception:
            reg = {}
    g0 = u.get("geometry") or {}
    inp: dict = {}

    def put(key, label, value, grade, source, low=None, high=None, unit=""):
        inp[key] = {"label": label, "value": value, "low": low, "high": high, "grade": grade, "source": source, "unit": unit}

    # ---- 박스 길이
    if reg.get("box_length") is not None:
        box, gbox, sbox = float(reg["box_length"]), G_REG, "지자체 등록"
    else:
        box = _official_val(u, "box_length")
        gbox, sbox = G_OFFICIAL, _src(u, "box_length")
        if box is None:
            box = g0.get("box_length"); gbox, sbox = G_CHECK, "공식 자료로 확인되지 않음"
    put("box_length", "구체(박스) 연장", box, gbox, sbox, unit="m")
    # ---- 내공 높이·깊이
    if reg.get("clearance") is not None:
        clr, gclr, sclr = float(reg["clearance"]), G_REG, "지자체 등록"
    else:
        clr = _official_val(u, "clearance")
        gclr, sclr = G_OFFICIAL, _src(u, "clearance")
        if clr is None:
            clr, gclr, sclr = CLEARANCE_LEGAL, G_LEGAL, "도로 건축한계 높이(차도) 4.5m"
    put("clearance", "구체(내공) 높이", clr, gclr, sclr, unit="m")
    put("portal_depth", "입구까지 깊이", clr, G_LEGAL, "내공 높이 이상으로 둠(만수 이후 계산에만 쓰임, 5cm·15cm 시각에는 영향 없음)", unit="m")
    if reg.get("limit_height") is not None:
        put("limit_height", "통행제한 높이", float(reg["limit_height"]), G_REG, "지자체 등록", unit="m")
    if reg.get("total_length") is not None:
        put("total_length", "총연장", float(reg["total_length"]), G_REG, "지자체 등록", unit="m")
    # ---- 경사
    ramp_each = None
    if reg.get("slope") is not None:
        slope, gsl, ssl = float(reg["slope"]), G_REG, "지자체 등록"
    elif reg.get("total_length") is not None and box is not None and reg["total_length"] > box:
        ramp_each = (float(reg["total_length"]) - box) / 2
        slope, gsl, ssl = clr / ramp_each, G_REG, "등록한 총연장−박스 연장과 높이에서 계산"
    else:
        speed = (u.get("geometry_api") or {}).get("speed_limit")
        slope, ssl = legal_slope(speed); gsl = G_LEGAL
    put("slope", "종단경사", round(slope, 4), gsl, ssl, unit="비율")
    if ramp_each is None:
        ramp_each = clr / slope
    # ---- 폭
    if reg.get("width") is not None:
        w, gw, sw = float(reg["width"]), G_REG, "지자체 등록"
    else:
        w = _official_val(u, "width"); gw, sw = G_OFFICIAL, _src(u, "width")
        if w is None:
            w = None
            gw = G_CHECK if isinstance(g0.get("grade"), dict) and g0["grade"].get("width") == G_CHECK else G_RANGE
            sw = _src(u, "width") if gw == G_CHECK else "공식 자료 없음"
    # ---- 펌프
    pump_known = None
    if reg.get("pump_count") is not None and reg.get("pump_each_m3min") is not None:
        pump_known = reg["pump_count"] * reg["pump_each_m3min"] / 60.0
        gp, sp = G_REG, f"지자체 등록 {reg['pump_count']:g}대×{reg['pump_each_m3min']:g}㎥/분"
    else:
        pv = _official_val(u, "pump_capacity")
        if pv is not None:
            pump_known, gp, sp = float(pv), G_OFFICIAL, _src(u, "pump_capacity")
    area_reg = reg.get("catchment_area")
    need_w = w is None and (pump_known is not None or area_reg is not None)
    wmed, w90, nw = width_dist()
    if w is not None:
        wg = ws = w
    elif need_w and wmed:
        wg, ws = wmed, w90
        base_s = sw if gw == G_CHECK else "공식 자료 없음"
        gw, sw = (G_CHECK if gw == G_CHECK else G_RANGE), f"{base_s}. 계산에는 공식 폭이 있는 {nw}곳의 중앙값 {wmed:g}m ~ 90분위 {w90:g}m 범위를 씀"
    else:
        wg = ws = 1.0
        sw = (sw or "공식 자료 없음") + " (폭이 달라져도 5cm·15cm 계산 결과가 같아 기준 폭 1m 로 계산)"
    put("width", "차도 폭", w, gw, sw, low=wg if need_w else None, high=ws if need_w else None, unit="m")
    # ---- 유입 면적
    ramp_len_low = 2 * ramp_each
    if box is None and area_reg is None:          # 2026-11-25: 박스 길이를 모르면 기본값으로 채우지 않는다 → 면적·펌프·물 계산 없음
        put("catchment_area", "빗물이 모이는 면적", None, G_CHECK, "박스 길이를 몰라 정하지 않음", unit="㎡")
        if pump_known is not None:
            put("pump_capacity", "펌프 용량", round(pump_known, 4), gp, sp, unit="㎥/s")
        else:
            put("pump_capacity", "펌프 용량", None, G_CHECK, "박스 길이를 몰라 정하지 않음", unit="㎥/s")
        return dict(_finish(u, reg, inp, None, None, False, pump_known, area_reg), display_range=None)
    if area_reg is not None:
        a_lo = a_hi = float(area_reg); ga, sa = G_REG, "지자체 등록"
        a_lo_s = a_hi_s = a_lo
    else:
        a_lo = (box + ramp_len_low) * wg
        a_hi = (box + 2 * (clr + 1.5) / 0.06) * ws * AREA_HIGH_K
        a_lo_s = (box + ramp_len_low) * ws
        ga = G_RANGE
        sa = "하한 = (박스+램프)×폭(노면 그대로), 상한 = 옛 추정(램프 6%·깊이+1.5m·×1.3, 근거 없는 시험값)"
    put("catchment_area", "빗물이 모이는 면적", None if ga == G_RANGE else a_lo, ga, sa, low=a_lo if ga == G_RANGE else None, high=a_hi if ga == G_RANGE else None, unit="㎡")
    # ---- 펌프 계산값
    ratio = pump_ratio()
    nr = bool(u.get("near_river"))
    q_g = q_s = None
    if pump_known is not None:
        q_g = q_s = pump_known
        put("pump_capacity", "펌프 용량", round(pump_known, 4), gp, sp, unit="㎥/s")
    else:
        # 2026-11-25: 표본 4곳 비율로 만든 펌프 추정값은 단계 계산에 쓰지 않는다. 펌프가 확인되지 않으면 단계용 물 계산을 하지 않는다.
        put("pump_capacity", "펌프 용량", None, G_CHECK, "등록·공식 값 없음. 추정하지 않아 단계용 물 계산을 하지 않음", unit="㎥/s")
    base = dict(slope_in=slope, slope_out=slope, portal_depth=clr, clearance=clr, box_length=box, runoff_coef=0.9, pump_fail_depth=1.0)
    have_box = gbox != G_CHECK and box is not None
    ok = pump_known is not None and have_box
    gen = dict(base, width=wg, catchment_area=a_lo, pump_capacity=pump_known) if ok else None
    safe = dict(base, width=ws, catchment_area=a_hi if area_reg is None else a_lo, pump_capacity=pump_known) if ok else None
    out = _finish(u, reg, inp, gen, safe, ok, pump_known, area_reg)
    out["display_range"] = _display_range(u, base, wg, ws, a_lo, a_hi if area_reg is None else a_lo, pump_known, nr) if have_box else None
    return out


def _display_range(u, base, wg, ws, a_lo, a_hi, pump_known, nr):
    """'만약 ~라면'(예보 아님) 화면 전용: 모르는 값은 범위의 양 끝으로만 보여 준다. 단계·알림 코드는 이 값을 쓰지 않는다."""
    slow = dict(base, width=wg, catchment_area=a_lo, pump_capacity=pump_known)
    fast = dict(base, width=ws, catchment_area=a_hi, pump_capacity=pump_known)
    if pump_known is None:
        ratio = pump_ratio()
        try:
            from . import design as D
            pg = D.pump_design(a_lo, u["lat"], u["lon"], near_river=nr)
            ph = D.pump_design(a_hi, u["lat"], u["lon"], near_river=nr)
        except Exception:
            pg = ph = None
        if not (pg and ph and ratio.get("hi") is not None):
            return None
        slow["pump_capacity"] = pg["pump_guideline"] * ratio["hi"]
        fast["pump_capacity"] = ph["pump_guideline"] * ratio["safe"]
    return {"fast": fast, "slow": slow, "pump_known": pump_known is not None}


def _finish(u: dict, reg: dict, inp: dict, gen, safe, ok: bool, pump_known, area_reg) -> dict:
    """등급 정리와 반환 값"""
    g0 = u.get("geometry") or {}

    def put(key, label, value, grade, source, low=None, high=None, unit=""):
        inp[key] = {"label": label, "value": value, "low": low, "high": high, "grade": grade, "source": source, "unit": unit}

    put("pump_fail_depth", "펌프가 서는 수심", 1.0, G_RANGE, "자료 없음. 0.5~2.0m로 바꿔도 5cm·15cm 도달 시각은 같음(3-1)", low=0.5, high=2.0, unit="m")
    precise = bool(reg) and pump_known is not None and (area_reg is not None or (g0 and False))
    tier = 2 if reg else 1
    unsure = [k for k in ("pump_capacity", "catchment_area", "width") if inp.get(k, {}).get("grade") in (G_RANGE, G_CHECK)]
    precise = bool(reg) and not unsure and ok
    calc_label = "정밀 계산(도로대장 등록)" if precise else ("참고용 (제원 일부만 등록)" if reg else "참고용 (제원 미등록)")
    return {"inputs": inp, "general": gen, "safe": safe, "ok": ok, "tier": tier, "precise": precise, "calc_label": calc_label,
            "tier_name": "② 도로대장 등록" if tier == 2 else "① 법정 상한 값으로 계산",
            "ranged": bool(ok and (gen != safe)), "range_fields": [k for k, v in inp.items() if v["grade"] == G_RANGE],
            "needs": [k for k, v in inp.items() if v["grade"] in (G_RANGE, G_CHECK) and k in ("pump_capacity", "catchment_area", "width")]}


def grade_counts(rs: list) -> dict:
    """여러 지점 resolve 결과의 입력별 등급 개수"""
    out = {}
    for r in rs:
        for k, v in r["inputs"].items():
            out.setdefault(k, {}).setdefault(v["grade"], 0)
            out[k][v["grade"]] += 1
    return out


# ---- ③ 보정 자리 (지금은 값을 바꾸지 않는다)
CALIB_FILE = ROOT / "out" / "calibration.json"


def calibration(uid: str) -> dict:
    """실제 통제·침수 기록이 쌓이면 지점별 보정 값을 여기에 둔다. 지금은 비어 있고 계산에 쓰지 않는다."""
    try:
        return (json.loads(CALIB_FILE.read_text(encoding="utf-8")) or {}).get(uid, {})
    except Exception:
        return {}
