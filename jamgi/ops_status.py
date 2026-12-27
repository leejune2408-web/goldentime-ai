"""운영 현황(가동 기록·호출 횟수·설문 집계) — 개인정보 없이 '숫자'만 모은다.
· 가동 기록: 서버가 1분마다 '살아 있음' 표시를 남긴다(분 단위 비트열). 가동률 = 표시가 있는 분 / (처음 표시 이후 지난 분).
  서버가 꺼져 있던 시간은 표시가 없으니 그만큼 가동률이 내려간다. 외부 감시(UptimeRobot 등)와는 별개의 '자체 기록'이다.
· 호출 횟수: 피드·MCP·설문·제원 입력이 하루에 몇 번 쓰였는지(내용·IP 없음).
· 설문: 1~5점 4문항 + 하는 일 + (선택) 한 줄. 이름·연락처·IP 없음. 자발적 응답이라 대표성은 없다는 점을 화면에 적는다."""
from __future__ import annotations
import json, re, threading, time, datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UP = ROOT / "out" / "uptime.json"
CNT = ROOT / "out" / "counters.json"
SURVEY = ROOT / "out" / "survey.jsonl"
TESTS = ROOT / "out" / "test_report.json"
STARTED = time.time()
_lk = threading.Lock()
_last_flush = {"t": 0.0}
_mem: dict = {}


def _load(p, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save(p, obj):
    try:
        p.parent.mkdir(exist_ok=True)
        tmp = p.with_suffix(".tmp"); tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8"); tmp.replace(p)
    except Exception:
        pass


# ------------------------------------------------------------ 가동 기록
def heartbeat(now: dt.datetime | None = None):
    now = now or dt.datetime.now(); day = now.strftime("%Y-%m-%d"); m = now.hour * 60 + now.minute
    with _lk:
        d = _load(UP, {"first": now.isoformat(timespec="minutes"), "days": {}})
        bits = list(d["days"].get(day) or "0" * 1440)
        if len(bits) != 1440:
            bits = list("0" * 1440)
        bits[m] = "1"; d["days"][day] = "".join(bits)
        for k in sorted(d["days"])[:-45]:                  # 45일만 보관
            d["days"].pop(k, None)
        _save(UP, d)


def availability(now: dt.datetime | None = None, days: int = 7):
    now = now or dt.datetime.now(); d = _load(UP, None)
    if not d:
        return {"pct": None, "since": None, "minutes": 0}
    first = dt.datetime.fromisoformat(d["first"]); up = tot = 0
    for i in range(days):
        day = (now - dt.timedelta(days=i)).date(); s = dt.datetime.combine(day, dt.time.min); e = min(now, s + dt.timedelta(days=1))
        s = max(s, first.replace(second=0))
        if e <= s:
            continue
        a, b = int((s - dt.datetime.combine(day, dt.time.min)).total_seconds() // 60), int((e - dt.datetime.combine(day, dt.time.min)).total_seconds() // 60)
        bits = (d["days"].get(day.strftime("%Y-%m-%d")) or "0" * 1440)
        up += bits[a:b].count("1"); tot += b - a
    return {"pct": round(100.0 * up / tot, 2) if tot else None, "since": d["first"], "minutes": tot}


# ------------------------------------------------------------ 호출 횟수
def bump(name: str, n: int = 1):
    day = time.strftime("%Y-%m-%d")
    with _lk:
        r = _mem.setdefault(day, {}); r[name] = r.get(name, 0) + n
        if time.time() - _last_flush["t"] > 5:
            _flush()


def _flush():
    _last_flush["t"] = time.time()
    d = _load(CNT, {})
    for day, r in _mem.items():
        cur = d.setdefault(day, {})
        for k, v in r.items():
            cur[k] = cur.get(k, 0) + v
    _mem.clear()
    for k in sorted(d)[:-90]:
        d.pop(k, None)
    _save(CNT, d)


def counters():
    with _lk:
        _flush()
        return _load(CNT, {})


# ------------------------------------------------------------ 설문
ROLES = {"driver", "dispatcher", "muni", "resident", "other"}
AGES = {"", "u19", "20s", "30s", "40s", "50s", "60p"}
Q = ("use", "clear", "trust", "intent")
Q_OPT = ("detour",)          # 나중에 더한 문항(예전 응답에는 없음): 위험 알림이 뜨면 다른 길로 가겠다


def survey_save(body: dict):
    if not isinstance(body, dict):
        return {"ok": False}
    try:
        v = {k: int(body.get(k)) for k in Q}
    except Exception:
        return {"ok": False, "error": "점수를 모두 골라 주세요"}
    if any(not 1 <= x <= 5 for x in v.values()):
        return {"ok": False, "error": "점수는 1~5예요"}
    for k in Q_OPT:
        try:
            x = int(body.get(k))
            if 1 <= x <= 5: v[k] = x
        except (TypeError, ValueError):
            pass
    role = str(body.get("role", "other")); role = role if role in ROLES else "other"
    age = str(body.get("age", "")); age = age if age in AGES else ""
    t = "".join(ch for ch in str(body.get("text", "")) if ch >= " " and ch != "\x7f").strip()[:200]
    rec = {"d": time.strftime("%Y-%m-%d"), **v, "role": role, "age": age, "text": t}
    with _lk:
        try:
            SURVEY.parent.mkdir(exist_ok=True)
            n = sum(1 for _ in SURVEY.open(encoding="utf-8")) if SURVEY.exists() else 0
            if n >= 5000:
                return {"ok": False, "error": "지금은 받을 수 없어요"}
            with SURVEY.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            return {"ok": False}
    bump("survey")
    return {"ok": True}


def survey_agg(min_n: int = 5):
    rows = []
    try:
        rows = [json.loads(l) for l in SURVEY.read_text(encoding="utf-8").splitlines() if l.strip()]
    except Exception:
        pass
    n = len(rows)
    if n < min_n:
        return {"n": n, "ready": False, "min_n": min_n}
    mean = {k: round(sum(r[k] for r in rows) / n, 2) for k in Q}
    top = {k: round(100.0 * sum(1 for r in rows if r[k] >= 4) / n) for k in Q}        # 4~5점 비율(%)
    for k in Q_OPT:
        rr = [r[k] for r in rows if isinstance(r.get(k), int)]
        if len(rr) >= min_n:
            mean[k] = round(sum(rr) / len(rr), 2); top[k] = round(100.0 * sum(1 for x in rr if x >= 4) / len(rr))
    roles = {}
    for r in rows:
        roles[r["role"]] = roles.get(r["role"], 0) + 1
    return {"n": n, "ready": True, "mean": mean, "top2_pct": top, "roles": roles}


# ------------------------------------------------------------ 현황
def status(items: list, live_t: float | None, scorecard_live: dict | None, now: dt.datetime | None = None):
    now = now or dt.datetime.now()
    lv = {}
    err = 0; newest = ""
    for u in items:
        lv[u["level"]] = lv.get(u["level"], 0) + 1
        if u["level"] == "자료없음":
            err += 1
        if u.get("obs") and u["obs"] > newest:
            newest = u["obs"]
    cn = counters(); days = sorted(cn)[-14:]
    usage = _load(ROOT / "out" / "usage.json", {})
    ppl = _people_days()
    rows = [{"day": d, "people": ppl.get(d),
             "mcp": cn.get(d, {}).get("mcp", 0), "feed": cn.get(d, {}).get("feed", 0), "survey": cn.get(d, {}).get("survey", 0), "muni": cn.get(d, {}).get("muni", 0)} for d in sorted(set(days) | set(list(usage)[-14:]) | set(sorted(ppl)[-14:]))][-14:]
    tot = {k: sum(c.get(k, 0) for c in cn.values()) for k in ("mcp", "feed", "survey", "muni")}
    tests = _load(TESTS, None)
    tools = {}
    for c in cn.values():
        for k, v in c.items():
            if k.startswith("mcp:"):
                tools[k[4:]] = tools.get(k[4:], 0) + v
    tot["tools"] = tools
    return {"time": now.strftime("%Y-%m-%d %H:%M"), "uptime_h": round((time.time() - STARTED) / 3600, 1),
            "availability": availability(now), "data": {"underpasses": len(items), "no_data": err, "levels": lv, "newest_obs": newest,
                                                         "calc_age_min": round((time.time() - live_t) / 60, 1) if live_t else None},
            "usage": rows, "totals": tot, "survey": survey_agg(), "tests": tests, "control_log": scorecard_live or {"n": 0},
            "seoul_fill": _safe(_seoul_sum), "sewer": _safe(_sewer_sum), "use": _safe(_use_sum)}


def _people_days():
    """날짜별 사용자 수(같은 날 같은 기기는 1명): 지난날은 people_est.json(접속 기록으로 다시 센 값), 그 뒤는 서버가 그날 센 값."""
    est = _load(ROOT / "out" / "people_est.json", {})
    out = {d: v.get("people") for d, v in (est.get("days") or {}).items()} if isinstance(est, dict) else {}
    usage = _load(ROOT / "out" / "usage.json", {})
    for d, r in (usage.items() if isinstance(usage, dict) else []):
        if isinstance(r, dict) and r.get("people"):
            out[d] = max(r["people"], out.get(d) or 0)
    return out


def _use_sum():
    """누적 이용: 날마다 센 사용자 수의 합, 들어온 횟수, 앱 안 행동 횟수, 의견 수. 사람 정보 없음."""
    usage = _load(ROOT / "out" / "usage.json", {})
    ev = _load(ROOT / "out" / "events.json", {})
    fb = _load(ROOT / "out" / "feedback.json", [])
    e = {}
    for r in ev.values():
        for k, v in (r.get("ev") or {}).items():
            e[k] = e.get(k, 0) + v
    ppl = _people_days()
    days = sorted(d for d, n in ppl.items() if n)
    return {"people_total": sum(n for n in ppl.values() if n), "people_since": days[0] if days else None, "people_days": len(days),
            "people_max_day": max((n for n in ppl.values() if n), default=0),
            "visits": sum(r.get("visits", 0) for r in usage.values() if isinstance(r, dict)),
            "app_opens": e.get("open", 0), "details": e.get("detail", 0), "replays": sum(v for k, v in e.items() if k.startswith("replay_")),
            "reports": sum(v for k, v in e.items() if k.startswith("rep_")), "fb_notes": len(fb) if isinstance(fb, list) else 0}


def _seoul_sum():
    from . import seoulfix
    return seoulfix.summary()


def _sewer_sum():
    from . import sewer
    return sewer.summary()


def _safe(f):
    try:
        return f()
    except Exception as e:
        return {"error": type(e).__name__}


# ------------------------------------------------------------ 자바스크립트 없이 보는 운영 현황(2026-11-28)
_SNAP = re.compile(r"<!--snap:(\w+)-->.*?<!--/snap-->", re.S)


def prefill(page: str, st: dict) -> str:
    """status.html 의 <!--snap:time--> / <!--snap:kpis--> 자리에 마지막 값(가동 기록 시작일, 지하차도 수, 가동률)을 채운다.
    자바스크립트를 못 돌리는 검토 도구용. 값은 모두 html.escape. 화면 스크립트는 불러온 뒤 이 칸을 지우고 새 값으로 그린다."""
    import html as H
    a = st.get("availability") or {}; d = st.get("data") or {}

    def k(b, s):
        return f'<div class="kpi"><b>{H.escape(str(b))}</b><span>{H.escape(s)}</span></div>'
    since = (a.get("since") or "")[:10]
    kp = (k(since or "-", "가동 기록 시작일")
          + k(f"{d['underpasses']:,}" if isinstance(d.get("underpasses"), int) else "-", "감시 중인 지하차도")
          + k(f"{a['pct']}%" if a.get("pct") is not None else "-", "최근 7일 가동률"))
    vals = {"time": H.escape(f"{st.get('time', '-')} 기준 (서버가 채운 마지막 값)"), "kpis": kp}
    return _SNAP.sub(lambda m: f"<!--snap:{m.group(1)}-->{vals.get(m.group(1), '')}<!--/snap-->", page)

