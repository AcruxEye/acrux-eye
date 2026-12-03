"""Chain comparison collector for the site's table. Runs as user monitor every 15 minutes (acrux-chains.timer).

Per chain and run, table chain_obs:
  ms          block/slot time. SVM: getRecentPerformanceSamples (median of 5 one-minute windows). EVM: average over
              the last 1,000 blocks from timestamps. Aptos: last 1,000 blocks. Sui: last 1,000 checkpoints.
  tps         real use, transactions per second. SVM: non-vote only. EVM: transactions in 40 sampled blocks of the
              last 1,000 (includes system transactions, e.g. one deposit tx per OP-stack block). Aptos: user
              transactions (ledger versions minus 2 system tx per block). Sui: from checkpoint totals.
  finality_s  how far the finalized head trails the newest head, in seconds. SVM: (processed - finalized) slots x
              slot time. EVM: latest minus "finalized" block timestamp (for L2s that means settled on Ethereum).
              Aptos and Sui: final when committed (BFT), recorded as NULL with method note.
  head        newest slot / block / checkpoint number: a head that does not move between runs is a halt.
  producers   SVM: validators with stake; n33 = fewest validators holding over a third of stake (enough to halt);
              top = largest validator's share. Others: a fixed note (who orders transactions), not measured.
Each chain's own public RPC; Fogo via FOGO_RPC in /opt/acrux-monitor/.env (key never printed).
`python3 chains.py --report` prints the latest row per chain and halts seen in the last 7 days.
"""
import json, os, sqlite3, statistics, sys, time, urllib.request

DB = "/opt/acrux-monitor/monitor.db"
ENVF = "/opt/acrux-monitor/.env"
ENV = dict(l.strip().split("=", 1) for l in open(ENVF) if "=" in l and not l.startswith("#")) if os.path.exists(ENVF) else {}
SEQ1 = "one sequencer (single operator orders transactions)"
VAL = "validator set (count not measured)"
CHAINS = [  # name, kind, url, note on who orders transactions (non-SVM)
    ("acrux", "svm", "https://rpc.acrux.computer", None),
    ("fogo", "svm", ENV.get("FOGO_RPC"), None),
    ("solana", "svm", "https://api.mainnet-beta.solana.com", None),
    ("aptos", "aptos", "https://fullnode.mainnet.aptoslabs.com/v1", VAL),
    ("sui", "sui", "https://graphql.mainnet.sui.io/graphql", VAL),
    ("base", "evm", "https://mainnet.base.org", SEQ1),
    ("megaeth", "evm", "https://mainnet.megaeth.com/rpc", SEQ1),
    ("unichain", "evm", "https://mainnet.unichain.org", SEQ1),
    ("arbitrum", "evm", "https://arb1.arbitrum.io/rpc", SEQ1),
    ("optimism", "evm", "https://mainnet.optimism.io", SEQ1),
    ("monad", "evm", "https://rpc.monad.xyz", VAL),
    ("sei", "evm", "https://evm-rpc.sei-apis.com", VAL),
    ("bnb", "evm", "https://bsc-dataseed.bnbchain.org", VAL),
    ("hyperevm", "evm", "https://rpc.hyperliquid.xyz/evm", VAL),
    ("avalanche", "evm", "https://api.avax.network/ext/bc/C/rpc", VAL),
    ("polygon", "evm", "https://polygon-bor-rpc.publicnode.com", VAL),
    ("sonic", "evm", "https://rpc.soniclabs.com", VAL),
    ("ethereum", "evm", "https://ethereum-rpc.publicnode.com", VAL),
]
SPAN = 1000

def host(u): return u.split("://")[-1].split("/")[0].split("?")[0]

def post(u, body):
    req = urllib.request.Request(u, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "User-Agent": "acrux-monitor"})
    return json.loads(urllib.request.urlopen(req, timeout=20).read())

def call(u, m, p):
    try:
        j = post(u, {"jsonrpc": "2.0", "id": 1, "method": m, "params": p})
    except Exception:
        time.sleep(2); j = post(u, {"jsonrpc": "2.0", "id": 1, "method": m, "params": p})     # one retry: 503s and timeouts are usually brief
    if "error" in j: raise RuntimeError(str(j["error"])[:80])
    return j["result"]

def svm(u):
    r = {}
    s = [x for x in call(u, "getRecentPerformanceSamples", [5]) if x.get("numSlots")]
    if s:
        r["ms"] = statistics.median(x["samplePeriodSecs"] * 1000 / x["numSlots"] for x in s)
        nv = [x["numNonVoteTransactions"] / x["samplePeriodSecs"] for x in s if "numNonVoteTransactions" in x]
        r["tps"] = statistics.median(nv) if nv else None; r["method"] = "perf-samples"
    else:
        a = call(u, "getSlot", [{"commitment": "processed"}]); t = time.time(); time.sleep(10)
        r["ms"] = (time.time() - t) * 1000 / (call(u, "getSlot", [{"commitment": "processed"}]) - a); r["method"] = "slot-delta-10s"
    p = call(u, "getSlot", [{"commitment": "processed"}]); f = call(u, "getSlot", [{"commitment": "finalized"}])
    r["head"] = p; r["finality_s"] = max(p - f, 0) * r["ms"] / 1000
    v = call(u, "getVoteAccounts", [])
    st = sorted((x["activatedStake"] for x in v["current"] + v["delinquent"] if x["activatedStake"] > 0), reverse=True)
    tot = sum(st); acc = 0; n33 = 0
    for x in st:
        acc += x; n33 += 1
        if acc > tot / 3: break
    r["producers"] = len(st); r["n33"] = n33; r["top"] = st[0] / tot if tot else None
    r["note"] = f"{len(v['current'])} voting, {len(v['delinquent'])} delinquent"
    return r

def evm(u):
    n = int(call(u, "eth_blockNumber", []), 16) - 2        # 2 back: another backend behind the same RPC may not have the newest block yet
    blk = lambda k: call(u, "eth_getBlockByNumber", [k if isinstance(k, str) else hex(k), False])
    t1, t0 = int(blk(n)["timestamp"], 16), int(blk(n - SPAN)["timestamp"], 16)
    r = {"head": n, "ms": (t1 - t0) * 1000 / SPAN, "method": f"timestamps-{SPAN}"}
    raw = [call(u, "eth_getBlockTransactionCountByNumber", [hex(n - i * (SPAN // 40))]) for i in range(40)]
    cnt = [int(x, 16) for x in raw if x]
    r["tps"] = statistics.mean(cnt) / (r["ms"] / 1000) if r["ms"] and cnt else None
    try:
        f = blk("finalized")
        r["finality_s"] = max(t1 - int(f["timestamp"], 16), 0) if f else None
    except Exception: r["finality_s"] = None
    return r

def aptos(u):
    g = lambda p: json.loads(urllib.request.urlopen(urllib.request.Request(u + p, headers={"User-Agent": "acrux-monitor"}), timeout=20).read())
    info = g(""); h = int(info["block_height"])
    b1, b0 = g(f"/blocks/by_height/{h}"), g(f"/blocks/by_height/{h - SPAN}")
    dt = (int(b1["block_timestamp"]) - int(b0["block_timestamp"])) / 1e6
    tx = int(b1["last_version"]) - int(b0["last_version"]) - 2 * SPAN
    return {"head": h, "ms": dt * 1000 / SPAN, "tps": max(tx, 0) / dt, "finality_s": None, "method": f"blocks-{SPAN}; BFT, final on commit"}

def sui(u):
    q = lambda s: post(u, {"query": s})
    cur = q("{ checkpoint { sequenceNumber timestamp networkTotalTransactions } }")["data"]["checkpoint"]
    n = int(cur["sequenceNumber"])
    old = None
    for form in (f"checkpoint(sequenceNumber: {n - SPAN})", f'checkpoint(id: {{sequenceNumber: {n - SPAN}}})'):
        try:
            old = q("{ %s { timestamp networkTotalTransactions } }" % form)["data"]["checkpoint"]
            if old: break
        except Exception: pass
    if not old: raise RuntimeError("old checkpoint not readable")
    ts = lambda c: time.mktime(time.strptime(c["timestamp"][:19], "%Y-%m-%dT%H:%M:%S")) + float("0." + (c["timestamp"][20:].rstrip("Z") or "0"))
    dt = ts(cur) - ts(old)
    return {"head": n, "ms": dt * 1000 / SPAN, "tps": (int(cur["networkTotalTransactions"]) - int(old["networkTotalTransactions"])) / dt,
            "finality_s": None, "method": f"checkpoints-{SPAN}; BFT, final on commit"}

COLS = ("ts", "chain", "ms", "tps", "finality_s", "head", "producers", "n33", "top", "note", "method", "err")

def report():
    db = sqlite3.connect(DB)
    since = int(time.time()) - 7 * 86400
    print(f"{'chain':10} {'ms/block':>9} {'tx/s':>8} {'final s':>8} {'producers':>9} {'n33':>4}  halts 7d")
    for (c,) in db.execute("select distinct chain from chain_obs"):
        r = db.execute("select ms, tps, finality_s, producers, n33, err from chain_obs where chain=? order by ts desc limit 1", (c,)).fetchone()
        heads = [h for (h,) in db.execute("select head from chain_obs where chain=? and ts>? and head is not null order by ts", (c, since))]
        halts = sum(1 for a, b in zip(heads, heads[1:]) if b <= a)
        f = lambda x, d=0: "-" if x is None else f"{x:,.{d}f}"
        print(f"{c:10} {f(r[0], 1):>9} {f(r[1]):>8} {f(r[2], 1):>8} {f(r[3]):>9} {f(r[4]):>4}  {halts}/{max(len(heads) - 1, 0)}" + (f"  ERR {r[5]}" if r[5] else ""))

def main():
    db = sqlite3.connect(DB, timeout=30)
    db.execute("create table if not exists chain_obs(ts integer, chain text, ms real, tps real, finality_s real, head integer, producers integer, n33 integer, top real, note text, method text, err text)")
    now = int(time.time())
    for name, kind, u, note in CHAINS:
        row = dict(ts=now, chain=name, note=note)
        if not u: row["err"] = "no rpc configured"
        else:
            try:
                row.update({"svm": svm, "evm": evm, "aptos": aptos, "sui": sui}[kind](u))
                if note and not row.get("note"): row["note"] = note
            except Exception as e:
                row["err"] = str(e).replace(u, host(u))[:100]
        for k in ("ms", "tps", "finality_s", "top"):
            if row.get(k) is not None: row[k] = round(row[k], 3)
        db.execute(f"insert into chain_obs({','.join(COLS)}) values({','.join('?' * len(COLS))})", tuple(row.get(c) for c in COLS))
        db.commit()
    report()

if __name__ == "__main__":
    report() if "--report" in sys.argv else main()
