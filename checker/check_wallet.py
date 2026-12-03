"""Sandwich-loss checker, first version. Read-only.

  python3 check_wallet.py <solana wallet> [--rpc URL] [--sigs 1000] [--blocks 40] [--out DIR]

1. Lists the wallet's recent transactions (getSignaturesForAddress) on a Solana RPC.
2. Keeps the swaps: transactions the wallet signed in which one of its tokens went up and
   SOL, wrapped SOL or a stablecoin went down, or the other way round.
3. Runs each swap's block through Acrux's own replay (`acrux replay --rpc URL --slot N --json`),
   built from the published source, and reads whether the swap is one of the block's sandwich victims.
   Acrux's detector: one trader buys the same thing just before the victim and sells it back just
   after, in the same block, on the same pool, and comes out ahead. Sandwiches spread across blocks are not found.
4. Writes summary.json and prints a table. Nothing is signed or sent; no keys are used.
"""
import argparse, json, os, subprocess, time, urllib.error, urllib.request

ACRUX = "/opt/replay/acrux/node/target/release/acrux"
WSOL = "So11111111111111111111111111111111111111112"
STABLE = {"EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "USDC", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": "USDT"}

ap = argparse.ArgumentParser()
ENV = dict(l.strip().split("=", 1) for l in open("/opt/replay/.env") if "=" in l and not l.startswith("#")) if os.path.exists("/opt/replay/.env") else {}
ap.add_argument("wallet"); ap.add_argument("--rpc", default=ENV.get("SOLANA_RPC") or "https://api.mainnet-beta.solana.com")
ap.add_argument("--sigs", type=int, default=1000); ap.add_argument("--blocks", type=int, default=40)
ap.add_argument("--out", default=None); ap.add_argument("--pace", type=float, default=0.35)
ap.add_argument("--swaps", default=None, help="reuse a swaps.json from an earlier run: skips steps 1 and 2")
A = ap.parse_args()
OUT = A.out or f"/opt/replay/checks/{A.wallet[:8]}-{time.strftime('%Y%m%d-%H%M')}"
os.makedirs(OUT, exist_ok=True)
host = A.rpc.split("://")[-1].split("/")[0].split("?")[0]          # never print a URL that may carry a key

def rpc(method, params, tries=6):
    for i in range(tries):
        try:
            req = urllib.request.Request(A.rpc, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                         headers={"Content-Type": "application/json", "User-Agent": "sandwich-checker/0.1"})
            j = json.loads(urllib.request.urlopen(req, timeout=60).read())
            if "error" in j:
                if j["error"].get("code") in (-32429, 429, -32005) and i < tries - 1: time.sleep(2 * (i + 1)); continue
                raise RuntimeError(f"{method}: {str(j['error'])[:160]}")
            return j["result"]
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503, 504) and i < tries - 1: time.sleep(2 * (i + 1)); continue
            raise RuntimeError(f"{method}: HTTP {e.code} from {host}")
        except (TimeoutError, urllib.error.URLError) as e:
            if i < tries - 1: time.sleep(2 * (i + 1)); continue
            raise RuntimeError(f"{method}: {type(e).__name__} from {host}")

# 1. signatures
sigs, before = [], None
while not A.swaps and len(sigs) < A.sigs:
    p = {"limit": min(1000, A.sigs - len(sigs))}
    if before: p["before"] = before
    page = rpc("getSignaturesForAddress", [A.wallet, p])
    if not page: break
    sigs += page; before = page[-1]["signature"]; time.sleep(A.pace)
    if len(page) < p["limit"]: break
ok = [s for s in sigs if s.get("err") is None]
print(f"{len(sigs)} transactions found, {len(ok)} succeeded", flush=True)

# 2. swaps
def deltas(tx):
    meta, msg = tx["meta"], tx["transaction"]["message"]
    keys = list(msg["accountKeys"]) + list((meta.get("loadedAddresses") or {}).get("writable") or []) + list((meta.get("loadedAddresses") or {}).get("readonly") or [])
    d = {}
    for after, lst in ((0, meta.get("preTokenBalances") or []), (1, meta.get("postTokenBalances") or [])):
        for b in lst:
            if b.get("owner") != A.wallet: continue
            m = b["mint"]; amt = int(b["uiTokenAmount"]["amount"]); dec = b["uiTokenAmount"]["decimals"]
            e = d.setdefault(m, [0, 0, dec]); e[after] += amt
    out = {m: (v[1] - v[0], v[2]) for m, v in d.items() if v[1] != v[0]}
    if keys and keys[0] == A.wallet:          # the signer's SOL, with the fee given back
        sol = meta["postBalances"][0] - meta["preBalances"][0] + meta.get("fee", 0)
        w = out.pop(WSOL, (0, 9))[0]
        if sol + w: out["SOL"] = (sol + w, 9)
    return keys[0] if keys else None, out

swaps = json.load(open(A.swaps)) if A.swaps else []
for i, s in enumerate([] if A.swaps else ok):
    try: tx = rpc("getTransaction", [s["signature"], {"encoding": "json", "maxSupportedTransactionVersion": 1, "commitment": "finalized"}])
    except RuntimeError as e: print("  skipped", s["signature"][:12], e, flush=True); continue
    time.sleep(A.pace)
    if not tx: continue
    signer, d = deltas(tx)
    base = {k: v for k, v in d.items() if k == "SOL" or k in STABLE}
    toks = {k: v for k, v in d.items() if k not in base}
    if signer != A.wallet or not base or not toks: continue
    (tm, (tq, tdec)), = list(toks.items())[:1]
    bm, (bq, bdec) = list(base.items())[0]
    if (tq > 0) == (bq > 0): continue          # both up or both down: not a swap
    swaps.append({"signature": s["signature"], "slot": s["slot"], "time": s.get("blockTime"), "side": "buy" if tq > 0 else "sell",
                  "token": tm, "tokens": tq / 10 ** tdec, "paid_asset": STABLE.get(bm, bm), "paid": -bq / 10 ** bdec})
    if (i + 1) % 50 == 0: print(f"  {i + 1} of {len(ok)} read, {len(swaps)} swaps", flush=True)
print(f"{len(swaps)} swaps signed by the wallet", flush=True)
json.dump(swaps, open(f"{OUT}/swaps.json", "w"), indent=1)

# 3. replay the blocks of the swaps, newest first
rows, done = [], {}
for sw in swaps[:A.blocks]:
    slot = sw["slot"]
    if slot not in done:
        path = f"{OUT}/replay-{slot}.json"
        t = time.time()
        for attempt in range(4):          # the public RPC refuses bursts of getBlock: wait and ask again
            r = subprocess.run([ACRUX, "replay", "--rpc", A.rpc, "--slot", str(slot), "--rows", "0", "--json", path], capture_output=True, text=True, timeout=300)
            if r.returncode == 0 or "Too many requests" not in (r.stderr + r.stdout): break
            time.sleep(15 * (attempt + 1))
        if r.returncode != 0 or not os.path.exists(path):
            r.stderr, r.stdout = (r.stderr or "").replace(A.rpc, host), (r.stdout or "").replace(A.rpc, host)          # an RPC URL can carry a key
            done[slot] = {"error": (r.stderr or r.stdout).strip().splitlines()[-1][:200] if (r.stderr or r.stdout).strip() else f"exit {r.returncode}"}
        else:
            rec = json.load(open(path)); done[slot] = {"transactions": rec["transactions"], "sandwiches": rec["sandwiches"], "seconds": round(time.time() - t, 1)}
            os.remove(path)          # keep only what the summary needs
        time.sleep(A.pace)
    b = done[slot]
    hit = next((s for s in b.get("sandwiches", []) if s["victim"] == sw["signature"]), None)
    rows.append({**sw, "block_transactions": b.get("transactions"), "block_sandwiches": len(b.get("sandwiches", [])), "error": b.get("error"),
                 "sandwiched": bool(hit), "trader": hit and hit["trader"], "repricing": hit and hit["repricing"], "front": hit and hit["front"], "back": hit and hit["back"]})
    flag = "SANDWICHED" if hit else ("error: " + b["error"] if b.get("error") else "clean")
    print(f"  slot {slot}  {sw['side']:4}  {sw['paid']:.4f} {sw['paid_asset'][:6]:6}  block {b.get('transactions', '?')} tx, {len(b.get('sandwiches', []))} sandwiches  {flag}", flush=True)

summary = {"wallet": A.wallet, "rpc_host": host, "checked_at": time.time(), "transactions": len(sigs), "swaps": len(swaps), "replayed": len(rows),
           "sandwiched": sum(r["sandwiched"] for r in rows), "errors": sum(bool(r["error"]) for r in rows), "rows": rows}
json.dump(summary, open(f"{OUT}/summary.json", "w"), indent=1)
print(json.dumps({k: v for k, v in summary.items() if k != "rows"}), flush=True)
