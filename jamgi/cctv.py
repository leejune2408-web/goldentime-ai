"""서울시설공단 CCTV·관할 목록(data/cctv_seoul.json)을 지점 이름으로 이어 주는 작은 도우미. 서버가 서울 지점을 나중에 더해도 이름으로 이어지게 하려고 id 가 아니라 이름으로 맞춘다."""
from __future__ import annotations
import json, re
from pathlib import Path
F = Path(__file__).resolve().parent.parent / "data" / "cctv_seoul.json"
_c: dict = {"m": None, "v": {}}


def norm(s: str) -> str:
    s = re.sub(r"\(.*?\)", "", str(s or "")); s = re.sub(r"[\s\-_·,]", "", s)
    s = re.sub(r"(지하차도|지하도로|터널|언더패스)$", "", s)
    return re.sub(r"제?(\d+)$", r"\1", s)


def table() -> dict:
    try:
        m = F.stat().st_mtime
    except OSError:
        return {}
    if _c["m"] != m:
        try:
            _c.update(m=m, v=json.loads(F.read_text(encoding="utf-8")).get("names", {}))
        except Exception:
            _c.update(m=m, v={})
    return _c["v"]


def lookup(name: str, group: str = ""):
    """서울 지점만. 반환 {cctv: 대수 또는 None, office: 관할관리소} 또는 None"""
    if group and group != "서울":
        return None
    return table().get(norm(name))
