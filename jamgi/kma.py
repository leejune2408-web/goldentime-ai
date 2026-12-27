"""기상청 초단기예보(공공데이터포털 VilageFcstInfoService_2.0) — 향후 6시간 1시간 강수량(RN1)"""
from __future__ import annotations
import datetime as dt
import math
import re
from . import sources as S


def latlon_to_grid(lat: float, lon: float) -> tuple[int, int]:
    """기상청 동네예보 격자(LCC, 5km) 변환 — 기상청 활용가이드 공식."""
    RE, GRID, SLAT1, SLAT2, OLON, OLAT, XO, YO = 6371.00877, 5.0, 30.0, 60.0, 126.0, 38.0, 43, 136
    D = math.pi / 180.0
    re_ = RE / GRID
    s1, s2, olon, olat = SLAT1 * D, SLAT2 * D, OLON * D, OLAT * D
    sn = math.log(math.cos(s1) / math.cos(s2)) / math.log(math.tan(math.pi * .25 + s2 * .5) / math.tan(math.pi * .25 + s1 * .5))
    sf = math.tan(math.pi * .25 + s1 * .5) ** sn * math.cos(s1) / sn
    ro = re_ * sf / math.tan(math.pi * .25 + olat * .5) ** sn
    ra = re_ * sf / math.tan(math.pi * .25 + lat * D * .5) ** sn
    th = lon * D - olon
    th = (th + 2 * math.pi) % (2 * math.pi)
    th = th - 2 * math.pi if th > math.pi else th
    th *= sn
    return int(ra * math.sin(th) + XO + .5), int(ro - ra * math.cos(th) + YO + .5)


def parse_rn1(v: str) -> float:
    v = str(v).strip()
    if not v or "없음" in v:
        return 0.0
    if "미만" in v:
        return 0.5
    nums = [float(x) for x in re.findall(r"[\d.]+", v)]
    if not nums:
        return 0.0
    return sum(nums) / len(nums) if "~" in v else nums[0]


_cache: dict = {}
_fail: dict = {}          # 격자 → 마지막 실패 시각(초). 실패하면 5분 동안 다시 부르지 않는다(지하차도 수백 곳이 같은 실패를 반복하지 않게)
FAIL_WAIT = 300


def ultra_fcst_rain(lat: float, lon: float, now: dt.datetime | None = None) -> list[tuple[dt.datetime, float]]:
    """[(예보시각, mm/h), ...] 최대 6개. 실패 시 빈 리스트. 같은 5km 격자는 한 번만 받는다."""
    import time as _t
    now = now or dt.datetime.now()
    base = now - dt.timedelta(minutes=45)
    base = base.replace(minute=30, second=0, microsecond=0)
    nx, ny = latlon_to_grid(lat, lon)
    key = (nx, ny, base)
    if key in _cache:
        return _cache[key]
    if _t.time() - _fail.get(key, 0) < FAIL_WAIT:
        return []
    try:
        d = S.kma_vilage("getUltraSrtFcst", base_date=base.strftime("%Y%m%d"), base_time=base.strftime("%H%M"), nx=nx, ny=ny)
    except Exception:
        _fail[key] = _t.time()
        raise
    items = (((d.get("response") or {}).get("body") or {}).get("items") or {}).get("item") or []
    out = []
    for it in items:
        if it.get("category") == "RN1":
            t = dt.datetime.strptime(it["fcstDate"] + it["fcstTime"], "%Y%m%d%H%M")
            out.append((t, parse_rn1(it.get("fcstValue", ""))))
    out.sort()
    _cache[key] = out
    return out


_ncst: dict = {}


def ultra_ncst_rain(lat: float, lon: float, now: dt.datetime | None = None):
    """기상청 초단기실황 — 그 지점 5km 격자의 최근 1시간 강수량(mm). 실패하면 None. 같은 격자·같은 정시는 한 번만 받는다.
    관측소가 먼 지하차도에서 '그 동네에 실제로 온 비'를 보조로 보기 위해 쓴다(비 신호가 있을 때만 호출)."""
    import time as _t
    now = now or dt.datetime.now()
    base = (now - dt.timedelta(minutes=45)).replace(minute=0, second=0, microsecond=0)   # 정시 자료는 약 40분 뒤 나옴
    nx, ny = latlon_to_grid(lat, lon)
    key = (nx, ny, base)
    if key in _ncst:
        return _ncst[key]
    if _t.time() - _fail.get(("n",) + key, 0) < FAIL_WAIT:
        return None
    try:
        d = S.kma_vilage("getUltraSrtNcst", base_date=base.strftime("%Y%m%d"), base_time=base.strftime("%H%M"), nx=nx, ny=ny)
        items = (((d.get("response") or {}).get("body") or {}).get("items") or {}).get("item") or []
        v = next((parse_rn1(it.get("obsrValue", "")) for it in items if it.get("category") == "RN1"), None)
    except Exception:
        _fail[("n",) + key] = _t.time()
        return None
    if len(_ncst) > 5000:
        _ncst.clear()
    _ncst[key] = v
    return v
