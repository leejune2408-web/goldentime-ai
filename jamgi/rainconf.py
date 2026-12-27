"""비 확인 등급(A/B/C) — 현장 의견 반영(2026-11-19)

  '지금 이 지점에 정말 센 비가 오고 있나'를 얼마나 믿을 수 있는지를 따로 매긴다. (지점 신뢰 등급과는 다른 것)
    A: 가장 가까운 우량계가 3km 이내이고, 10분 간격으로 2번 연속 기준을 넘음
    B: 2번 연속 기준을 넘고, 다른 근거 하나가 더 같은 말을 함(보조 우량계 · 기상청 실황 · 레이더)
    C: 그 밖의 경우(우량계가 멀거나, 한 곳만 말하거나, 1번만 넘음)
  시민 소리·진동 알림은 A·B 에서만 낸다. C 는 시민에게는 '관심'(조용한 알림)까지만 보이고, 담당자 화면에 'CCTV 확인 필요'로 올린다.
  단, 비 말고 다른 확인 신호가 있으면(하수관 수위 상승 · 실제 통제 정보 · 주민 제보 2건 이상 · 연결된 하천이 위험수위 1m 안) 등급을 한 단계 올린다.
  근거: out/seoul_gauge_eval.json — 서울 우량계 50곳을 한 곳씩 빼고, 나머지로 그 지점의 센 비를 맞힌 결과(거리가 멀수록 헛알림이 늘어남).
  이 등급은 '비 측정이 믿을 만한가'만 말한다. 물 계산·하천 AI·제보·통제 정보로 오른 단계는 그대로 두고, 비로 오른 단계만 걸러낸다."""
from __future__ import annotations
import json
from . import names as _nm
from pathlib import Path

LV = ["정상", "관심", "주의", "통제준비", "즉시통제"]
ROOT = Path(__file__).resolve().parent.parent
_alts: dict = {"m": None, "v": {}}


def alts(uid: str) -> list:
    """주 우량계 말고 가까운 보조 우량계 2곳(tasks/build_alts.py 가 만든 data/rain_alts.json)"""
    p = ROOT / "data" / "rain_alts.json"
    try:
        m = p.stat().st_mtime
    except OSError:
        return []
    if _alts["m"] != m:
        try:
            _alts.update(m=m, v=json.loads(_nm.fix_text(p.read_text(encoding="utf-8"))))
        except Exception:
            _alts.update(m=m, v={})
    return _alts["v"].get(uid) or []


def heavy(r1: float, r3: float, k: float = 1.0) -> bool:
    return r1 >= 30 * k or r3 >= 60 * k


def pre(r1: float, r3: float) -> bool:
    """담당자 '확인 요청' 단계(시민 알림 아님): 1시간 20mm 또는 3시간 40mm.
    근거(2026-11-19, out/eval_new.json): 실제 지하차도 통제 230건 중 이 단계(+하천 관심수위)에서 미리 잡힌 것 136건(59%),
    통제보다 앞선 시간 중앙 130분, 지점당 한 해 약 5회. 1시간 30mm·3시간 60mm 기준만으로는 78건(34%)·중앙 70분."""
    return r1 >= 20 or r3 >= 40


def confirm_signals(st: dict) -> list:
    """비 말고 다른 확인 신호. 있으면 비 확인 등급이 C 여도 시민 알림을 막지 않는다."""
    out = []
    sw = st.get("sewer") or {}
    if st.get("sewer_full") or sw.get("high") or sw.get("rising"):
        out.append("하수관 수위가 올라 있어요")
    sf = st.get("safety") or {}
    if sf.get("control"):
        out.append("실제 통제 정보가 올라왔어요")
    rep = sf.get("rep") or {}
    if max(rep.get("water", 0), rep.get("closed", 0)) >= 2:
        out.append("주민 제보가 2곳 이상이에요")
    if st.get("linked") and st.get("to_pfh") is not None and st["to_pfh"] <= 1.0:
        out.append("연결된 하천이 위험수위 1m 안이에요")
    if st.get("river_obs"):                                  # 2026-11-23 하천 관측 규칙(riverwatch.obs_top): 홍수경보 수위를 넘어 오르는 중
        out.append("하천 수위가 홍수경보 기준을 넘어 오르고 있어요")
    return out


def grade(ev: dict, nconfirm: int) -> tuple:
    """ev: live.status 가 모은 근거. 반환 (등급 'A'|'B'|'C'|'', 이유 문장)
    2026-11-20: 전국 우량계 399곳 검증 확률(jamgi/raingrade.py)이 있으면 그것으로 정한다 — A 정밀도 전국 93.1%·서울 외부 시험 91.8%(예전 규칙 74%·69%).
    확률이 없으면(모델 파일 없음·계산 실패) 예전 규칙(거리 3km·2번 연속·보조 근거)."""
    p = ev.get("p_heavy") if ev else None
    if not ev or (not ev.get("heavy_now") and (p is None or p < 0.75)):
        return "", ""
    if p is not None:
        from .raingrade import thresholds
        tA, tB = thresholds()
        pct = int(round(p * 100))
        if p >= tA:
            g, why = "A", f"주변 우량계를 함께 본 결과 지금 센 비일 확률 {pct}% (전국·서울 검증에서 이 등급은 10번 중 9번 이상 맞음)"
        elif p >= tB:
            g, why = "B", f"센 비일 확률 {pct}% — 10번 중 8번꼴로 맞는 등급이라 담당자 확인을 함께 요청해요"
        else:
            g, why = "C", f"가까운 우량계는 기준을 넘었지만 주변을 함께 보면 센 비일 확률 {pct}%로 낮아요 — 담당자 확인"
        if g != "A" and nconfirm:
            g = {"C": "B", "B": "A"}[g]
            why += " · 다른 확인 신호가 있어 한 단계 올렸어요"
        return g, why
    km = ev.get("km")
    two = bool(ev.get("two"))
    second = ev.get("second") or []
    if two and km is not None and km <= 3:
        g, why = "A", f"가장 가까운 우량계가 {km:.1f}km이고 2번 연속 기준을 넘었어요"
    elif two and second:
        g, why = "B", f"2번 연속 기준을 넘었고 {second[0]}도 같은 말을 해요"
    elif not two:
        g, why = "C", "기준을 넘은 지 10분이 안 돼 한 번 더 지켜보고 있어요"
    elif km is None or km > 3:
        g, why = "C", f"가장 가까운 우량계가 {('%.1fkm' % km) if km is not None else '멀리'} 떨어져 있고 다른 근거가 없어요"
    else:
        g, why = "C", "근거가 모자라요"
    if g != "A" and nconfirm:
        g = {"C": "B", "B": "A"}[g]
        why += " · 다른 확인 신호가 있어 한 단계 올렸어요"
    return g, why


_PREV_A = {}                     # 지점 id → (A 가 처음 나온 시각, 가장 최근에 A 였던 시각)
A_WAIT = 20 * 60                 # 센 비 A 가 이만큼 이어져야 시민 소리 알림(호우경보·다른 확인 신호가 있으면 기다리지 않음)
A_GAP = 15 * 60                  # 계산이 이보다 오래 비면 '이어짐'으로 보지 않고 처음부터 다시 센다(서버 계산 간격은 이보다 짧아야 함)


def apply(st: dict, u: dict) -> dict:
    """계산이 끝난 판단(st)에 비 확인 등급·시민 표시 단계·담당자 확인 요청을 붙인다. 'level' 은 담당자용 그대로 둔다."""
    if st.get("error"):
        return st
    ev = st.get("rain_ev") or {}
    cs = confirm_signals(st)
    g, why = grade(ev, len(cs))
    # 2026-11-22 헛알림 실험(2020~26 여름 한 해씩 빼고 채점): 센 비 판단이 20분 이어질 때만 시민 소리 알림 → 알림 62% 감소, 의미 있는 알림 62→81%
    import time as _t
    uid = u.get("id") if isinstance(u, dict) else None
    # 2026-11-23 추가: 기상청 호우경보 구역 안이면 20분을 기다리지 않는다(전국 통제 911건 재채점: 통제 전 소리 알림 354→386건, 한 곳당 한 여름 0.80→0.93번)
    # 2026-11-25 고침: 예전에는 15분 안의 '다음 계산' 한 번만 기다렸다(5~10분). 이제 A 가 처음 나온 때부터 실제로 20분이 지나야 한다. A 가 끊기면 다시 센다.
    kw_ = st.get("kma_warn") or {}
    if g == "A" and uid:
        now = _t.time(); first, last = _PREV_A.get(uid) or (now, now)
        if now - last > A_GAP:
            first = now
        _PREV_A[uid] = (first, now)
        if not cs and kw_.get("lvl", 0) < 3 and now - first < A_WAIT:
            g, why = "B", why + f". 20분 이어지는지 보고 있어요(지금 {int((now - first) // 60)}분째). 20분이 되면 시민 소리 알림을 보내요"
    elif uid:
        _PREV_A.pop(uid, None)
    st["rain_grade"], st["rain_grade_why"], st["confirm_signals"] = g, why, cs
    lvl = st.get("level", "정상"); rk = LV.index(lvl) if lvl in LV else 0
    cit = lvl
    cctv, cwhy = False, ""
    if g in ("B", "C") and rk >= 2 and not cs and (g == "C" or ev.get("p_heavy") is not None):   # 확률 A(≥90%)가 아니면 시민에게는 조용한 '관심'까지만(2026-11-20)
        cit = "관심"; cctv, cwhy = True, why
    est = (u.get("geometry") or {}).get("assumed") or u.get("expansion")
    if est and rk >= 1 and not cs:                           # 제원이 추정인 곳: 모르면 일찍 시민에게 알리지 않고 담당자에게 확인 요청
        cctv = True; cwhy = (cwhy + " · " if cwhy else "") + "제원이 추정값이라 현장 확인이 필요해요"
    if ev.get("watch_far") and not cctv and rk <= 1:         # 우량계가 멀어 센 비를 놓쳤을 수 있는 경우(예전 '모르면 일찍'의 대체)
        cctv = True; cwhy = f"우량계가 {ev['km']:.1f}km로 멀어 평소 기준의 {int(ev['watch_k']*100)}%만 넘었어요 — 담당자 CCTV 확인"
    if ev.get("pre_two") and not cctv:                      # 사전 통제가 많이 이뤄지는 비 단계 — 담당자에게만 확인 요청
        cctv = True; cwhy = f"비가 1시간 {ev.get('r1', 0):.0f}mm · 3시간 {ev.get('r3', 0):.0f}mm로 사전 통제가 많이 이뤄지는 단계예요 — CCTV·현장 확인"
    # 현장 의견(2026-11-19): '박스 하나 정도의 짧은 지하차도는 물 차는 게 다 보인다' — 실제 길이가 확인된 50m 미만 + 하천 연결 없음이면
    # 시민에게는 '주의'까지만(소리 알림 없음, 현장에서 눈으로 보이므로). 담당자 단계(level)는 그대로, 확인 신호가 있으면 막지 않는다.
    g_ = u.get("geometry") or {}
    try:
        blen = float(g_.get("box_length")) if not g_.get("assumed") else None
    except (TypeError, ValueError):
        blen = None
    if blen is not None and blen < 50 and not st.get("linked") and not cs and LV.index(cit) > 2 if cit in LV else False:
        cit = "주의"
        st["short_note"] = f"짧은 지하차도({blen:.0f}m)라 물이 차면 입구에서 보여요 — 시민 알림은 '주의'까지만"
    rw = st.get("river_watch") or {}
    if rw.get("wl") is not None and rw.get("att") is not None and rw["wl"] >= rw["att"] and not rw.get("suspect"):
        cctv = True
        cwhy = (cwhy + " · " if cwhy else "") + f"{rw['name']} 수위 {rw['wl']}m (관심 {rw['att']}m · 주의보 {rw.get('wrn')}m · 경보 {rw.get('alm')}m)"
    kw = st.get("kma_warn") or {}
    if kw.get("lvl", 0) >= 3:                              # 호우경보: 실제 통제 233건 중 39건을 더 미리 잡음(지점당 한 해 +0.1회) — data/eval_wrn.json
        cctv = True
        from .kmawarn import fmt
        cwhy = (cwhy + " · " if cwhy else "") + f"{kw.get('name', '')} 호우경보 발효 중({fmt(kw.get('ef', ''))}~) — 이 단계에서 사전 통제가 많아요"
    try:                                                   # 지자체 통제 판단 AI — 담당자 순위용(jamgi/ctrlhabit.py)
        from . import ctrlhabit
        cp = ctrlhabit.score(st, u)
        if cp is not None:
            st["ctrl_ai"] = round(cp, 4)
    except Exception:
        pass
    st["citizen_level"] = cit
    st["needs_cctv"] = bool(cctv)
    st["cctv_why"] = cwhy
    st["evidence"] = evidence(st, ev)
    return st


def evidence(st: dict, ev: dict) -> str:
    """담당자 화면에 보일 근거 한 줄: 우량계 이름·거리·mm"""
    if not ev:
        return ""
    bits = []
    if ev.get("rf_name"):
        bits.append(f"{ev['rf_name']} {('%.1fkm' % ev['km']) if ev.get('km') is not None else ''} · 1시간 {ev.get('r1', 0):.0f}mm · 3시간 {ev.get('r3', 0):.0f}mm")
    kw = st.get("kma_warn") or {}
    if kw.get("lvl"):
        bits.append(f"기상청 호우{'경보' if kw['lvl'] >= 3 else '주의보'}({kw.get('name', '')})")
    for a in ev.get("alts_txt") or []:
        bits.append(a)
    if ev.get("pt_r1") is not None:
        bits.append(f"기상청 실황 {ev['pt_r1']:.0f}mm")
    return " / ".join(b.strip() for b in bits if b.strip())
