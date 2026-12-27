"""담당자용 상황보고 문안 + 재난안전데이터 공유플랫폼 통제정보 입력용 레코드 자동 생성 (규칙 기반, 근거 수치 인용)"""
from __future__ import annotations
import datetime as dt

ACTION = {"정상": "평시 감시 유지", "관심": "상황 모니터링 강화(10분 간격 확인)",
          "주의": "현장 순찰 및 차단시설 작동 점검", "통제준비": "통제 인력 현장 배치, 차단시설 대기, 우회로 안내 준비",
          "즉시통제": "지하차도 진입 즉시 차단, 공유플랫폼 통제정보 입력(내비 우회 안내), 내부 잔류 차량 대피 확인"}


def make(u: dict, cfg: dict, agency: str = "(관할 도로관리청)") -> dict:
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    lv = u.get("level", "정상")
    lines = [f"[골든타임 AI · 지하차도 침수 선제통제 권고] {now}",
             f"■ 대상: {u['name']} ({cfg.get('region', '')})",
             f"■ 권고 단계: {lv}",
             "■ 판단 근거:"]
    lines += [f"  - {r}" for r in u.get("reasons", [])]
    if u.get("linked"):
        lines.append(f"  - {u.get('wl_name')} 수위 {u.get('wl'):.2f}m (계획홍수위까지 {u.get('to_pfh'):.2f}m, 관측 {u.get('obs_time')})")
    a = u.get("ai")
    if a:
        lines.append(f"  - AI 수위 예측({u.get('forecaster')}): 60분 뒤 {a['mid'][60]:.2f}m (P10~P90 {a['lo'][60]:.2f}~{a['hi'][60]:.2f}m), "
                     f"120분 뒤 {a['mid'][120]:.2f}m (P90 {a['hi'][120]:.2f}m)")
    elif u.get("forecaster"):
        lines.append(f"  - 하천 수위 예측: {u['forecaster']}" + (f" ({u['ai_note']})" if u.get("ai_note") else ""))
    lines.append(f"  - 최근 1시간 강우 {u.get('rain_1h')}mm ({u.get('rf_name')}) · 강우 예측: {u.get('rain_source', '-')}")
    lines.append(f"■ 조치 권고: {ACTION.get(lv, '-')}")
    lines.append("■ 최종 통제 결정은 담당자가 현장 확인 후 판단합니다. (본 권고는 의사결정 지원용)")
    record = {"시설구분": "지하차도", "시설명": u["name"], "위도": cfg.get("lat"), "경도": cfg.get("lon"),
              "주소": cfg.get("region", ""), "통제구분": "사전통제(권고)" if lv in ("통제준비", "즉시통제") else "해당없음",
              "권고단계": lv, "권고시각": now, "사유": " / ".join(u.get("reasons", [])),
              "근거자료": "홍수통제소 10분 수위·강우, 기상청 초단기예보" + (", AI 수위예측 v2" if a else ""), "입력기관": agency, "상태": "담당자 승인 대기"}
    return {"text": "\n".join(lines), "record": record}
