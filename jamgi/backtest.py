"""과거 기록으로 되돌려 보기(백테스트) — 한 지점의 제원을 바꿨을 때 지난 통제 기록과 비교한다.

쓰는 자료: 그 지점이 쓰는 우량계의 10분 비 기록(data/hist, data/hist_cb 의 csv)과 지점 자료의 실제 통제 이력(official.events_2024_2025).
예측은 '지난 60분 평균 비가 계속된다'는 방식(AI·레이더 없음)이라 앱의 실제 예측보다 낮은 성능이다. 180분 안에 5cm(통제 기준이 15cm인 곳은 15cm) 도달 예측이면 경보.
자료 파일이 없으면(서버에는 올리지 않는다) '과거 기록 없음'으로 답한다."""
from __future__ import annotations
import csv, datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DT = 30.0


def _rain(code, year):
    rows = {}
    for d in ("hist", "hist_cb", "hist_l5", "hist_l2"):
        p = ROOT / "data" / d / f"{code}.csv"
        if not p.exists():
            continue
        for r in csv.reader(open(p, encoding="utf-8")):
            if len(r) > 1 and r[0][:4] == str(year) and r[1].strip():
                try:
                    v = float(r[1])
                except ValueError:
                    continue
                if 0 <= v <= 70:
                    rows[r[0][:12]] = v
        if rows:
            break
    return rows


def _prep(g, depth):
    from .engine import Underpass, VBottomUnderpass
    f = {k: v for k, v in g.items() if k in Underpass.__dataclass_fields__ and k != "name"}
    sf = g.get("_floor_slope")
    up = VBottomUnderpass(name="x", floor_slope=sf, **f) if sf else Underpass(name="x", **f)
    return dict(kq=up.runoff_coef * up.catchment_area / 3.6e6, P=up.pump_capacity, vfail=up.volume(up.pump_fail_depth), thr=up.volume(depth), fv=up.full_volume * 1.0001)


def _step(V, rate, p):
    q = p["kq"] * rate
    return min(max(0.0, V + (q - (p["P"] if V < p["vfail"] else 0.0)) * DT), p["fv"])


def _fc(V, rate, p, horizon=180):
    if V >= p["thr"]:
        return 0.0
    for k in range(1, int(horizon * 60 / DT) + 1):
        V = _step(V, rate, p)
        if V >= p["thr"]:
            return k * DT / 60
    return None


def run_geometry(g, depth, rain10):
    """경보가 켜진 10분 칸 번호 목록"""
    p = _prep(g, depth); V = 0.0; last = []; alert = []
    for k, r in enumerate(rain10):
        r = r or 0.0
        for _ in range(20):
            V = _step(V, r * 6, p)
        last = (last + [r])[-6:]
        m = sum(last) / len(last) * 6
        if V <= 0 and m <= 0:
            continue
        if _fc(V, m, p) is not None:
            alert.append(k)
    return alert


def compare(u: dict, geoms: dict, depth: float = 0.05) -> dict:
    """geoms: {이름: 엔진 제원 dict}. 같은 우량계·같은 기간으로 모델별 '통제보다 먼저 알린 건수/헛경보 묶음 수'"""
    code = (u.get("rain") or {}).get("rf_code")
    evs = ((u.get("official") or {}).get("events_2024_2025")) or []
    if not code:
        return {"available": False, "note": "우량계 연결 없음"}
    out = {"available": False, "gauge": code, "events": len(evs), "models": {}}
    for year in (2024, 2025):
        rr = _rain(code, year)
        grid = []
        t = dt.datetime(year, 6, 1)
        while t < dt.datetime(year, 10, 1):
            grid.append(t); t += dt.timedelta(minutes=10)
        if len(rr) < 0.8 * len(grid):
            continue
        out["available"] = True
        rain10 = [rr.get(x.strftime("%Y%m%d%H%M")) for x in grid]
        ev = [e for e in evs if e["start"].startswith(str(year)) and 6 <= int(e["start"][5:7]) <= 9]
        for name, g in geoms.items():
            if not g:
                continue
            al = run_geometry(g, depth, rain10)
            eps = []
            for k in al:
                if eps and k - eps[-1][1] <= 18:
                    eps[-1][1] = k
                else:
                    eps.append([k, k])
            m = out["models"].setdefault(name, {"먼저 알린 통제": 0, "통제": 0, "먼저 알린 분": [], "헛경보 묶음": 0, "경보 묶음": 0})
            m["통제"] += len(ev); m["경보 묶음"] += len(eps)
            ti_all = []
            for e in ev:
                ti = int((dt.datetime.strptime(e["start"], "%Y-%m-%d %H:%M") - grid[0]).total_seconds() // 600)
                ti_all.append(ti)
                w = [k for k in al if ti - 36 <= k <= ti + 6]
                if w:
                    m["먼저 알린 통제"] += 1; m["먼저 알린 분"].append((ti - w[0]) * 10)
            m["헛경보 묶음"] += sum(1 for a, b in eps if not any(a <= ti + 36 and b >= ti - 36 for ti in ti_all))
    if not out["available"]:
        out["note"] = "과거 기록 없음: 이 우량계의 2024·2025년 10분 비 자료가 이 서버에 없어요(PC에서만 계산)"
    else:
        out["note"] = "2024·2025년 6~9월, 지난 60분 평균 비가 계속된다는 예측(AI·레이더 없음), 180분 기준. 통제 기록은 충북 정보공개 회신(해당하는 곳만)"
    return out
