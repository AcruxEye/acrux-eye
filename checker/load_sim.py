"""Load simulation with Acrux's own packing rules (merge + Algorithm 4, four tracks), via `acrux replay --block`.

For N recent Solana blocks: fetch the block once, then replay it whole and thinned to 10%, 25% and 50% of its
non-vote transactions (random choice, same seed for every block). Records how many 50 ms Acrux slots each needs.
Solana makes a block about every 215 ms (measured 1 Dec); Acrux has 215 / 56 = 3.8 slots in that time.
If a load level needs more Acrux slots per Solana block than that, a queue builds up at that load.

Limits: placement uses each transaction's requested compute limit, not what it really uses (an upper bound on
the room it takes); network time, execution time and consensus under load are not simulated.
"""
import json, os, random, statistics, subprocess, sys, time

ACRUX = "/opt/replay/acrux/node/target/release/acrux"
ENV = dict(l.strip().split("=", 1) for l in open("/opt/replay/.env") if "=" in l and not l.startswith("#"))
RPC = ENV["SOLANA_RPC"]; HOST = RPC.split("://")[-1].split("/")[0].split("?")[0]
D = "/opt/replay/net/sim"; os.makedirs(D, exist_ok=True)
N = int(sys.argv[1]) if len(sys.argv) > 1 else 40
LEVELS = (0.10, 0.25, 0.50, 1.00)
VOTE = "Vote111111111111111111111111111111111111111"

def run(args):
    r = subprocess.run([ACRUX, "replay", *args, "--rows", "0", "--json", f"{D}/out.json"], capture_output=True, text=True, timeout=240)
    if r.returncode != 0: return None, ((r.stderr + r.stdout).replace(RPC, HOST).strip().splitlines() or ["?"])[-1][:120]
    rec = json.load(open(f"{D}/out.json")); os.remove(f"{D}/out.json"); return rec, None

import urllib.request
def rpc(m, p):
    j = json.loads(urllib.request.urlopen(urllib.request.Request(RPC, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": p}).encode(), headers={"Content-Type": "application/json"}), timeout=30).read())
    if "error" in j: raise RuntimeError(str(j["error"])[:100])
    return j["result"]

top = rpc("getSlot", [{"commitment": "finalized"}]) - 64
res = {lv: [] for lv in LEVELS}; tx_full = []; cu_full = []; used = []; slot = top; done = 0; t0 = time.time()
while done < N and time.time() - t0 < 900:
    slot -= random.randint(5, 40)
    path = f"{D}/block.json"
    rec, err = run(["--rpc", RPC, "--slot", str(slot), "--save", path])
    if err: continue          # skipped slot or a fetch error: try another
    block = json.load(open(path)); txs = block["transactions"]
    def is_vote(t):
        try: ks = t["transaction"]["message"]["accountKeys"]
        except (KeyError, TypeError): return False
        return any((k if isinstance(k, str) else k.get("pubkey")) == VOTE for k in ks)
    other = [t for t in txs if not is_vote(t)]
    for lv in LEVELS:
        if lv == 1.0: r = rec
        else:
            rnd = random.Random(slot * 1000 + int(lv * 100))
            b = dict(block); b["transactions"] = [t for t in other if rnd.random() < lv]
            json.dump(b, open(f"{D}/thin.json", "w")); r, e = run(["--block", f"{D}/thin.json"])
            if e: continue
        res[lv].append((r["transactions"], len(r["acruxSlots"]), r.get("cuRequested", 0)))
    tx_full.append(rec["transactions"]); cu_full.append(rec.get("cuRequested", 0)); done += 1
    used.append(sum(((t.get("meta") or {}).get("computeUnitsConsumed") or 0) for t in other))
    os.remove(path)
for f in ("thin.json",):
    if os.path.exists(f"{D}/{f}"): os.remove(f"{D}/{f}")

BUDGET = 215 / 56
print(f"{done} Solana blocks, slots near {top:,} | median {statistics.median(tx_full):.0f} non-vote tx and {statistics.median(cu_full) / 1e6:.0f}M CU requested per block | {time.time() - t0:.0f} s | rpc {HOST}")
print(f"median CU actually used by non-vote tx per block: {statistics.median(used) / 1e6:.0f}M")
print(f"Acrux slots available per Solana block (215 ms / 56 ms): {BUDGET:.1f}")
print(f"{'load':>6} {'tx/block':>9} {'Acrux slots needed: median':>27} {'p90':>5} {'max':>5} {'blocks that fit':>16}")
for lv in LEVELS:
    R = res[lv]
    if not R: continue
    S = sorted(s for _, s, _ in R)
    fit = sum(s <= BUDGET for s in S) / len(S) * 100
    print(f"{lv * 100:>5.0f}% {statistics.median(t for t, _, _ in R):>9.0f} {statistics.median(S):>27.1f} {S[int(len(S) * 0.9) - 1]:>5} {S[-1]:>5} {fit:>15.0f}%")
json.dump({"levels": {str(k): v for k, v in res.items()}, "tx_full": tx_full, "cu_full": cu_full, "used": used, "top": top}, open(f"{D}/result-{int(t0)}.json", "w"))
