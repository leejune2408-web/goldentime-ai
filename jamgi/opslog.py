"""섀도 운영 로그 — 서버가 계산한 판단·입력을 10분 간격으로 JSONL 에 남기고, 사후에 요약(가동률·예측-관측 쌍)을 만든다.
목적: 실제 호우 때 '그 시각에 시스템이 무엇을 보고 무엇을 권고했나'를 사후 검증 가능한 기록으로 남김(조작·개입 없음).
저장: out/ops/ops_YYYYMMDD.jsonl (키·IP·사용자 정보 없음). 환경변수 JAMGI_OPSLOG=0 이면 끔.
"""
import datetime as dt, json, os, threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = Path(os.environ.get("JAMGI_OPSDIR", ROOT / "out" / "ops"))
ENABLED = os.environ.get("JAMGI_OPSLOG", "1") != "0"
SLOT_MIN = 10
_lock = threading.Lock()
_last = {}          # id -> 마지막으로 기록한 10분 칸

LEVELS = ["정상", "관심", "주의", "통제준비", "즉시통제"]


def _slot(now: dt.datetime) -> str:
    return now.replace(minute=now.minute - now.minute % SLOT_MIN, second=0, microsecond=0).isoformat(timespec="minutes")


def record(st: dict, now: dt.datetime | None = None) -> dict | None:
    """상태 한 건(live.status 결과)에서 기록할 필드만 추린다. 오류 상태는 error 로 표시."""
    now = now or dt.datetime.now()
    r = {"slot": _slot(now), "id": st.get("id")}
    if st.get("error"):
        r["error"] = str(st["error"])[:40]
        return r
    v4 = st.get("rain_v4") or {}
    ai = st.get("ai") or {}
    r.update({"obs_time": st.get("obs_time"), "wl_el": st.get("wl_el"), "to_pfh": st.get("to_pfh"),
              "rain_1h": st.get("rain_1h"), "rain_src": st.get("rain_source"), "level": st.get("level"),
              "lead_control_min": st.get("lead_control_min"), "lead_danger_min": st.get("lead_danger_min"),
              "forecaster": st.get("forecaster"), "fc_max": st.get("rain_fcst_max"),
              "v4_p30": v4.get("p30"), "v4_p60": v4.get("p60"), "v3_60": v4.get("v3_60"), "safe60": v4.get("safe60"),
              "v4_src": v4.get("source"), "ai_decision": ai.get("decision")})
    return r


def log_all(statuses: list, now: dt.datetime | None = None) -> int:
    """all_status 결과를 기록. 같은 10분 칸·같은 대상은 한 번만. 기록 건수 반환. 실패해도 서버에 영향 없음."""
    if not ENABLED:
        return 0
    now = now or dt.datetime.now()
    n = 0
    try:
        with _lock:
            DIR.mkdir(parents=True, exist_ok=True)
            fp = DIR / f"ops_{now:%Y%m%d}.jsonl"
            lines = []
            for st in statuses:
                r = record(st, now)
                if not r.get("id") or _last.get(r["id"]) == r["slot"]:
                    continue
                _last[r["id"]] = r["slot"]
                lines.append(json.dumps(r, ensure_ascii=False))
            if lines:
                with open(fp, "a", encoding="utf-8") as f:
                    f.write("\n".join(lines) + "\n")
            n = len(lines)
    except Exception:
        return 0
    return n


def load(dirpath: Path | None = None) -> list:
    rows = []
    for fp in sorted(Path(dirpath or DIR).glob("ops_*.jsonl")):
        for ln in fp.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(ln))
            except Exception:
                pass
    return rows


def report(dirpath: Path | None = None) -> dict:
    """요약: 대상별 기록 칸 수·오류율, 단계 분포, 단계 상향 구간, 예측(60분 강우)-관측 쌍."""
    rows = load(dirpath)
    out = {"records": len(rows), "from": None, "to": None, "by_id": {}}
    if not rows:
        return out
    out["from"], out["to"] = min(r["slot"] for r in rows), max(r["slot"] for r in rows)
    span = (dt.datetime.fromisoformat(out["to"]) - dt.datetime.fromisoformat(out["from"])).total_seconds() / 60 / SLOT_MIN + 1
    out["expected_slots"] = int(span)
    ids = sorted({r["id"] for r in rows})
    for i in ids:
        rs = sorted((r for r in rows if r["id"] == i), key=lambda r: r["slot"])
        ok = [r for r in rs if not r.get("error")]
        lv = {}
        for r in ok:
            lv[r.get("level")] = lv.get(r.get("level"), 0) + 1
        # 단계 상향 구간: 통제준비 이상이 이어진 묶음
        eps, cur = [], None
        for r in ok:
            hi = r.get("level") in ("통제준비", "즉시통제")
            if hi and cur is None:
                cur = {"start": r["slot"], "end": r["slot"], "peak_el": r.get("wl_el")}
            elif hi:
                cur["end"] = r["slot"]; cur["peak_el"] = max(cur["peak_el"] or 0, r.get("wl_el") or 0)
            elif cur:
                eps.append(cur); cur = None
        if cur:
            eps.append(cur)
        # 예측-관측: t 시점의 v4 60분 예측 vs t+60 시점 관측된 '직전 1시간 강우'(rain_1h)
        by = {r["slot"]: r for r in ok}
        pairs = []
        for r in ok:
            t2 = (dt.datetime.fromisoformat(r["slot"]) + dt.timedelta(minutes=60)).isoformat(timespec="minutes")
            if r.get("v4_p60") is not None and t2 in by and by[t2].get("rain_1h") is not None:
                pairs.append((r["v4_p60"], by[t2]["rain_1h"], r.get("v3_60")))
        pr = {"n": len(pairs)}
        if pairs:
            e4 = [(p - o) ** 2 for p, o, _ in pairs]
            pr["rmse_v4_mm"] = round((sum(e4) / len(e4)) ** .5, 2)
            e3 = [(v3 - o) ** 2 for _, o, v3 in pairs if v3 is not None]
            if e3:
                pr["rmse_v3_mm"] = round((sum(e3) / len(e3)) ** .5, 2)
            pr["rain_ge_20_obs"] = sum(1 for _, o, _ in pairs if o >= 20)
        out["by_id"][i] = {"slots": len(rs), "errors": len(rs) - len(ok), "uptime_pct": round(100 * len(ok) / max(1, span), 1),
                           "levels": lv, "alert_episodes": eps, "forecast_obs_pairs": pr}
    return out


if __name__ == "__main__":
    import sys
    print(json.dumps(report(Path(sys.argv[1]) if len(sys.argv) > 1 else None), ensure_ascii=False, indent=1))
