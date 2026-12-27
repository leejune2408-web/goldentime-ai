"""기상청 호우특보(API허브 wrn_now_data) — 지하차도가 속한 특보구역에 지금 호우주의보·경보가 발표돼 있는지.

  근거(2026-11-20, data/eval_wrn.json): 실제 지하차도 통제 233건(2020~2026)으로 다시 잰 결과
    비(1시간 20mm·3시간 40mm)+하천 관심수위 만으로: 146건(63%) 미리 확인 요청, 통제보다 앞선 시간 중앙 150분, 지점당 한 해 7.1회
    여기에 '호우경보 발효 중'을 더하면:          185건(79%), 중앙 170분, 지점당 한 해 7.2회(거의 안 늘어남)
    '호우주의보 이상'까지 넣으면 205건(88%)이지만 한 해 10.3회로 늘어 담당자 확인 요청으로는 쓰지 않고 화면 표시만 한다.
  추가로 잡힌 39건 중 33건이 부산(호우경보 때 사전 통제하는 곳이 많음) — 다른 지역에서는 효과가 작다는 점을 숨기지 않는다.
  data/site_wrn.json: 지하차도 → 특보구역 코드들(옛 코드·2026-05-31 세분 구역 포함, 세분 구역은 아무 곳이나 걸리면 걸린 것으로 봄)."""
from __future__ import annotations
import json
import time
from pathlib import Path
from . import sources as S

ROOT = Path(__file__).resolve().parent.parent
TTL, FAIL_WAIT = 300, 300
_c: dict = {"t": 0, "v": None, "fail": 0}
_codes: dict = {"m": None, "v": {}}
LVN = {"주의": 2, "경보": 3}


def parse(text: str) -> dict:
    """wrn_now_data 표 → {특보구역코드: {"lvl": 2|3, "name": 구역명, "fc": 발표, "ef": 발효}} (호우만, 예비 제외)"""
    out = {}
    for line in (text or "").splitlines():
        if line.startswith("#") or "," not in line:
            continue
        p = [x.strip() for x in line.split(",")]
        if len(p) < 9 or p[6] != "호우" or p[7] not in LVN:
            continue
        reg, lv = p[2], LVN[p[7]]
        if reg not in out or out[reg]["lvl"] < lv:
            out[reg] = {"lvl": lv, "name": p[3], "fc": p[4], "ef": p[5], "cmd": p[8]}
    return out


def now() -> dict | None:
    """지금 발표 중인 호우특보 전체. 5분 캐시, 실패하면 5분 동안 다시 부르지 않음. 실패 시 None"""
    t = time.time()
    if _c["v"] is not None and t - _c["t"] < TTL:
        return _c["v"]
    if t - _c["fail"] < FAIL_WAIT:
        return _c["v"]
    try:
        v = parse(S.kma_hub("typ01/url/wrn_now_data.php", fe="f", tm="", disp=0, help=0))
    except Exception:
        _c["fail"] = t
        return _c["v"]
    _c.update(t=t, v=v)
    return v


def codes(uid: str) -> list:
    p = ROOT / "data" / "site_wrn.json"
    try:
        m = p.stat().st_mtime
    except OSError:
        return []
    if _codes["m"] != m:
        try:
            _codes.update(m=m, v=json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            _codes.update(m=m, v={})
    return _codes["v"].get(uid) or []


def site(uid: str, cur: dict | None = None) -> dict | None:
    """이 지하차도 특보구역의 가장 높은 호우특보. 없으면 None"""
    cur = now() if cur is None else cur
    if not cur:
        return None
    best = None
    for c in codes(uid):
        w = cur.get(c)
        if w and (best is None or w["lvl"] > best["lvl"]):
            best = dict(w, reg=c)
    return best


def fmt(t: str) -> str:
    return f"{int(t[4:6])}/{int(t[6:8])} {t[8:10]}:{t[10:12]}" if t and len(t) >= 12 else ""


def apply(st: dict, u: dict, cur: dict | None = None) -> dict:
    w = site(u["id"], cur)
    st["kma_warn"] = w
    return st
