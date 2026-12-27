"""표준 피드(GeoJSON · CAP 1.2) · MCP 서버 · 지자체 제원 입력 접수.
· 모두 '읽기 전용 참고 정보'다. 공식 경보가 아니며, 그렇게 표시한다(CAP <note>, GeoJSON note, MCP 결과 note).
· 계산은 서버가 이미 만든 시민용 요약(items)만 쓴다. 키·내부 자료는 나가지 않는다.
· 지자체 입력은 곧바로 반영하지 않고 out/muni_inbox.jsonl 에 쌓아 두었다가 사람이 확인한 뒤 반영한다(장난·오입력 방지)."""
from __future__ import annotations
import datetime as dt, json, math, re, threading, time
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "out" / "muni_inbox.jsonl"
RANK = {"정상": 0, "관심": 1, "주의": 2, "통제준비": 3, "즉시통제": 4, "자료없음": -1}
UI = {"정상": "특이 신호 없음", "관심": "지켜보기", "주의": "우회 고려", "통제준비": "우회 권장", "즉시통제": "진입 자제 권고", "자료없음": "확인 불가"}
NOTE = "민간이 공공 자료로 계산한 참고 정보이며 정부의 공식 예보·경보가 아닙니다. 실제 통제와 안내는 지자체·경찰·현장 안내가 우선입니다."
CAP_NS = "urn:oasis:names:tc:emergency:cap:1.2"
_lk = threading.Lock()


def _tz(now=None):
    return (now or dt.datetime.now()).astimezone().isoformat(timespec="seconds")


def _row(u: dict) -> dict:
    return {"id": u["id"], "name": u["name"], "area": u.get("area", ""), "lat": u["lat"], "lon": u["lon"],
            "level": UI.get(u["level"], u["level"]), "rank": RANK.get(u["level"], -1), "minutes_to_control": u.get("minutes"),
            "message": u.get("message", ""), "trust": u.get("trust"), "observed": u.get("obs", "")}


# ------------------------------------------------------------ GeoJSON
def geojson(items: list) -> dict:
    return {"type": "FeatureCollection", "name": "golden-time-ai-underpasses", "generated": _tz(), "note": NOTE,
            "features": [{"type": "Feature", "id": u["id"], "geometry": {"type": "Point", "coordinates": [u["lon"], u["lat"]]}, "properties": _row(u)} for u in items]}


# ------------------------------------------------------------ CAP 1.2
SEV = {2: ("Moderate", "Expected", "Possible", "Prepare"), 3: ("Severe", "Expected", "Likely", "Avoid"), 4: ("Extreme", "Immediate", "Likely", "Avoid")}


def cap_one(u: dict, base: str, now: dt.datetime | None = None) -> str | None:
    r = RANK.get(u["level"], -1)
    if r < 2:
        return None
    sev, urg, cer, resp = SEV[min(r, 4)]
    t = _tz(now); stamp = (now or dt.datetime.now()).strftime("%Y%m%d%H%M")
    head = f"{u['name']} 지하차도 침수 위험 신호: {UI[u['level']]}"
    desc = f"{u.get('area', '')} {u['name']}: {u.get('message', '')}" + (f" (출동 준비 기준 5cm까지 약 {u['minutes']}분)" if u.get("minutes") else "")
    e = escape
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<alert xmlns="{CAP_NS}">
  <identifier>{e('jamgi-' + u['id'] + '-' + stamp)}</identifier>
  <sender>golden-time-ai</sender>
  <sent>{t}</sent>
  <status>Actual</status>
  <msgType>Alert</msgType>
  <source>골든타임 AI (민간 참고 정보)</source>
  <scope>Public</scope>
  <note>{e(NOTE)}</note>
  <info>
    <language>ko-KR</language>
    <category>Transport</category>
    <event>지하차도 침수 위험 신호(참고용)</event>
    <responseType>{resp}</responseType>
    <urgency>{urg}</urgency>
    <severity>{sev}</severity>
    <certainty>{cer}</certainty>
    <senderName>골든타임 AI</senderName>
    <headline>{e(head)}</headline>
    <description>{e(desc.strip())}</description>
    <instruction>{e('다른 길을 권해요. 현장 표지와 차단기, 안내를 먼저 따르세요.' if r < 4 else '들어가지 않기를 권해요. 현장 표지와 안내를 먼저 따르세요.')}</instruction>
    <web>{e(base + '/citizen2.html')}</web>
    <parameter><valueName>GoldenTimeLevel</valueName><value>{e(u['level'])}</value></parameter>
    <area>
      <areaDesc>{e((u.get('area') or '') + ' ' + u['name'])}</areaDesc>
      <circle>{u['lat']},{u['lon']} 0.3</circle>
    </area>
  </info>
</alert>
'''


def cap_index(items: list, base: str) -> str:
    rows = [u for u in items if RANK.get(u["level"], -1) >= 2]
    rows.sort(key=lambda u: -RANK[u["level"]])
    e = escape; t = _tz()
    ents = "".join(f'''  <entry>
    <id>{e(base + '/feed/cap/' + u['id'] + '.xml')}</id>
    <title>{e(u['name'] + ' — ' + UI[u['level']])}</title>
    <updated>{t}</updated>
    <link rel="alternate" type="application/cap+xml" href="{e(base + '/feed/cap/' + u['id'] + '.xml')}"/>
    <summary>{e((u.get('area') or '') + ' ' + (u.get('message') or ''))}</summary>
  </entry>
''' for u in rows)
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <id>{e(base + '/feed/cap.xml')}</id>
  <title>골든타임 AI — 지금 주의 이상인 지하차도 (참고용)</title>
  <subtitle>{e(NOTE)}</subtitle>
  <updated>{t}</updated>
{ents}</feed>
'''


# ------------------------------------------------------------ 거리·경로 (운전 화면과 같은 방식)
def _dist(a, b):
    k = math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot((b[1] - a[1]) * math.radians(1) * k, (b[0] - a[0]) * math.radians(1)) * 6371000


def _seg(p, a, b):
    k = math.cos(math.radians(p[0])); ax, ay, bx, by = (a[1] - p[1]) * k, a[0] - p[0], (b[1] - p[1]) * k, b[0] - p[0]
    dx, dy = bx - ax, by - ay; L = dx * dx + dy * dy
    t = max(0, min(1, -(ax * dx + ay * dy) / L)) if L else 0
    return math.hypot(ax + t * dx, ay + t * dy) * math.radians(1) * 6371000


# ------------------------------------------------------------ MCP (Streamable HTTP, JSON 응답)
SERVICE = "지하차도 침수 골든타임 AI"
TOOLS = [
    {"name": "search_underpass", "title": "지하차도 이름으로 상태 찾기",
     "description": f"{SERVICE}: 이름으로 지하차도를 찾아 지금 상태(특이 신호 없음/지켜보기/우회 고려/우회 권장/진입 자제 권고)와 출동 준비 기준(수심 5cm)까지 남은 분을 알려준다. 정부 공식 예보·특보가 아닌 참고용 정보.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string", "description": "지하차도 이름 또는 동네 이름 (예: 궁평2, 월드컵)"}}, "required": ["query"]}},
    {"name": "list_risky_underpasses", "title": "지금 위험한 지하차도 목록",
     "description": f"{SERVICE}: 지금 우회 고려 이상인 지하차도를 위험한 순서로 나열한다. 참고용 정보.",
     "inputSchema": {"type": "object", "properties": {"min_level": {"type": "string", "enum": ["지켜보기", "우회 고려", "우회 권장", "진입 자제 권고"], "description": "기본 '우회 고려'"}, "region": {"type": "string", "description": "지역 이름 일부 (예: 청주, 서울)"}, "limit": {"type": "integer", "description": "최대 개수, 기본 20"}}}},
    {"name": "nearby_underpasses", "title": "내 주변 지하차도 상태",
     "description": f"{SERVICE}: 좌표 주변 지하차도의 지금 상태. 좌표는 이 호출에서만 쓰고 저장하지 않는다. 참고용 정보.",
     "inputSchema": {"type": "object", "properties": {"lat": {"type": "number", "description": "위도"}, "lon": {"type": "number", "description": "경도"}, "radius_km": {"type": "number", "description": "기본 5"}, "limit": {"type": "integer", "description": "최대 개수"}}, "required": ["lat", "lon"]}},
    {"name": "check_route", "title": "이동 경로의 지하차도 확인",
     "description": f"{SERVICE}: 경로(위도·경도 점 목록)가 지나는(80m 안) 지하차도의 지금 상태. 버스·화물 배차 확인용 참고 정보.",
     "inputSchema": {"type": "object", "properties": {"points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}, "description": "[[lat,lon],...] 최대 200점"}}, "required": ["points"]}},
    {"name": "model_card", "title": "검증 결과와 한계",
     "description": f"{SERVICE}: 이 서비스의 검증 결과(놓친 것 포함)와 한계 요약.",
     "inputSchema": {"type": "object", "properties": {}}}]
for _t in TOOLS:   # PlayMCP 심사 요구: 모든 도구에 annotations — 전부 읽기 전용(무엇도 바꾸거나 지우지 않음), 같은 입력이면 같은 결과, 외부 사이트에 쓰지 않음
    _t["annotations"] = {"title": _t["title"], "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
PROTOS = ("2025-06-18", "2025-03-26", "2024-11-05")


def _txt(obj) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(obj, ensure_ascii=False)}], "isError": False}


def _call(name: str, a: dict, items: list, card: dict | None):
    gen = (items[0].get("obs") if items else "") or ""
    meta = {"updated": _tz(), "note": NOTE}
    a = a if isinstance(a, dict) else {}
    if name == "search_underpass":
        q = re.sub(r"\s+", "", str(a.get("query", "")))[:30].lower()
        if len(q) < 2:
            return _txt({**meta, "error": "검색어를 2글자 이상 넣어 주세요", "results": []})
        hit = [u for u in items if q in re.sub(r"\s+", "", (u["name"] + (u.get("area") or ""))).lower()]
        hit.sort(key=lambda u: (-RANK.get(u["level"], -1), u["name"]))
        return _txt({**meta, "results": [_row(u) for u in hit[:5]], "total": len(hit)})
    if name == "list_risky_underpasses":
        m = {"지켜보기": 1, "우회 고려": 2, "우회 권장": 3, "진입 자제 권고": 4, "관심": 1, "주의": 2, "위험": 3, "진입 금지": 4}.get(str(a.get("min_level", "우회 고려")), 2)
        rg = re.sub(r"\s+", "", str(a.get("region", "")))[:20]
        try:
            n = max(1, min(50, int(a.get("limit", 20))))
        except Exception:
            n = 20
        rows = [u for u in items if RANK.get(u["level"], -1) >= m and (not rg or rg in re.sub(r"\s+", "", (u.get("group", "") + (u.get("area") or u.get("name", "")))))]
        rows.sort(key=lambda u: (-RANK[u["level"]], u.get("minutes") if u.get("minutes") is not None else 9999))
        return _txt({**meta, "total": len(rows), "results": [_row(u) for u in rows[:n]]})
    if name == "nearby_underpasses":
        try:
            la, lo = float(a["lat"]), float(a["lon"]); r = max(0.5, min(30.0, float(a.get("radius_km", 5)))); n = max(1, min(30, int(a.get("limit", 10))))
        except Exception:
            return {"content": [{"type": "text", "text": "lat, lon 숫자가 필요해요"}], "isError": True}
        if not (30 < la < 40 and 120 < lo < 135):
            return {"content": [{"type": "text", "text": "대한민국 안의 좌표만 지원해요"}], "isError": True}
        rows = sorted(((_dist((la, lo), (u["lat"], u["lon"])), u) for u in items), key=lambda x: x[0])
        out = [{**_row(u), "distance_m": int(d)} for d, u in rows if d <= r * 1000][:n]
        return _txt({**meta, "results": out})
    if name == "check_route":
        pts = a.get("points")
        try:
            path = [(float(p[0]), float(p[1])) for p in pts][:200]
            assert len(path) >= 2
        except Exception:
            return {"content": [{"type": "text", "text": "points 는 [[위도,경도],...] 두 점 이상이어야 해요"}], "isError": True}
        found = []
        for u in items:
            best, at = 1e12, 0
            for i in range(len(path) - 1):
                d = _seg((u["lat"], u["lon"]), path[i], path[i + 1])
                if d < best:
                    best, at = d, i
            if best <= 80:
                found.append((at, {**_row(u), "off_route_m": int(best)}))
        found.sort(key=lambda x: x[0]); rows = [f for _, f in found]
        worst = max((r["rank"] for r in rows), default=-1)
        return _txt({**meta, "underpasses_on_route": len(rows), "worst_level": UI.get(next((k for k, v in RANK.items() if v == worst), "자료없음")) if rows else None, "results": rows})
    if name == "model_card":
        c = card or {}
        return _txt({**meta, "summary": c.get("intro", ""), "checks": [{"title": k["title"], "result": k["result"], "limits": k["limit"]} for k in c.get("checks", [])], "hard_cases": c.get("fails", []), "page": "/report.html"})
    return {"content": [{"type": "text", "text": "모르는 도구예요"}], "isError": True}


def mcp(body, items: list, card: dict | None):
    """JSON-RPC 2.0 한 건 또는 묶음. 반환 (상태코드, 응답 객체 또는 None)"""
    def one(m):
        if not isinstance(m, dict) or m.get("jsonrpc") != "2.0":
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
        i, meth, par = m.get("id"), m.get("method"), m.get("params") or {}
        if i is None:                                    # 알림(notification): 응답 없음
            return None
        def ok(r): return {"jsonrpc": "2.0", "id": i, "result": r}
        def err(c, t): return {"jsonrpc": "2.0", "id": i, "error": {"code": c, "message": t}}
        if meth == "initialize":
            pv = par.get("protocolVersion")
            return ok({"protocolVersion": pv if pv in PROTOS else PROTOS[0], "capabilities": {"tools": {"listChanged": False}},
                       "serverInfo": {"name": "golden-time-ai", "title": SERVICE, "version": "1.0.1"},
                       "instructions": "지하차도·둔치 침수 위험의 지금 상태를 읽기 전용으로 알려준다. 민간 참고 정보이며 공식 경보가 아니다. 실제 통제와 안내가 우선이다."})
        if meth == "ping":
            return ok({})
        if meth == "tools/list":
            return ok({"tools": TOOLS})
        if meth == "tools/call":
            nm = par.get("name")
            if nm not in {t["name"] for t in TOOLS}:
                return err(-32602, "Unknown tool")
            try:
                return ok(_call(nm, par.get("arguments"), items, card))
            except Exception:
                return ok({"content": [{"type": "text", "text": "지금은 답을 만들지 못했어요"}], "isError": True})
        return err(-32601, "Method not found")
    if isinstance(body, list):
        res = [r for r in (one(m) for m in body[:20]) if r is not None]
        return (200, res) if res else (202, None)
    r = one(body)
    return (200, r) if r is not None else (202, None)


# ------------------------------------------------------------ 지자체 제원 입력 접수
def _num(v, lo, hi):
    if v in (None, ""):
        return None
    x = float(v)
    if not (lo <= x <= hi) or x != x:
        raise ValueError("range")
    return round(x, 3)


def muni_save(body: dict, ups: dict, ip_hash: str = ""):
    if not isinstance(body, dict):
        return {"ok": False, "error": "형식이 맞지 않아요"}
    uid = str(body.get("id", ""))
    if uid not in ups:
        return {"ok": False, "error": "지하차도를 목록에서 골라 주세요"}
    org = re.sub(r"[\x00-\x1f\x7f<>]+", " ", str(body.get("org", ""))).strip()[:40]
    if len(org) < 2:
        return {"ok": False, "error": "기관(부서) 이름을 적어 주세요"}
    ct = re.sub(r"[\x00-\x1f\x7f<>]+", " ", str(body.get("contact", ""))).strip()[:60]
    note = re.sub(r"[\x00-\x1f\x7f<>]+", " ", str(body.get("note", ""))).strip()[:200]
    try:
        v = {"control_depth_cm": _num(body.get("control_depth_cm"), 1, 100), "pump_count": _num(body.get("pump_count"), 0, 30),
             "pump_each_m3min": _num(body.get("pump_each_m3min"), 0, 200), "box_length_m": _num(body.get("box_length_m"), 5, 3000),
             "width_m": _num(body.get("width_m"), 2, 80), "clearance_m": _num(body.get("clearance_m"), 1.5, 9)}
    except Exception:
        return {"ok": False, "error": "숫자 범위를 확인해 주세요"}
    if not any(x is not None for x in v.values()) and not note:
        return {"ok": False, "error": "고칠 값이나 메모를 하나 이상 적어 주세요"}
    rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "id": uid, "name": ups[uid].get("name"), "org": org, "contact": ct, "values": {k: x for k, x in v.items() if x is not None}, "note": note, "status": "검토 전"}
    with _lk:
        try:
            INBOX.parent.mkdir(exist_ok=True)
            n = sum(1 for _ in INBOX.open(encoding="utf-8")) if INBOX.exists() else 0
            if n >= 5000:
                return {"ok": False, "error": "지금은 접수가 많아요. 잠시 뒤에 다시 해 주세요"}
            with INBOX.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            return {"ok": False, "error": "저장하지 못했어요"}
    return {"ok": True, "n": n + 1}


def muni_current(u: dict) -> dict:
    """입력 화면에 미리 채워 보여줄 지금 값(고치기 전 값)과 출처 등급."""
    from . import tiers
    try:
        TR = tiers.resolve(u); I = TR["inputs"]
    except Exception:
        TR, I = None, {}

    def val(k):
        return (I.get(k) or {}).get("value")
    pc = val("pump_capacity")
    return {"id": u["id"], "name": u.get("name"), "area": u.get("region"),
            "box_length_m": val("box_length"), "width_m": val("width"), "clearance_m": val("clearance"),
            "pump_total_m3min": round(pc * 60, 2) if isinstance(pc, (int, float)) else None,
            "unconfirmed": bool(TR and TR["range_fields"]), "tier_name": TR["tier_name"] if TR else "",
            "pump_source": (I.get("pump_capacity") or {}).get("grade", ""), "length_source": (I.get("box_length") or {}).get("source", "")}
