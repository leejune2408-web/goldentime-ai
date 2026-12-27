"""외부 공공 API 클라이언트 (표준 라이브러리만 사용).

- 홍수통제소(HRFCO) : 수위·강수량 관측소 정보 및 10분/1시간 자료
- 기상청 API허브     : 지상관측(ASOS/AWS) 자료
- 공공데이터포털     : 기상청 초단기실황/초단기예보
- 브이월드           : 지도·공간 데이터
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


KEY_NAMES = ("HRFCO_KEY", "KMA_APIHUB_KEY", "DATA_GO_KR_KEY", "VWORLD_KEY")


def load_env() -> dict:
    """keys.local.txt(PC) → 환경변수(서버) 순으로 읽는다. 서버에는 파일 없이 환경변수만 둘 수 있다."""
    env = {}
    p = ROOT / "keys.local.txt"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    for k, v in os.environ.items():
        if k in env or k in KEY_NAMES or k.endswith("_KEY"):
            env[k] = v
    return env


ENV = load_env()


def _secrets() -> list:
    out = []
    for k, v in ENV.items():
        if (k.endswith("_KEY") or "KEY" in k or "TOKEN" in k or "SECRET" in k) and len(v) >= 6:
            u = urllib.parse.unquote(v)
            out += [v, urllib.parse.quote(v, safe=""), urllib.parse.quote_plus(v), u, urllib.parse.quote(u, safe=""), urllib.parse.quote_plus(u)]
    return sorted(set(out), key=len, reverse=True)


def mask(text) -> str:
    """로그·오류·화면으로 나가는 모든 문자열에서 키 값을 가린다 (원문·URL 인코딩 형태 모두)."""
    t = str(text)
    for v in _secrets():
        t = t.replace(v, "***")
    return t


def _get(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "jamgi/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except Exception as e:                       # 오류 문장에 URL(키 포함)이 섞여도 가려서 다시 던짐
        raise RuntimeError(mask(f"{type(e).__name__}: {e}")) from None


def get_json(url: str, timeout: int = 30):
    raw = _get(url, timeout)
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return {"_raw": raw.decode("utf-8", "replace")[:2000]}


def get_text(url: str, timeout: int = 30, enc: str = "euc-kr") -> str:
    raw = _get(url, timeout)
    for e in (enc, "utf-8", "cp949"):
        try:
            return raw.decode(e)
        except Exception:
            pass
    return raw.decode("utf-8", "replace")


# ------------------------------------------------------------------ HRFCO
HRFCO = "https://api.hrfco.go.kr/{key}"


def hrfco(path: str):
    """예: hrfco('waterlevel/info.json'),
           hrfco('waterlevel/list/10M/3011665/202307150000/202307151200.json')"""
    return get_json(HRFCO.format(key=ENV["HRFCO_KEY"]) + "/" + path.lstrip("/"))


# ------------------------------------------------------------------ KMA API허브
def kma_hub(path: str, **params) -> str:
    params["authKey"] = ENV["KMA_APIHUB_KEY"]
    return get_text("https://apihub.kma.go.kr/api/" + path.lstrip("/") + "?" + urllib.parse.urlencode(params))


# ------------------------------------------------------------------ data.go.kr 초단기
def kma_vilage(op: str, **params):
    """op: getUltraSrtNcst | getUltraSrtFcst | getVilageFcst"""
    base = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/" + op
    q = {"serviceKey": ENV["DATA_GO_KR_KEY"], "dataType": "JSON", "numOfRows": 1000, "pageNo": 1}
    q.update(params)
    return get_json(base + "?" + urllib.parse.urlencode(q))


# ------------------------------------------------------------------ 브이월드
def vworld_data(dataset: str, point: tuple[float, float], **params):
    q = {"service": "data", "request": "GetFeature", "data": dataset, "key": ENV["VWORLD_KEY"],
         "geomFilter": f"POINT({point[0]} {point[1]})", "format": "json", "domain": "http://localhost"}
    q.update(params)
    return get_json("https://api.vworld.kr/req/data?" + urllib.parse.urlencode(q))
