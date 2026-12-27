"""예측이 놓쳐도 잡는 안전망 — 예측(비·하천 AI·물 계산) + 관측(실제 통제 정보) + 제보(시민)

1. 실제 통제 정보 즉시 반영: 국가교통정보센터 돌발·재난 정보(jamgi/ctrllog.py 가 모음)에서 우리 지하차도와 겹치는
   '침수·통제'가 최근 3시간 안에 보이면 그 지하차도를 바로 '진입 금지'로 올린다(예측과 상관없이).
2. 시민 제보: 지하차도 상세 화면의 버튼(물이 고였어요 · 배수가 안 돼요 · 현장 통제 중 · 지나왔는데 괜찮아요)
   · 서로 다른 기기 2곳 이상이 최근 60분 안에 '물이 고였어요/현장 통제 중' → 최소 '주의', 3곳 이상 → 최소 '위험'
   · 제보만으로는 '진입 금지'까지 올리지 않는다(장난 제보 방지). '괜찮아요'가 더 많고 더 최근이면 올리지 않는다
   · '배수가 안 돼요' 2곳 이상(또는 1곳 + '물이 고였어요')이면 그 지하차도는 펌프가 멈춘 최악 조건으로 다시 계산한다(live.py)
   · 저장: 지하차도 id·종류·시각·하루짜리 무작위 소금으로 만든 기기 해시만. IP·위치·글은 저장하지 않는다
3. 최악 조건 계산: 펌프가 멈췄을 때 통제 기준까지 남은 분(live.py 가 계산해 status 에 넣음) → 화면에 함께 보여 준다
"""
from __future__ import annotations
import datetime as dt, hashlib, hmac, json, os, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REP = ROOT / "out" / "reports.json"
CTRL = ROOT / "out" / "ctrl_log.json"
KINDS = {"water": "물이 고였어요", "drain": "배수가 안 돼요", "closed": "현장 통제 중", "ok": "지나왔는데 괜찮아요"}
WINDOW = 60 * 60
LEVELS = ["정상", "관심", "주의", "통제준비", "즉시통제"]
_lock = threading.Lock()
_salt = {"day": "", "v": ""}
_mem = {"t": 0.0, "v": []}


def _load():
    if time.time() - _mem["t"] < 5:
        return _mem["v"]
    try:
        v = json.loads(REP.read_text(encoding="utf-8"))
    except Exception:
        v = []
    _mem.update(t=time.time(), v=v)
    return v


def _daysalt():
    day = time.strftime("%Y-%m-%d")
    if _salt["day"] != day:
        _salt.update(day=day, v=os.urandom(16).hex())
    return _salt["v"]


def add_report(uid: str, kind: str, dev: str, ip: str, valid_ids) -> dict:
    """제보 1건. 같은 기기는 같은 지하차도·같은 종류를 10분에 한 번만, IP 하나는 1시간에 12건까지."""
    if kind not in KINDS or uid not in valid_ids or not isinstance(dev, str) or not (8 <= len(dev) <= 64):
        return {"ok": False}
    s = _daysalt()
    dh = hmac.new(s.encode(), ("d|" + dev).encode(), hashlib.sha256).hexdigest()[:16]
    ih = hmac.new(s.encode(), ("i|" + ip).encode(), hashlib.sha256).hexdigest()[:16]
    now = time.time()
    with _lock:
        v = [r for r in _load() if now - r["t"] < 6 * 3600]
        if any(r["d"] == dh and r["u"] == uid and r["k"] == kind and now - r["t"] < 600 for r in v):
            return {"ok": True, "dup": True}
        if sum(1 for r in v if r.get("i") == ih and now - r["t"] < 3600) >= 12:
            return {"ok": False, "limit": True}
        if sum(1 for r in v if r["u"] == uid and now - r["t"] < 3600) >= 60:
            return {"ok": False, "limit": True}
        v.append({"u": uid, "k": kind, "t": round(now), "d": dh, "i": ih})
        try:
            REP.parent.mkdir(exist_ok=True)
            tmp = REP.with_suffix(".tmp"); tmp.write_text(json.dumps(v[-5000:]), encoding="utf-8"); os.replace(tmp, REP)
        except Exception:
            return {"ok": False}
        _mem.update(t=now, v=v)
    return {"ok": True}


def report_summary(uid: str) -> dict:
    """최근 60분 제보: 종류별 서로 다른 기기 수 + 가장 최근 시각"""
    now = time.time(); out = {}
    for r in _load():
        if r["u"] != uid or now - r["t"] > WINDOW:
            continue
        o = out.setdefault(r["k"], {"devs": set(), "last": 0})
        o["devs"].add(r["d"]); o["last"] = max(o["last"], r["t"])
    return {k: {"n": len(v["devs"]), "last": time.strftime("%H:%M", time.localtime(v["last"]))} for k, v in out.items()}


def drain_reported(uid: str) -> bool:
    """'배수가 안 돼요' 2곳 이상, 또는 1곳 + '물이 고였어요' 1곳 이상이면 펌프가 멈춘 조건으로 계산(장난 제보 1건으로는 바꾸지 않음)"""
    r = report_summary(uid)
    d, w = r.get("drain", {}).get("n", 0), r.get("water", {}).get("n", 0)
    return d >= 2 or (d >= 1 and w >= 1)


_ctrl = {"t": 0.0, "v": {}}


def active_controls() -> dict:
    """최근 3시간 안에 국가교통정보센터에서 처음 보인 침수·통제 → {지하차도 id: 시각 문자열}"""
    if time.time() - _ctrl["t"] < 10:
        return _ctrl["v"]
    out = {}
    try:
        log = json.loads(CTRL.read_text(encoding="utf-8"))
    except Exception:
        log = []
    now = dt.datetime.now()
    for r in log:
        try:
            seen = dt.datetime.fromisoformat(r["first_seen"])
        except Exception:
            continue
        if r.get("dist_km") == 0 and len(str(r.get("underpass") or "").replace("지하차도", "").strip()) < 2:
            continue                                   # '지하차도'라는 이름만으로 잘못 이어 붙은 옛 기록은 쓰지 않는다
        if now - seen <= dt.timedelta(hours=3) and r.get("underpass_id"):
            flood = any(w in str(r.get("msg") or "") for w in ("침수", "물고임", "범람", "호우", "수위", "강우", "폭우", "지하차도침수위험"))
            out[r["underpass_id"]] = ((r.get("start") or r["first_seen"])[11:16], flood)
    _ctrl.update(t=time.time(), v=out)
    return out


def _raise(st: dict, lv: int, msg: str):
    cur = LEVELS.index(st["level"]) if st.get("level") in LEVELS else 0
    if lv > cur:
        st["level"] = LEVELS[lv]
        st["reasons"] = [msg] + [x for x in (st.get("reasons") or []) if x != "예측 기간 내 위험 신호 없음"]
    elif msg not in (st.get("reasons") or []):
        st.setdefault("reasons", []).append(msg)


def apply(st: dict) -> dict:
    """계산된 판단(st)에 관측·제보를 더한다. 단계는 올리기만 하고 내리지 않는다."""
    if st.get("error"):
        return st
    uid = st.get("id"); net = {}
    c = active_controls().get(uid)
    if c and c[1]:                                     # 물 때문의 통제 → 예측과 상관없이 진입 금지
        _raise(st, 4, f"실제 통제 정보: 국가교통정보센터에 침수 통제가 올라왔어요({c[0]})")
        net["control"] = c[0]
    elif c:                                            # 공사·사고 등 물과 무관한 통제 → 단계는 그대로, 알려만 준다
        st.setdefault("reasons", []).append(f"국가교통정보센터에 이 근처 통제 정보가 있어요({c[0]}, 공사·사고 등 침수와 무관할 수 있어요)")
        net["control_other"] = c[0]
    rs = report_summary(uid)
    if rs:
        net["reports"] = rs
        bad = max(rs.get("water", {}).get("n", 0), rs.get("closed", {}).get("n", 0))
        okn = rs.get("ok", {}).get("n", 0)
        last_bad = max(rs.get("water", {}).get("last", ""), rs.get("closed", {}).get("last", ""))
        later_ok = okn > bad and rs.get("ok", {}).get("last", "") >= last_bad
        if bad >= 2 and not later_ok:
            _raise(st, 3 if bad >= 3 else 2, f"주민 제보 {bad}건(최근 1시간): 물이 고였거나 현장 통제 중이에요")
        elif bad == 1:
            st.setdefault("reasons", []).append("주민 제보 1건 확인 중(최근 1시간)")
    if st.get("lead_control_pump_off") is not None:
        net["pump_off_min"] = st["lead_control_pump_off"]
    if st.get("river_watch"):
        net["river"] = st["river_watch"]
    st["safety"] = net
    return st
