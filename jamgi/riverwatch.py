"""하천 옆 지하차도 감시(전국 확장) — 제방 넘침·붕괴 위험을 비와 따로 본다

대상: 하천망 300m 안에 있는 지하차도 중, 2.5km 안에 홍수통제소 수위 관측소가 있는 곳(data/river_links.json)
규칙(홍수통제소가 관측소마다 정한 기준 수위 사용: att=관심, wrn=홍수주의보, alm=홍수경보, srs=심각)
  · 지금 수위 ≥ 홍수주의보 수위(wrn)     → 주의  (홍수경보 수위(alm) 이상이면 '제방 넘침·붕괴 위험' 문구)
  · 지금 수위 ≥ 관심 수위(att)           → 관심
  · 관심 수위 이상이 3시간 넘게 이어짐   → 한 단계 위(최대 주의) "높은 물이 오래 이어져 제방이 약해질 수 있어요(붕괴 주의)"
  · 하천 수위 AI(models/wl_ai_global.json)가 2시간 안에 홍수주의보 수위 도달 예측 → 주의(이미 관심 수위 이상일 때만, 아니면 관심),
    관심 수위 도달 예측 → 관심. AI 는 물이 불어날 때만 계산한다(관심 수위 1m 아래까지 올라오거나 1시간 10cm 넘게 상승)
  ※ 11/13 수정: 예전 문구는 att 를 '홍수주의보', wrn 을 '홍수경보'로 잘못 불렀다(단계 판단 숫자는 그대로, 문구만 바로잡음)
  · (11/23 추가, 관측값만 씀) 홍수경보 수위(alm) 이상이고 1시간 전보다 오르는 중 → 통제준비(우회 권장)
  · (11/23 추가) 계획홍수위(srs, 없으면 pfh) 이상, 또는 홍수경보 수위 이상에서 최근 1시간 상승 속도 그대로면 60분 안에
    계획홍수위 → 즉시통제(진입 자제 권고). 하천 옆 통제 545건 재계산에서 '계획홍수위 넘으면 통제' 단순 규칙보다 늦은 적 0건
제방이 언제 무너질지는 누구도 정확히 예측할 수 없으므로, 시각을 맞히려 하지 않고 '위험한 상태가 오래 이어지는지'로 미리 알린다.
댐 방류도 하류 수위계에 먼저 나타나므로 이 감시가 함께 잡는다."""
from __future__ import annotations
import datetime as dt, json, time
from . import names as _nm
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINKS = ROOT / "data" / "river_links.json"
LEVELS = ["정상", "관심", "주의", "통제준비", "즉시통제"]
_links = {"t": 0.0, "v": {}}


def links() -> dict:
    if time.time() - _links["t"] > 600:
        try:
            v = json.loads(_nm.fix_text(LINKS.read_text(encoding="utf-8")))
        except Exception:
            v = {}
        try:                                            # 서울 보강(seoulfix)으로 새로 넣은 하천 옆 지하차도의 수위 관측소 연결
            add = json.loads(_nm.fix_text((ROOT / "out" / "seoul_add.json").read_text(encoding="utf-8"))).get("links") or {}
            v = {**add, **v}
        except Exception:
            pass
        _links["v"] = v
        _links["t"] = time.time()
    return _links["v"]


def _hist(code: str, now: dt.datetime, hours: int = 4):
    from . import live
    t1 = now.replace(second=0, microsecond=0) - dt.timedelta(minutes=now.minute % 10)
    return live._series("waterlevel", code, t1 - dt.timedelta(hours=hours), t1, "wl")


def judge(lk: dict, rows: list, ai_fc: dict | None = None, info_flag: dict | None = None):
    """rows: [(시각, 수위m)] 오래된 것부터. 반환 (단계 0~2, 이유, 화면용 정보)"""
    if not rows:
        return 0, "", None
    att, wrn, alm = lk.get("att"), lk.get("wrn"), lk.get("alm")
    now_t, wl = rows[-1]
    lv, why = 0, ""
    if alm is not None and wl >= alm:
        lv, why = 2, f"{lk['name']} 수위가 홍수경보 기준 수위({alm}m)를 넘었어요 — 제방 넘침·붕괴 위험"
    elif wrn is not None and wl >= wrn:
        lv, why = 2, f"{lk['name']} 수위가 홍수주의보 기준 수위({wrn}m)를 넘었어요"
    elif att is not None and wl >= att:
        lv, why = 1, f"{lk['name']} 수위가 관심 수위({att}m)를 넘었어요"
    if att is not None and lv >= 1:
        hi = [t for t, v in rows if v >= att]
        if hi and (now_t - hi[0]) >= dt.timedelta(hours=3) and len(hi) >= 15:
            long_msg = f"{lk['name']} 높은 물이 3시간 넘게 이어지고 있어요 — 제방이 약해질 수 있어요(붕괴 주의)"
            why = long_msg if lv == 1 else why + " · 3시간 넘게 이어져 제방 붕괴 주의"
            lv = 2
    if ai_fc:
        top = max(ai_fc.values())
        if wrn is not None and top >= wrn and lv < 2:
            # AI 예측만으로 소리 알림(주의)까지 올리는 것은 이미 관심 수위를 넘은 경우로 한정(헛경보 줄이기)
            lv2 = 2 if (att is not None and wl >= att) else 1
            if lv2 > lv:
                lv, why = lv2, f"하천 수위 AI: 2시간 안에 {lk['name']} 홍수주의보 기준 수위 도달 예측"
        elif att is not None and top >= att and lv < 1:
            lv, why = 1, f"하천 수위 AI: 2시간 안에 {lk['name']} 관심 수위 도달 예측"
    lv3, why3 = obs_top(lk, rows)
    if lv3 > lv:
        lv, why = lv3, why3
    if lv3 and info_flag is not None:
        info_flag["obs"] = lv3
    info = {"name": lk["name"], "wl": round(wl, 2), "att": att, "wrn": wrn, "alm": alm, "to_wrn": round(wrn - wl, 2) if wrn is not None else None}
    if ai_fc:
        info["fc"] = {k: round(v, 2) for k, v in ai_fc.items()}
    return lv, why, info


def obs_top(lk: dict, rows: list):
    """관측 수위만으로 올리는 위 두 단계(통제준비·즉시통제). 반환 (단계 0/3/4, 이유)"""
    if len(rows) < 7:
        return 0, ""
    now_t, wl = rows[-1]
    ago = [v for t, v in rows if now_t - dt.timedelta(minutes=65) <= t <= now_t - dt.timedelta(minutes=55)]
    d1 = wl - ago[0] if ago else None                  # 최근 1시간 상승(m)
    alm = lk.get("alm"); top = lk.get("srs") or lk.get("pfh")
    if top is not None and wl >= top:
        return 4, f"{lk['name']} 수위가 계획홍수위({top}m)를 넘었어요. 들어가지 않기를 권해요"
    if top is not None and alm is not None and wl >= alm and d1 and d1 > 0 and (top - wl) / d1 * 60 <= 60:
        m = max(0, round((top - wl) / d1 * 60))
        return 4, f"{lk['name']} 수위가 1시간에 {d1:.2f}m씩 올라 지금 속도면 {m}분 뒤 계획홍수위({top}m)에 닿아요"
    if alm is not None and wl >= alm and d1 is not None and d1 > 0:
        return 3, f"{lk['name']} 수위가 홍수경보 기준 수위({alm}m)를 넘어 계속 오르고 있어요"
    return 0, ""


_stn = {"v": None}


def station(code: str) -> dict:
    if _stn["v"] is None:
        try:
            _stn["v"] = {s["code"]: s for s in json.loads(_nm.fix_text((ROOT / "data" / "stations" / "hrfco_wl.json").read_text(encoding="utf-8")))}
        except Exception:
            _stn["v"] = {}
    return _stn["v"].get(code) or {}


def suspect(lk: dict, rows: list, rain_1h: float = 0.0) -> str:
    """관측 자료 이상 판정(이유 문장 또는 빈 문자열). 실제 홍수는 비와 함께 서서히 오르고 출렁인다.
    · 홍수경보 기준보다 3m 넘게 높음(영점·단위가 바뀐 경우가 대부분)
    · 10분 사이 1.5m 넘게 튐
    · 비가 없는데 홍수주의보 기준 이상에서 2시간 넘게 거의 평평함"""
    if not rows:
        return ""
    wl = rows[-1][1]; alm, wrn = lk.get("alm"), lk.get("wrn")
    if alm is not None and wl > alm + 3.0:
        return "홍수경보 기준보다 3m 넘게 높음, 영점 변경 의심"
    if any(abs(b[1] - a[1]) > 1.5 for a, b in zip(rows, rows[1:])):
        return "10분 사이 1.5m 넘게 튐"
    if wrn is not None and wl >= wrn and rain_1h < 1 and len(rows) >= 12:
        tail = [v for _, v in rows[-12:]]
        if max(tail) - min(tail) < 0.05:
            return "비가 없는데 높은 수위에서 변화가 없음"
    return ""


def apply(st: dict, u: dict, now: dt.datetime | None = None):
    """시범 지점(제방 모의를 이미 하는 곳)은 건너뛴다. 단계는 올리기만 한다."""
    if st.get("error"):
        return st
    if u.get("river"):                                 # 시범 지점: 제방 모의와 따로, 관측 수위 위 두 단계만 덧붙인다
        rv = u["river"]; code = rv.get("wl_code")
        if not code:
            return st
        lk = {**station(code), "name": rv.get("wl_name") or code, "code": code}
        lk.setdefault("pfh", rv.get("pfh"))
        now = now or dt.datetime.now()
        rows = _hist(code, now)
        if suspect(lk, rows, st.get("rain_1h") or 0):
            return st
        lv, why = obs_top(lk, rows)
        if lv:
            st["river_obs"] = lv
            cur = LEVELS.index(st["level"]) if st.get("level") in LEVELS else 0
            if lv > cur:
                st["level"] = LEVELS[lv]
                st["reasons"] = [why] + [x for x in (st.get("reasons") or []) if x != "예측 기간 내 위험 신호 없음"]
        return st
    lk = links().get(u.get("id"))
    if not lk:
        return st
    now = now or dt.datetime.now()
    rows = _hist(lk["code"], now)
    ai_fc = None
    # 하천 수위 AI 는 물이 불어날 때만 부른다(홍수통제소 호출 줄이기): 관심 수위 1m 아래까지 올라왔거나 1시간에 10cm 넘게 오를 때
    rising = len(rows) >= 7 and rows[-1][1] - rows[-7][1] >= 0.10
    near = bool(rows) and lk.get("att") is not None and rows[-1][1] >= lk["att"] - 1.0
    if rising or near:
        try:
            from . import wl_ai
            ai_fc = wl_ai.forecast(lk["code"], now)
        except Exception:
            ai_fc = None
    sus = suspect(lk, rows, st.get("rain_1h") or 0)
    if sus:                                            # 수위 자료가 이상하면(영점·단위 변경 등) 판단에 쓰지 않는다 — 헛경보 방지
        lv, why, info = 0, "", {"name": lk["name"], "wl": round(rows[-1][1], 2), "suspect": sus}
        st.setdefault("reasons", []).append(f"{lk['name']} 수위 자료가 이상해서({sus}) 하천 판단에서 뺐어요")
    else:
        fl = {}
        lv, why, info = judge(lk, rows, ai_fc, fl)
        if fl.get("obs"):
            st["river_obs"] = fl["obs"]
    if info:
        st["river_watch"] = info
    if lv:
        cur = LEVELS.index(st["level"]) if st.get("level") in LEVELS else 0
        if lv > cur:
            st["level"] = LEVELS[lv]
            st["reasons"] = [why] + [x for x in (st.get("reasons") or []) if x != "예측 기간 내 위험 신호 없음"]
        else:
            st.setdefault("reasons", []).append(why)
    return st
