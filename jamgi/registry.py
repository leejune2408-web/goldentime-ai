"""도로대장 등록 — 지자체가 등록한 제원은 jamgi/tiers.py 의 ①값보다 항상 우선한다(등급 '등록').

입력 항목: 총연장, 구체(박스) 연장, 구체 높이, 통행제한 높이, 종단경사, 펌프 용량(대수×대당 ㎥/분), 유입 면적(+선택: 차도 폭)
1순위는 펌프 용량과 유입 면적, 2순위는 경사와 깊이(높이).
등록 방법: 양식 한 지점 / 엑셀(.xlsx) 여러 지점. 엑셀 열 이름은 도로대장에서 쓰는 이름을 쓴다(아래 COLS).
저장: out/registry.json (서버 코드를 새로 올려도 지워지지 않는다). 등록은 서버 환경변수 JAMGI_REGISTRY_TOKEN 이 있고 요청이 맞는 값을 보낼 때만 적용한다(없으면 접수만).
점검: 총연장이 박스 연장보다 작음, 경사가 법정 범위(0~17%) 밖, 펌프·면적이 비현실적, 통행제한 높이가 구체 높이보다 큼 등."""
from __future__ import annotations
import hmac, io, json, os, re, threading, time, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "out" / "registry.json"
_lk = threading.Lock()
_mem = {"v": None, "mt": None}
FIELDS = ("total_length", "box_length", "clearance", "limit_height", "slope", "pump_count", "pump_each_m3min", "catchment_area", "width")
LABEL = {"total_length": "총연장(m)", "box_length": "구체(박스) 연장(m)", "clearance": "구체 높이(m)", "limit_height": "통행제한 높이(m)", "slope": "종단경사(%)",
         "pump_count": "펌프 대수", "pump_each_m3min": "대당 펌프 용량(㎥/분)", "catchment_area": "유입 면적(㎡)", "width": "차도 폭(m)"}
COLS = {  # 도로대장 열 이름(공백·괄호·단위 뺀 모양) → 항목
    "총연장": "total_length", "구체연장": "box_length", "박스연장": "box_length", "구체길이": "box_length",
    "구체높이": "clearance", "내공높이": "clearance", "박스높이": "clearance", "통행제한높이": "limit_height", "제한높이": "limit_height",
    "종단경사": "slope", "종단구배": "slope", "펌프대수": "pump_count", "배수펌프대수": "pump_count", "펌프용량": "pump_each_m3min", "대당용량": "pump_each_m3min",
    "대당펌프용량": "pump_each_m3min", "유입면적": "catchment_area", "집수면적": "catchment_area", "차도폭": "width", "폭": "width", "구체폭": "width",
    "지하차도명": "_name", "시설명": "_name", "명칭": "_name", "관리번호": "_id", "id": "_id", "기관": "_org", "관리기관": "_org", "담당부서": "_org"}
SLOPE_MAX = 17.0   # 규칙 제25조 표의 가장 가파른 값 16% + 1%


def _all() -> dict:
    try:
        mt = FILE.stat().st_mtime
    except OSError:
        mt = None
    if _mem["v"] is None or _mem["mt"] != mt:
        try:
            _mem["v"] = json.loads(FILE.read_text(encoding="utf-8"))
        except Exception:
            _mem["v"] = {}
        _mem["mt"] = mt
    return _mem["v"]


def get(uid) -> dict | None:
    r = _all().get(uid)
    return dict(r["values"], _org=r.get("org"), _t=r.get("t")) if r and r.get("status") == "등록" and r.get("values") else None


def token_ok(given: str) -> bool:
    want = os.environ.get("JAMGI_REGISTRY_TOKEN", "")
    return bool(want) and hmac.compare_digest(want.encode(), str(given or "").encode())


def validate(raw: dict) -> tuple[dict, list, list]:
    """(정리된 값, 오류 목록, 경고 목록). 경사는 % 로 받아 비율로 바꿔 저장한다."""
    v, err, warn = {}, [], []
    for k in FIELDS:
        x = raw.get(k)
        if x is None or str(x).strip() == "":
            continue
        try:
            f = float(str(x).replace(",", "").strip())
            if f != f:
                raise ValueError
            v[k] = f
        except Exception:
            err.append(f"{LABEL[k]}: 숫자로 읽을 수 없어요")
    rng = {"total_length": (10, 8000), "box_length": (5, 3000), "clearance": (1.5, 9), "limit_height": (1.5, 9), "slope": (0.01, SLOPE_MAX),
           "pump_count": (1, 30), "pump_each_m3min": (0.05, 200), "catchment_area": (50, 2000000), "width": (2, 80)}
    for k, (lo, hi) in rng.items():
        if k in v and not lo <= v[k] <= hi:
            if k == "slope":
                err.append(f"종단경사 {v[k]:g}%가 법정 범위(0~{SLOPE_MAX:g}%, 도로구조규칙 제25조) 밖이에요")
            elif k in ("pump_each_m3min", "pump_count"):
                err.append(f"{LABEL[k]} {v[k]:g}은(는) 현실적인 범위({lo:g}~{hi:g})가 아니에요")
            else:
                err.append(f"{LABEL[k]} {v[k]:g}이(가) 범위({lo:g}~{hi:g}) 밖이에요")
    if "total_length" in v and "box_length" in v and v["total_length"] < v["box_length"]:
        err.append("총연장이 구체(박스) 연장보다 작아요")
    if "limit_height" in v and "clearance" in v and v["limit_height"] > v["clearance"]:
        err.append("통행제한 높이가 구체 높이보다 커요")
    if "limit_height" in v and v["limit_height"] > 4.5:
        warn.append("통행제한 높이가 도로 건축한계 4.5m보다 높아요. 맞는지 확인해 주세요")
    if ("pump_count" in v) != ("pump_each_m3min" in v):
        err.append("펌프 용량은 대수와 대당 용량을 함께 적어 주세요")
    if "catchment_area" in v and "box_length" in v and v["catchment_area"] < v["box_length"] * 3.0:
        err.append("유입 면적이 구체 연장 × 3m(1차로)보다 작아요")
    if "pump_count" in v and "pump_each_m3min" in v and "catchment_area" in v:
        q = v["pump_count"] * v["pump_each_m3min"] / 60
        if q > 0.9 * 0.5 / 3600 * v["catchment_area"] * 3.0:      # 시간당 500mm 비 유입량의 3배보다 크면 단위 착오로 본다
            warn.append(f"펌프 합계 {q:.2f}㎥/s가 유입 면적에 비해 너무 커요. 단위(㎥/분)를 확인해 주세요")
    if not v and not err:
        err.append("고칠 값을 하나 이상 적어 주세요")
    if "slope" in v and not any("경사" in e for e in err):
        v["slope"] = v["slope"] / 100.0
    return v, err, warn


def save(uid: str, raw: dict, org: str = "", note: str = "", apply: bool = True) -> dict:
    v, err, warn = validate(raw)
    org = re.sub(r"[\x00-\x1f\x7f<>]+", " ", str(org)).strip()[:40]
    if len(org) < 2:
        err.append("기관(부서) 이름을 적어 주세요")
    if err:
        return {"ok": False, "errors": err, "warnings": warn}
    rec = {"values": v, "org": org, "note": re.sub(r"[\x00-\x1f\x7f<>]+", " ", str(note))[:200], "t": time.strftime("%Y-%m-%dT%H:%M:%S"), "status": "등록" if apply else "검토 전"}
    with _lk:
        d = dict(_all())
        old = d.get(uid)
        if old:
            rec["history"] = (old.get("history") or [])[-9:] + [{k: old.get(k) for k in ("values", "org", "t", "status")}]
        d[uid] = rec
        FILE.parent.mkdir(exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8"); tmp.replace(FILE)
        _mem["v"] = d; _mem["mt"] = FILE.stat().st_mtime
    return {"ok": True, "warnings": warn, "applied": apply, "values": v}


def remove(uid: str) -> bool:
    with _lk:
        d = dict(_all())
        if uid not in d:
            return False
        d.pop(uid)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8"); tmp.replace(FILE)
        _mem["v"] = d; _mem["mt"] = FILE.stat().st_mtime
    return True


# ---------------------------------------------------------------- 엑셀(.xlsx) 읽기: 표준 라이브러리만
def read_xlsx(blob: bytes) -> list[dict]:
    """첫 시트를 [{열이름: 값}] 로. 첫 줄이 열 이름."""
    z = zipfile.ZipFile(io.BytesIO(blob))
    M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    ss = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(M + "si"):
            ss.append("".join(t.text or "" for t in si.iter(M + "t")))
    names = sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
    root = ET.fromstring(z.read(names[0]))
    rows = []
    for r in root.iter(M + "row"):
        cells = {}
        for c in r.iter(M + "c"):
            ref = re.match(r"([A-Z]+)", c.get("r") or "")
            col = 0
            for ch in ref.group(1):
                col = col * 26 + ord(ch) - 64
            t = c.get("t"); v = c.find(M + "v")
            if t == "s" and v is not None:
                val = ss[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(M + "t"))
            else:
                val = v.text if v is not None else None
            cells[col] = val
        rows.append(cells)
    if not rows:
        return []
    head = rows[0]
    return [{head[c]: cells.get(c) for c in head if head.get(c)} for cells in rows[1:] if any(x not in (None, "") for x in cells.values())]


def _hk(s) -> str:
    return re.sub(r"[\s()\[\]/·_\-㎥㎡%]", "", re.sub(r"\(.*?\)", "", str(s))).lower()


def rows_to_items(rows: list[dict], ups: dict) -> list[dict]:
    """엑셀 행 → 지점 찾기 + 검사. ups: {id: 지점}"""
    byname = {}
    for uid, u in ups.items():
        byname.setdefault(re.sub(r"[\s\-]|지하차도", "", u.get("name", "")), []).append(uid)
    out = []
    for i, r in enumerate(rows, 2):
        m = {}
        for k, x in r.items():
            f = COLS.get(_hk(k))
            if f:
                m[f] = x
        uid = str(m.get("_id") or "").strip()
        err = []
        if uid not in ups:
            c = byname.get(re.sub(r"[\s\-]|지하차도", "", str(m.get("_name") or "")), [])
            if len(c) == 1:
                uid = c[0]
            else:
                uid = ""
                err.append("같은 이름이 여러 곳이에요. 관리번호(id) 열을 넣어 주세요" if c else "지하차도 이름·관리번호가 목록에 없어요")
        v, e2, warn = validate({k: m.get(k) for k in FIELDS})
        out.append({"row": i, "id": uid, "name": ups[uid]["name"] if uid else str(m.get("_name") or ""), "org": str(m.get("_org") or ""),
                    "raw": {k: m.get(k) for k in FIELDS if m.get(k) not in (None, "")}, "errors": err + e2, "warnings": warn})
    return out
