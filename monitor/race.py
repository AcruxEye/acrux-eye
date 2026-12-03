"""Live slot race feed (user monitor, service acrux-race, always on). Every 15 s reads the current slot of Acrux and Solana
and writes /opt/acrux-site/data/race.json with each chain's slot, the time it was read, and its measured slot time over the
last few readings. The page counts forward between updates from these anchors, so the counters tick smoothly without
hammering either RPC (about 5,800 calls a day each).
"""
import json, os, time, urllib.request
from collections import deque

OUT = "/opt/acrux-site/data/race.json"
RPCS = {"acrux": "https://rpc.acrux.computer", "solana": "https://api.mainnet-beta.solana.com"}
EVERY = 15
os.umask(0o002)
hist = {k: deque(maxlen=21) for k in RPCS}          # about 5 minutes of readings

def slot(u):
    req = urllib.request.Request(u, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getSlot", "params": [{"commitment": "processed"}]}).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": "acrux-monitor"})
    t0 = time.time(); j = json.loads(urllib.request.urlopen(req, timeout=8).read())
    return j["result"], (t0 + time.time()) / 2       # time of reading: middle of the request

while True:
    out = {}
    for k, u in RPCS.items():
        try:
            s, t = slot(u); hist[k].append((t, s))
        except Exception:
            pass
        h = hist[k]
        if h:
            (t0, s0), (t1, s1) = h[0], h[-1]
            out[k] = {"slot": s1, "read_at": round(t1, 3), "ms_per_slot": round((t1 - t0) * 1000 / (s1 - s0), 1) if s1 > s0 else None,
                      "stale": time.time() - t1 > 3 * EVERY}
    if out.get("acrux", {}).get("ms_per_slot") and out.get("solana", {}).get("ms_per_slot"):
        out["acrux_slots_per_solana_slot"] = round(out["solana"]["ms_per_slot"] / out["acrux"]["ms_per_slot"], 2)
    out["generated"] = int(time.time())
    try:
        with open(OUT + ".tmp", "w") as f: json.dump(out, f, separators=(",", ":"))
        os.replace(OUT + ".tmp", OUT)
    except Exception:
        pass
    time.sleep(EVERY)
