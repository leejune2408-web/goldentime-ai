"""[하천 수위 AI 확장] 받은 수위·강우 10분 자료를 학습용 한 파일로 묶는다 → out/wl_pack.npz (클라우드 학습용)
· 시간 축: 2018~2026 6/1~9/30 10분 (rain_nowcast_v3 와 같음) · 수위는 jamgi.ai.load_station(영점 보정 포함)"""
import csv, json, sys, datetime as dt
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from jamgi import ai
CFG = json.loads((ROOT / "data" / "wl_expand.json").read_text(encoding="utf-8"))
extra_wl = ["3011665", "3011628", "3011635", "3011645", "3011650", "3011660", "3301645", "3301630", "3301640", "3301635", "3301625"]
extra_rf = ["30114030", "30114060", "30114040", "30114010", "30114020", "30114070", "30114120", "33014110", "33014010", "33014120", "33014100"]
times = []
for y in range(2018, 2027):
    t = dt.datetime(y, 6, 1)
    while t < dt.datetime(y, 10, 1): times.append(t); t += dt.timedelta(minutes=10)
ix = {t: i for i, t in enumerate(times)}
out = {}
for kind, codes in (("wl", sorted(set(CFG["wl"]) | set(extra_wl))), ("rf", sorted(set(CFG["rf"]) | set(extra_rf)))):
    for c in codes:
        s = ai.load_station(c)
        v = np.full(len(times), np.nan, dtype=np.float32)
        for t, x in s.items():
            i = ix.get(t)
            if i is not None: v[i] = x
        n = int((~np.isnan(v)).sum())
        print(kind, c, n, flush=True)
        if n > 2000: out[f"{kind}_{c}"] = v
np.savez_compressed(ROOT / "out" / "wl_pack.npz", t0=np.array(str(times[0])), **out)
print("저장", len(out), "개 시계열", (ROOT / "out" / "wl_pack.npz").stat().st_size // 1024, "KB")
