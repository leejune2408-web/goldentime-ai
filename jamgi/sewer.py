"""서울 하수관로 수위 연동 — 하수관이 차오르면 지하차도 펌프가 물을 내보낼 곳이 없어진다.

자료: 서울 열린데이터광장 「서울시 하수관로 수위 현황」(OA-2527, 서비스 DrainpipeMonitoringInfo, 물순환안전국 물재생계획과)
  · 맨홀 수위계 1분 간격(2026-11-17 확인: 24개 구, 한 시간 약 2만 6천 건 ≈ 수위계 약 430곳), 이용 제한 없음
  · 인증키: 환경변수 SEOUL_DATA_KEY (열린데이터광장 회원가입 후 무료 발급). 없으면 이 기능은 꺼져 있고 아무것도 바꾸지 않는다.
하는 일(서버, 10~30분마다)
  ① 구마다 '지금 시각' 자료의 앞부분만 받아(최신순) 수위계마다 최신 값 1개를 얻는다(한 번에 25번 호출).
     비가 와서 오르는 수위계가 있으면 10분, 아니면 30분 간격.
  ② 수위계 위치(주소 글)를 브이월드 주소·장소 검색으로 좌표로 바꾼다(한 번만, 실패하면 하루 뒤 다시).
  ③ 평소 수위 학습: 하루 동안 모은 값의 중앙값을 날마다 저장하고, 최근 7일 중앙값을 '평소 수위'로 쓴다(첫날은 모은 값의 하위 20%).
  ④ 서울 지하차도마다 600m 안 가장 가까운 수위계를 연결한다.
  ⑤ 기록: out/sewer/YYYYMMDD.csv (시각, 수위계, 수위) — 다음 여름에 실제 통제와 맞춰 검증하려고 모은다(400일 보관).
판단에 쓰는 방법(live.status) — 검증 전이라 '올리기만', 그리고 물리 계산으로만
  · 오름(평소보다 0.3m 넘게 높고 30분 새 0.1m 넘게 상승): 이유 줄에 알리기만 한다(단계는 그대로).
  · 거의 참(평소보다 1.2m 넘게 높음, 최근 21일 최고값이 있으면 그 70% 이상): 그 지하차도에 비가 오고 있으면(1시간 5mm 이상 또는 예측 5mm/h 이상)
    '펌프가 물을 내보내지 못하는 조건'(주민 '배수가 안 돼요' 제보와 같은 계산)으로 물 차오름을 다시 계산한다.
  · 비가 없는데 수위만 오르면 자료 이상이나 공사일 수 있어 판단에 쓰지 않는다. 통신 상태가 '통신양호'가 아니거나 30분 넘게 멈춘 값도 쓰지 않는다.
한계: 관 크기(높이)를 몰라 '평소보다 몇 m'로만 본다. 기준값(0.3m·1.2m)은 아직 실제 통제와 맞춰 보지 못한 값(검증 전)이다."""
from __future__ import annotations
import datetime as dt, html, json, math, re, statistics, threading, time, urllib.parse
from pathlib import Path
from . import sources as S

ROOT = S.ROOT
STATE = ROOT / "out" / "sewer_state.json"
LOGDIR = ROOT / "out" / "sewer"
API = "http://openapi.seoul.go.kr:8088/{key}/json/DrainpipeMonitoringInfo/{s}/{e}/{cd}/{h1}/{h2}"
GU_CODES = [f"{i:02d}" for i in range(1, 26)]
LINK_M = 600
RISE_NOTE, RISE_HIGH, HIGH_FRAC = 0.30, 1.20, 0.70
STALE_MIN = 30
KEEP_DAYS_LOG = 400
_lock = threading.Lock()
_mem: dict = {"state": None, "map": {}, "map_key": None}


def key() -> str:
    return S.ENV.get("SEOUL_DATA_KEY", "")


def _jload(p: Path, d):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return d


def state() -> dict:
    if _mem["state"] is None:
        _mem["state"] = _jload(STATE, {})
    return _mem["state"]


def _save():
    with _lock:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE.with_suffix(".tmp"); tmp.write_text(json.dumps(state(), ensure_ascii=False), encoding="utf-8"); tmp.replace(STATE)


# --------------------------------------------------------------- 외부 조회 (시험에서는 바꿔 끼운다)
def fetch(cd: str, s: int, e: int, hour: dt.datetime) -> dict:
    """{'total': n, 'rows': [...]} — 자료 없음이면 rows=[]"""
    h = hour.strftime("%Y%m%d%H")
    d = S.get_json(API.format(key=key(), s=s, e=e, cd=cd, h1=h, h2=h), timeout=20)
    body = d.get("DrainpipeMonitoringInfo")
    if not body:
        code = ((d.get("RESULT") or {}).get("CODE")) or ""
        if code == "INFO-200":                       # 해당하는 데이터 없음
            return {"total": 0, "rows": []}
        raise RuntimeError(f"서울 열린데이터 응답 {code or '형식 이상'}")
    code = (body.get("RESULT") or {}).get("CODE", "")
    if code not in ("INFO-000", ""):
        raise RuntimeError(f"서울 열린데이터 응답 {code}")
    return {"total": int(body.get("list_total_count") or 0), "rows": body.get("row") or []}


def geocode_addr(text: str, gu: str):
    """수위계 위치 글 → (lat, lon, how) 또는 None"""
    from . import seoulfix as F
    for q, typ, cat in _queries(text, gu):
        try:
            items = F.vw_search(q, typ, cat)
        except Exception:
            items = []
        for it in items:
            p = F._pt(it)
            if p and F.in_seoul_box(*p) and (not gu or gu in (F._addr(it) + " " + str(it.get("title") or ""))):
                return p[0], p[1], f"브이월드 {'도로명' if cat == 'road' else '지번' if cat == 'parcel' else '장소'} 검색"
        time.sleep(0.12)
    return None


def _queries(text: str, gu: str) -> list:
    """'종로구 새문안로9길 9 앞 맨홀(…)' → 도로명 주소 '서울특별시 종로구 새문안로9길 9' → 지번 → 장소 순서로 찾는다."""
    t = html.unescape(text or "")                         # '&lt;공항빗물펌프장 부근&gt;' 처럼 오는 경우
    t = re.sub(r"\(.*?\)|（.*?）|<.*?>", " ", t).strip()
    m0 = re.match(r"(\S+구)\s*", t)
    if m0:
        t = t[m0.end():]                                  # 앞의 구 이름은 구분명(SE_NM)으로 바꿔 씀('중로구' 같은 오타)
    g = gu or (m0.group(1) if m0 else "")
    if g and not g.endswith("구"):
        g += "구"                                         # 구분명 '강서'·'중' → '강서구'·'중구'
    t = re.sub(r"^서울(?:특별)?시\s*", "", t).strip()
    t = re.sub(r"^\S+구\s+", "", t) if re.match(r"\S+구\s+\S", t) else t   # 본문 앞 구 이름 중복 제거
    qs = []
    m = re.search(r"([가-힣0-9]+?(?:로|길))\s*(지하)?\s*(\d+(?:-\d+)?)(?![\d가-힣])", t)
    if m:
        a = f"서울특별시 {g} {m.group(1)} {'지하 ' if m.group(2) else ''}{m.group(3)}".replace("  ", " ")
        qs.append((a, "address", "road"))
    m2 = re.search(r"([가-힣]+(?:동|로|가)\d*가?)\s*(산?\d+(?:-\d+)?)(?![\d가-힣])", t)
    if m2:
        qs.append((f"서울특별시 {g} {m2.group(1)} {m2.group(2)}", "address", "parcel"))
    stop = ("앞", "뒤", "맨홀", "교통섬", "측구측", "코너", "천장", "부근", "인근", "옆", "건너편")
    plain = " ".join(w for w in t.split() if w not in stop)[:40]
    if plain:
        qs.append((f"서울 {g} {plain}".strip(), "place", ""))
    return qs


# --------------------------------------------------------------- 수집
def _ts(s: str):
    try:
        return dt.datetime.strptime(str(s)[:19], "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def collect(now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now()
    st = state(); sens = st.setdefault("sensors", {}); last = st.setdefault("last", {}); recent = st.setdefault("recent", {})
    n = {"calls": 0, "rows": 0, "err": 0, "gu_ok": 0}
    errs = {}
    hour = now.replace(minute=0, second=0, microsecond=0)
    for cd in GU_CODES:
        cnt = sum(1 for v in sens.values() if v.get("cd") == cd)
        e = min(1000, cnt * 3 + 10) if cnt else 1000
        got = []
        try:
            for h in ((hour,) if now.minute >= 8 or not cnt else (hour, hour - dt.timedelta(hours=1))):
                r = fetch(cd, 1, e, h); n["calls"] += 1
                got += r["rows"]
                if len({x.get("UNQ_NO") for x in got}) >= cnt and got:
                    break
            n["gu_ok"] += 1
        except Exception as ex:
            n["err"] += 1; errs[cd] = S.mask(str(ex))[:80]
            continue
        for row in got:
            u, ts = row.get("UNQ_NO"), _ts(row.get("MSRMT_YMD"))
            try:
                lv = float(row.get("MSRMT_WATL"))
            except Exception:
                continue
            if lv < 0 or lv > 30:          # -1 등은 고장·미측정 표시값(2026-08 자료 확인) → 수위로 쓰지 않는다
                continue
            if not u or ts is None:
                continue
            n["rows"] += 1
            s = sens.setdefault(u, {"cd": cd, "gu": _gu_name(row.get("SE_NM")), "pos": row.get("PSTN_INFO", ""), "first": now.isoformat(timespec="minutes")})
            s["pos"] = row.get("PSTN_INFO") or s.get("pos", ""); s["ok"] = row.get("SGN_STTS") == "통신양호"
            p = last.get(u)
            if not p or ts.isoformat() > p[0]:
                last[u] = [ts.isoformat(timespec="minutes"), lv, s["ok"]]
        time.sleep(0.05)
    # 최근 3시간 기록·하루 모음
    day = now.strftime("%Y-%m-%d"); buf = st.setdefault("day_buf", {}); daily = st.setdefault("daily", {})
    if st.get("buf_day") and st["buf_day"] != day:
        for u, vals in buf.items():
            if len(vals) >= 6:
                q = sorted(vals)
                daily.setdefault(u, {})[st["buf_day"]] = [round(q[len(q) // 2], 3), round(q[-1], 3), len(q)]
                for d in sorted(daily[u])[:-21]:
                    daily[u].pop(d, None)
        buf.clear()
    st["buf_day"] = day
    lines = []
    for u, (ts, lv, ok) in last.items():
        if not ok or (now - dt.datetime.fromisoformat(ts)).total_seconds() > STALE_MIN * 60:
            continue
        rr = recent.setdefault(u, [])
        if not rr or rr[-1][0] != ts:
            rr.append([ts, lv]); lines.append(f"{ts[11:16]},{u},{lv}")
            buf.setdefault(u, []).append(lv)
        cut = (now - dt.timedelta(hours=3)).isoformat(timespec="minutes")
        recent[u] = [x for x in rr if x[0] >= cut]
    if lines:
        try:
            LOGDIR.mkdir(parents=True, exist_ok=True)
            with open(LOGDIR / f"{now:%Y%m%d}.csv", "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception:
            pass
    st["collect"] = {"at": now.isoformat(timespec="minutes"), **n, "errors": errs}
    return n


def _gu_name(se_nm) -> str:
    s = str(se_nm or "").strip()
    return s if not s or s.endswith("구") else s + "구"


def locate(limit: int = 60, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(); done = 0
    for u, s in state().get("sensors", {}).items():
        if s.get("lat") is not None or s.get("geo_tries", 0) >= 3:
            continue
        if s.get("geo_checked") and now - dt.datetime.fromisoformat(s["geo_checked"]) < dt.timedelta(hours=24):
            continue
        if done >= limit:
            break
        done += 1
        s["geo_tries"] = s.get("geo_tries", 0) + 1; s["geo_checked"] = now.isoformat(timespec="minutes")
        try:
            g = geocode_addr(s.get("pos", ""), s.get("gu", ""))
        except Exception:
            g = None
        if g:
            s.update(lat=round(g[0], 6), lon=round(g[1], 6), geo_how=g[2])
    return done


# --------------------------------------------------------------- 신호
def baseline(u: str) -> float | None:
    st = state(); d = (st.get("daily") or {}).get(u) or {}
    meds = [v[0] for k, v in sorted(d.items())[-7:]]
    if meds:
        return statistics.median(meds)
    vals = sorted((st.get("day_buf") or {}).get(u) or [])
    if len(vals) >= 6:
        return vals[len(vals) // 5]
    return None


def hist_max(u: str) -> float | None:
    d = (state().get("daily") or {}).get(u) or {}
    return max((v[1] for v in d.values()), default=None) if len(d) >= 14 else None


def signal(u: str, now: dt.datetime | None = None) -> dict | None:
    now = now or dt.datetime.now(); st = state()
    lst = (st.get("last") or {}).get(u)
    if not lst or not lst[2]:
        return None
    ts, lv = dt.datetime.fromisoformat(lst[0]), lst[1]
    if (now - ts).total_seconds() > STALE_MIN * 60 or not (-0.5 <= lv <= 15):
        return None
    b = baseline(u)
    rr = (st.get("recent") or {}).get(u) or []
    ago = [v for t, v in rr if dt.datetime.fromisoformat(t) <= ts - dt.timedelta(minutes=25)]
    rate = round(lv - ago[-1], 2) if ago else None
    rise = round(lv - b, 2) if b is not None else None
    hm = hist_max(u)
    high = rise is not None and rise >= RISE_HIGH and (hm is None or lv >= HIGH_FRAC * hm)
    rising = rise is not None and rise >= RISE_NOTE and (rate or 0) >= 0.10
    return {"sensor": u, "level": lv, "at": lst[0][11:16], "base": None if b is None else round(b, 2), "rise": rise, "rate30": rate,
            "rising": bool(rising), "high": bool(high), "learning": b is None}


def _site_map(sites: list) -> dict:
    allsens = state().get("sensors", {})
    sens = {u: s for u, s in allsens.items() if s.get("lat") is not None}
    k = (len(sites), len(sens), len(allsens))
    if _mem["map_key"] == k:
        return _mem["map"]
    m = {}
    # ① 수위계 설명에 지하차도 이름이 적혀 있으면(예: '행당지하보차도앞 맨홀') 거리와 상관없이 그 지하차도에 바로 연결
    kind = r"(?:지하차도|지하보차도|지하박스차도|지하도로|언더패스)"
    txt = {u: re.sub(r"\s", "", html.unescape(s.get("pos", ""))) for u, s in allsens.items()}
    for x in sites:
        nm = re.sub(r"\(.*?\)|\s", "", x.get("name") or "")
        mm = re.match(r"(.+?)" + kind, nm)
        core = mm.group(1) if mm else ""
        if len(core) < 2 or "이름미상" in nm:
            continue
        for u, t in txt.items():
            if re.search(re.escape(core) + kind, t):
                m[x["id"]] = (u, 0); break
    for x in sites:
        if x.get("id") in m:
            continue
        if x.get("lat") is None or not (37.40 < x["lat"] < 37.73 and 126.75 < x["lon"] < 127.20):
            continue
        best = None
        for u, s in sens.items():
            d = math.hypot((x["lat"] - s["lat"]) * 110540, (x["lon"] - s["lon"]) * 111320 * math.cos(math.radians(x["lat"])))
            if d <= LINK_M and (best is None or d < best[0]):
                best = (d, u)
        if best:
            m[x["id"]] = (best[1], round(best[0]))
    _mem.update(map=m, map_key=k)
    return m


def for_site(u: dict, now: dt.datetime | None = None) -> dict | None:
    """지하차도 u 에 연결된 하수관 수위 신호(없으면 None). 키가 없으면 항상 None."""
    if not key():
        return None
    try:
        from . import cfg
        m = _site_map(cfg.load_all())
    except Exception:
        return None
    hit = m.get(u.get("id"))
    if not hit:
        return None
    sg = signal(hit[0], now)
    if not sg:
        return None
    s = state()["sensors"].get(hit[0], {})
    sg.update(dist_m=hit[1], place=re.sub(r"\(.*?\)", "", s.get("pos", "")).strip()[:30])
    return sg


def summary() -> dict:
    st = state(); sens = st.get("sensors") or {}
    try:
        from . import cfg
        m = _site_map(cfg.load_all()) if key() else {}
    except Exception:
        m = {}
    sigs = [signal(u) for u in sens] if key() else []
    return {"enabled": bool(key()), "sensors": len(sens), "located": sum(1 for s in sens.values() if s.get("lat") is not None),
            "linked_underpasses": len(m), "rising": sum(1 for g in sigs if g and g["rising"]), "high": sum(1 for g in sigs if g and g["high"]),
            "learning": sum(1 for g in sigs if g and g["learning"]), "collect": st.get("collect"),
            "note": "서울 열린데이터광장 하수관로 수위(OA-2527). 기준(평소+0.3m 알림·+1.2m 펌프 배수 불가 조건)은 실제 통제와 아직 맞춰 보지 못한 값(검증 전)"}


def _prune_logs(now: dt.datetime):
    try:
        cut = (now - dt.timedelta(days=KEEP_DAYS_LOG)).strftime("%Y%m%d")
        for p in LOGDIR.glob("*.csv"):
            if p.stem < cut:
                p.unlink()
    except Exception:
        pass


def run_once(now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now()
    if not key():
        return {"skip": "SEOUL_DATA_KEY 없음"}
    n = collect(now)
    try:
        if S.ENV.get("VWORLD_KEY"):
            n["located"] = locate(now=now)
    except Exception:
        pass
    _mem["map_key"] = None
    _save()
    return n


def loop():
    time.sleep(60)
    while True:
        busy = False
        try:
            if key():
                run_once()
                st = state()
                busy = any((signal(u) or {}).get("rising") or ((signal(u) or {}).get("rise") or 0) >= 0.2 for u in st.get("last", {}))
                if dt.datetime.now().hour == 4:
                    _prune_logs(dt.datetime.now())
        except Exception:
            busy = False
        time.sleep(600 if busy else 1800)
