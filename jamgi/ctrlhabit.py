"""지자체 통제 판단 AI(우리만의 모델, 2026-11-20) — '이 비에 이 지하차도가 실제로 통제될 가능성' 순위

  같은 비라도 지자체마다 막는 습관이 다르다(부산은 호우경보면 사전 통제, 충북은 호우경보+1시간 50mm에도 10번 중 6번은 안 막음).
  그래서 날씨·시설만 보지 않고, 시도·시군·그 지하차도의 '다른 해 통제 습관'(경험적 베이즈로 줄인 비율)을 함께 배운다.
  검증 수치는 data/scorecard.json 의 'rank' 항목(2022년까지만 학습한 평가용 점수의 값)만 쓴다. 지금 이 모델의 정확도를 잰 값은 없다.
  값은 '순위'로만 쓴다(재난문자 정답이 빠짐이 많아 확률의 절대값은 낮게 나옴 — 화면에 %로 보여주지 않는다).
  담당자 원탭 기록(통제 시작/해제)이 쌓이면 그 지역 습관을 다시 배워 순위가 그 지자체에 맞게 바뀐다(models/ctrl_habit.json 갱신)."""
from __future__ import annotations
import json, math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_m = None
_pri = {"v": None}


def _load():
    global _m
    if _m is None:
        try:
            _m = json.loads((ROOT / "models" / "ctrl_habit.json").read_text(encoding="utf-8"))
        except Exception:
            _m = False
    return _m or None


def _prio(uid):
    if _pri["v"] is None:
        try:
            _pri["v"] = json.loads((ROOT / "data" / "site_priority.json").read_text(encoding="utf-8"))
        except Exception:
            _pri["v"] = {}
    return _pri["v"].get(uid) or {}


_man = {"m": None, "site": {}, "sgg": {}}


def manual_counts():
    """담당자 원탭 기록(out/ops/ctrl_manual.jsonl)에서 지점·시군별 '통제 시작' 횟수(같은 지점 하루 1번) — 습관을 바로 갱신하는 데 씀"""
    import os
    p = Path(os.environ.get("JAMGI_OPSDIR", ROOT / "out" / "ops")) / "ctrl_manual.jsonl"
    try:
        mt = p.stat().st_mtime
    except OSError:
        return {}, {}
    if _man["m"] != mt:
        m = _load() or {}; sites = m.get("sites", {}); seen = set(); a, b = {}, {}
        for line in p.read_text(encoding="utf-8").splitlines()[-20000:]:
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("kind") != "통제":
                continue
            k = (r.get("id"), str(r.get("t", ""))[:10])
            if k in seen:
                continue
            seen.add(k); a[r["id"]] = a.get(r["id"], 0) + 1
            sg = (sites.get(r["id"]) or [None] * 8)[7] if len(sites.get(r["id"]) or []) > 7 else None
            if sg:
                b[sg] = b.get(sg, 0) + 1
        _man.update(m=mt, site=a, sgg=b)
    return _man["site"], _man["sgg"]


def habits(uid: str) -> list:
    """[시도, 시군, 지점 통제 비율, 지점 통제 수, 시군 통제 수] — 학습 때 값에 원탭 기록을 더해 경험적 베이즈로 다시 계산"""
    m = _load() or {}; p0 = m.get("p0", 0.0)
    hs = list((m.get("sites") or {}).get(uid) or [p0, p0, p0, 0, 0, 0, 0, None])
    while len(hs) < 8:
        hs.append(0 if len(hs) < 7 else None)
    ms, mg = manual_counts()
    add_s, add_g = ms.get(uid, 0), mg.get(hs[7], 0) if hs[7] else 0
    if add_g:
        hs[1] = (hs[4] + add_g + 30 * hs[0]) / (hs[6] + add_g + 30); hs[4] += add_g
    if add_s:
        hs[2] = (hs[3] + add_s + 10 * hs[1]) / (hs[5] + add_s + 10); hs[3] += add_s
    return [float(x) for x in hs[:5]]


def features(st: dict, u: dict) -> list:
    m = _load(); nan = float("nan")
    ev = st.get("rain_ev") or {}
    kw = st.get("kma_warn") or {}
    rw = st.get("river_watch") or {}
    riv = (rw["wl"] - rw["att"]) if rw.get("wl") is not None and rw.get("att") is not None and not rw.get("suspect") else nan
    p = _prio(u["id"])
    fz = 1.0 if p.get("fz") == 0 else 0.5 if p.get("fz") is not None else 0.0
    hs = habits(u["id"])
    km = (u.get("rain") or {}).get("km")
    return [float(ev.get("r1", 0) or 0), float(ev.get("r3", 0) or 0), float(ev.get("r6", ev.get("r3", 0)) or 0), float(kw.get("lvl", 0) or 0), riv,
            float(p["L"]) if p.get("L") else nan, float(p.get("big", 0)), float(p.get("rv", 0)), fz, float(km) if km is not None else nan] + hs + ((m.get("extra") or {}).get(u["id"], [0, 0]) if len(m.get("features") or []) > 15 else [])


def score(st: dict, u: dict) -> float | None:
    m = _load()
    if not m:
        return None
    x = features(st, u); s = m["base"]
    for t in m["trees"]:
        i = 0
        while not t[i][6]:
            f, th, ml, l, r = t[i][:5]
            v = x[f]
            i = (l if ml else r) if v != v else (l if v <= th else r)
        s += t[i][5]
    return 1.0 / (1.0 + math.exp(-s))
