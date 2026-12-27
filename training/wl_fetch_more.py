"""[하천 수위 AI 확장] 전국 '하천 옆 지하차도'와 가까운 수위 관측소 45곳 + 상류 관측소 + 주변 우량계의
2018~2026 홍수기(6~9월) 10분 자료를 홍수통제소에서 받는다 → data/hist/{code}.csv (이미 받은 달은 건너뜀)
· 목록: data/wl_expand.json  · 30분 제한 때문에 24분이 지나면 멈추고 inbox 에 자기 자신을 다시 넣어 이어서 받음
· 다 받으면 wl_pack 작업을 자동으로 넣음"""
import calendar, csv, json, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jamgi import sources as S
T0 = time.time(); LIMIT = 24 * 60
OUT = S.ROOT / "data" / "hist"; OUT.mkdir(parents=True, exist_ok=True)
CFG = json.loads((S.ROOT / "data" / "wl_expand.json").read_text(encoding="utf-8"))
YEARS = range(2018, 2027); MONTHS = (6, 7, 8, 9)
jobs = [("waterlevel", c, "wl") for c in CFG["wl"]] + [("rainfall", c, "rf") for c in CFG["rf"]]
STATE = S.ROOT / "out" / "wl_fetch_state.json"
state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def fetch(kind, code, a, b, field):
    for k in range(3):
        try:
            d = S.hrfco(f"{kind}/list/10M/{code}/{a}/{b}.json")
            return [(r["ymdhm"], (r.get(field) or "").strip()) for r in d.get("content", [])]
        except Exception as e:
            err = e; time.sleep(0.5 * (k + 1))
    raise err


def one(job):
    kind, code, field = job
    f = OUT / f"{code}.csv"
    have = set()
    if f.exists():
        with open(f, encoding="utf-8") as fh:
            have = {r[0][:6] for r in csv.reader(fh) if r}
    done_m = set(state.get(code, []))
    rows, n_new = [], 0
    for y in YEARS:
        for m in MONTHS:
            ym = f"{y}{m:02d}"
            if ym in have or ym in done_m: continue
            if time.time() - T0 > LIMIT: break
            last = calendar.monthrange(y, m)[1]; got = []
            try:
                for a, b in ((1, 15), (16, last)):
                    got += fetch(kind, code, f"{ym}{a:02d}0000", f"{ym}{b:02d}2350", field)
                    time.sleep(0.1)
            except Exception as e:
                print("fail", code, ym, S.mask(e), flush=True); continue
            rows += got; done_m.add(ym); n_new += 1
    if rows:
        with open(f, "a", encoding="utf-8", newline="") as fh:
            csv.writer(fh).writerows(sorted(set(rows)))
    return code, sorted(done_m), n_new


left = 0
with ThreadPoolExecutor(3) as ex:
    for code, dm, n in ex.map(one, jobs):
        state[code] = dm
        print(code, "새로 받은 달", n, flush=True)
STATE.write_text(json.dumps(state), encoding="utf-8")
for kind, code, field in jobs:
    f = OUT / f"{code}.csv"
    have = set()
    if f.exists():
        with open(f, encoding="utf-8") as fh: have = {r[0][:6] for r in csv.reader(fh) if r}
    have |= set(state.get(code, []))
    left += sum(1 for y in YEARS for m in MONTHS if f"{y}{m:02d}" not in have)
print("남은 달", left, "경과", round(time.time() - T0), "s")
inbox = S.ROOT / "inbox"
if left and time.time() - T0 > LIMIT - 30:
    k = int(time.time()) % 100000
    (inbox / f"wl_fetch_more__{k}.task").write_text("next", encoding="utf-8"); print("이어서 받기 예약")
else:
    (inbox / "wl_pack.task").write_text("next", encoding="utf-8"); print("묶기 작업 예약")
