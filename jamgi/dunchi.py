"""둔치·하상 주차장 침수 감시 (지하차도 엔진의 하천 수위 부분을 그대로 다른 시설에 적용한 확장 시범)

· 대상: 전국주차장정보표준데이터(공공데이터포털)에서 이름에 둔치·하상·하부·제방 등이 들어간 주차장 중
        홍수통제소 수위 관측소에서 3km 안에 있는 곳 (data/dunchi.json)
· 판단(관측소 기준 수위 이름: att=관심, wrn=홍수주의보 기준) — 지하차도 앱과 같이 '조용한 알림 → 소리 알림' 두 단계
    1 옮길 준비(조용한 알림): 둔치 사건 예측기(models/dunchi_clf.json)가 "2시간 안에 관심 수위를 넘을 확률" 50% 이상
    2 차를 옮기세요(소리 알림): 하천 수위 AI 가 2시간 안에 관심 수위 도달을 예측
    3 잠기기 시작: 지금 수위 ≥ 관심 수위        4 진입 금지: 지금 수위 ≥ 홍수주의보 기준 수위
  과거 9년(2018~2026 6~9월) 연도 제외 검증 결과는 data/dunchi.json 의 eval 에 있다.
  물이 불어날 때(1시간 10cm 이상 상승 또는 관심 수위 1m 아래)만 AI 를 부른다.
· 한계: 주차장 바닥 높이는 모른다. 관측소의 관심 수위를 '둔치가 잠기기 시작할 수 있는 높이'로 본 것이고,
        관측소와 주차장 사이 거리만큼 물이 닿는 시각은 몇 분 어긋날 수 있다. 실제 통제는 지자체 안내가 우선."""
from __future__ import annotations
import datetime as dt, json, math, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "dunchi.json"
LV = ["정상", "관심", "주의", "통제준비", "즉시통제"]
_c = {"t": 0.0, "v": None}
_out = {"t": 0.0, "v": None}


def lots():
    if time.time() - _c["t"] > 600:
        try:
            _c["v"] = json.loads(DATA.read_text(encoding="utf-8"))
        except Exception:
            _c["v"] = {"stations": {}, "lots": []}
        _c["t"] = time.time()
    return _c["v"]


_clf = {"v": None, "t": 0.0}


def clf():
    if _clf["v"] is None or time.time() - _clf["t"] > 3600:
        try:
            _clf["v"] = json.loads((ROOT / "models" / "dunchi_clf.json").read_text(encoding="utf-8"))
        except Exception:
            _clf["v"] = {}
        _clf["t"] = time.time()
    return _clf["v"]


def prob(x: list) -> float | None:
    """numpy 없이도 되는 나무 모델 계산(학습 때 scikit-learn 결과와 차이 1e-19 확인)"""
    M = clf()
    if not M.get("trees") or len(x) != M.get("nf"):
        return None
    s = M["base"]
    for t in M["trees"]:
        i = 0
        while not t["leaf"][i]:
            v = x[t["f"][i]]
            left = bool(t["m"][i]) if (v is None or v != v) else v <= t["t"][i]
            i = t["l"][i] if left else t["r"][i]
        s += t["v"][i]
    return 1.0 / (1.0 + math.exp(-s))


def judge_station(st: dict, rows: list, fc: dict | None, fx=None):
    """반환 (단계 0~4, 이유)"""
    if not rows:
        return None, "수위 자료 없음"
    att, wrn = st.get("att"), st.get("wrn")
    try:                                               # 수위 자료 이상(영점·단위 변경 등)이면 판단하지 않는다 — 헛경보 방지
        from .riverwatch import suspect
        sus = suspect({"alm": st.get("alm") if st.get("alm") is not None else (wrn + 2 if wrn is not None else None), "wrn": wrn}, rows)
    except Exception:
        sus = ""
    if sus:
        return 0, f"{st['name']} 수위 자료가 이상해서({sus}) 판단에서 뺐어요"
    wl = rows[-1][1]
    if wrn is not None and wl >= wrn:
        return 4, f"{st['name']} 수위 {wl:.2f}m — 홍수주의보 기준 수위({wrn}m) 이상, 둔치 진입 자제 권고"
    if att is not None and wl >= att:
        return 3, f"{st['name']} 수위 {wl:.2f}m — 관심 수위({att}m) 이상, 둔치가 잠기기 시작할 수 있어요"
    if fc and att is not None:
        hit = sorted(h for h, v in fc.items() if v >= att)
        if hit:
            return 2, f"하천 수위 AI: {hit[0]}분 안에 {st['name']} 관심 수위({att}m) 도달 예측 — 차를 옮기세요"
    if fx and att is not None:
        x, w0, lv = fx
        hs = [30, 60, 90, 120, 180]
        if all(h in lv for h in hs):
            p = prob(list(x) + [att - w0, att - w0] + [lv[h] - att for h in hs])
            th = clf().get("th", 0.5)
            if p is not None and p >= th:
                return 1, f"둔치 침수 예측기: 2시간 안에 관심 수위를 넘을 가능성 {round(p * 100)}% — 차를 옮길 준비"
    return 0, f"{st['name']} 수위 {wl:.2f}m (관심 수위까지 {att - wl:.2f}m)" if att is not None else ""


def status(now: dt.datetime | None = None) -> dict:
    if _out["v"] and time.time() - _out["t"] < 300:
        return _out["v"]
    from . import riverwatch
    D = lots(); now = now or dt.datetime.now(); per = {}
    for code, st in D.get("stations", {}).items():
        try:
            rows = riverwatch._hist(code, now)
        except Exception:
            rows = []
        fc = fx = None
        rising = len(rows) >= 7 and rows[-1][1] - rows[-7][1] >= 0.10
        near = bool(rows) and st.get("att") is not None and rows[-1][1] >= st["att"] - 1.0
        if rising or near:
            try:
                from . import wl_ai
                fc = wl_ai.forecast(code, now)
                fx = wl_ai.features(code, now)
            except Exception:
                fc = fx = None
        lv, why = judge_station(st, rows, fc, fx)
        per[code] = {"level": lv, "why": why, "wl": rows[-1][1] if rows else None, "fc": fc}
    items = []
    for L in D.get("lots", []):
        p = per.get(L["station"], {})
        items.append({"name": L["name"], "lat": L["lat"], "lon": L["lon"], "spaces": L.get("spaces"), "area": L.get("area"),
                      "station": D["stations"][L["station"]]["name"], "km": L.get("km"),
                      "level": p.get("level"), "why": p.get("why", "")})
    v = {"time": now.strftime("%Y-%m-%d %H:%M"), "lots": items, "eval": D.get("eval"), "note": D.get("note")}
    _out.update(t=time.time(), v=v)
    return v
