"""관측소 이름의 옛 지역명 고치기 (2026-11-28)

홍수통제소 관측소 목록(data/stations/hrfco_*.json → national_cfg·river_links·rain_alts 등)은 원자료 표기 그대로
'광주특별시(극락교)'처럼 들어 있다. 광주광역시는 2026-07-01 전남광주특별시로 통합됐으므로, 자료를 읽을 때
관측소 이름 앞부분만 공식 이름 '전남광주특별시'로 바꾼다. 원자료 파일은 다시 받아도 되도록 손대지 않는다.
주소(addr)의 '전남광주통합특별시 ...'처럼 괄호가 바로 붙지 않는 말은 바꾸지 않는다.
"""
from __future__ import annotations
import re

_OLD = re.compile(r"(?<![가-힣])(?:광주특별시|광주광역시)(?=\()")
NEW = "전남광주특별시"


def stn(s):
    """관측소 이름 하나: '광주특별시(극락교)' → '전남광주특별시(극락교)'. 문자열이 아니면 그대로."""
    return _OLD.sub(NEW, s) if isinstance(s, str) else s


def fix_text(t: str) -> str:
    """JSON 원문을 읽기 전에 통째로 고친다(json.loads 앞에서 쓴다)."""
    return _OLD.sub(NEW, t)
