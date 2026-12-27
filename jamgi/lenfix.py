"""실제 길이 보강(2026-11-20) — 길이가 추정값이던 지하차도에 공식 연장을 넣는다.

data/len_fix_20261120.json (s/lenfix_build.py · s/lenfix2.py 로 만듦)
 ① 국토부 전국터널현황(2025-12-31): 이름 같음 1km 안 · 이름 일부 같음 300m 안 · 30m 안 위치 일치
 ② 국토부 시설물안전법 대상 지하차도 현황(2023-09-30): 이름과 시군이 같음(연장 10m 미만은 오기로 보고 뺌)
시범 지점(펌프 등이 정보공개·현장 값)은 길이만 바꾸고 나머지는 그대로 둔다."""
from __future__ import annotations
import json
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "data" / "len_fix_20261120.json"
_fix: dict | None = None


def fixes() -> dict:
    global _fix
    if _fix is None:
        try:
            _fix = json.loads(PATH.read_text(encoding="utf-8")).get("fix") or {}
        except Exception:
            _fix = {}
    return _fix


def apply(u: dict) -> dict:
    r = fixes().get(u.get("id"))
    if not r or not isinstance(u.get("geometry"), dict):
        return u
    try:
        g = dict(u["geometry"]); src = dict(g.get("sources") or {})
        gr = g.get("grade"); grade = dict(gr) if isinstance(gr, dict) else {}
        L = min(float(r["len"]), 3000.0)
        g["box_length"] = L; src["box_length"] = f"{r['src']} 연장 {L:g}m ({r['how']})"; grade["box_length"] = r.get("grade", "공식")
        if r.get("width"):
            g["width"] = float(r["width"]); src["width"] = f"{r['src']} 폭 {float(r['width']):g}m"; grade["width"] = "공식"
        if r.get("height"):
            g["clearance"] = float(r["height"]); src["clearance"] = f"{r['src']} 높이 {float(r['height']):g}m"; grade["clearance"] = "공식"
        # 2026-11-25: 깊이(높이+1.5m)·유입 면적(×1.3)·펌프 추정값은 새로 만들지 않는다
        g.update(sources=src, grade=grade)
        g["len_fix"] = {"official_name": r.get("official_name"), "old": r.get("old_len"), "how": r.get("how")}
        return dict(u, geometry=g)
    except Exception:
        return u
