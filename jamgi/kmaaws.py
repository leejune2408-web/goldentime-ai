"""기상청 방재기상관측(AWS, 전국 약 550곳) 실시간 60분 누적비 — 우량계가 먼 지하차도 보완(현장 의견 반영, 2026-11-20)

  API허브 nph-aws2_min 한 번(전국 값)을 10분마다 받아 캐시. 지점 좌표는 data/aws_stations.json(tasks: PC 의 jamgi_aws 결과로 만듦).
  좌표 파일이 없거나 받기 실패면 None → 예전처럼 홍수통제소 우량계만 쓴다(아무것도 바뀌지 않음).
  표 읽기는 '#' 머리줄의 열 이름(STN, RN-60m)으로 열 위치를 찾는다 — 열 순서가 바뀌어도 안전."""
from __future__ import annotations
import json, math, time
from pathlib import Path
from . import sources as S

ROOT = Path(__file__).resolve().parent.parent
_st = {"m": None, "v": []}
_c = {"t": 0, "v": None, "prev": None, "fail": 0}


def stations() -> list:
    p = ROOT / "data" / "aws_stations.json"
    try:
        m = p.stat().st_mtime
    except OSError:
        return []
    if _st["m"] != m:
        try:
            _st.update(m=m, v=json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            _st.update(m=m, v=[])
    return _st["v"]


def parse(text: str) -> dict:
    """→ {지점번호: 60분 누적비 mm}. 결측(-99 등)·음수는 뺀다."""
    cols, out = None, {}
    for line in (text or "").splitlines():
        if line.startswith("#"):
            toks = line.lstrip("#").replace(",", " ").split()
            up = [t.upper() for t in toks]
            if "STN" in up and any(t.startswith("RN-60") or t.startswith("RN_60") for t in up):
                cols = (up.index("STN"), next(i for i, t in enumerate(up) if t.startswith("RN-60") or t.startswith("RN_60")))
            continue
        if not cols:
            continue
        p = line.replace(",", " ").split()
        try:
            stn, v = p[cols[0]], float(p[cols[1]])
        except (IndexError, ValueError):
            continue
        if 0 <= v < 300:
            out[stn] = v
    return out


def now() -> dict | None:
    if not stations():
        return None
    t = time.time()
    if _c["v"] is not None and t - _c["t"] < 540:
        return _c["v"]
    if t - _c["fail"] < 300:
        return _c["v"]
    try:
        v = parse(S.kma_hub("typ01/cgi-bin/url/nph-aws2_min", stn=0, disp=0, help=1))
        if not v:
            raise ValueError("empty")
    except Exception:
        _c["fail"] = t
        return _c["v"]
    _c.update(prev=_c["v"], t=t, v=v)
    return v


def near(lat: float, lon: float, max_km: float = 10.0, k: int = 2) -> list:
    """[(거리km, 60분비, None(3시간 없음), 10분 전 60분비)] 가까운 순 — jamgi/raingrade.py 입력 모양"""
    cur = now()
    if not cur:
        return []
    prev = _c.get("prev") or {}
    out = []
    for s in stations():
        d = math.hypot((s["lat"] - lat) * 110.54, (s["lon"] - lon) * 111.32 * math.cos(math.radians(lat)))
        if d <= max_km and str(s["stn"]) in cur:
            out.append((round(d, 2), cur[str(s["stn"])], None, prev.get(str(s["stn"]))))
    return sorted(out)[:k]
