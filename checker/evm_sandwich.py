"""Sandwich sampler for Ethereum (BNB Chain was dropped 1 Dec 2026: no tight sandwiches found) (user replay, acrux-evm-sandwich.service, runs continuously).

Every few seconds one random recent block on each chain is read (all receipts) and searched for classic one-block sandwiches on
Uniswap/PancakeSwap v2- and v3-style pools: a bot swaps into a pool, someone else swaps the same way in the same pool later in
the block, and the same bot swaps back out after them. What the bot made (in WETH/WBNB or a dollar stablecoin) is counted as
what traders lost; the traders' real loss is somewhat higher (extra price impact and pool fees), so this is a floor.
Only tight sandwiches count (at most 2 unrelated transactions between the bot's two trades). Uniswap v4 and
aggregator-internal pools are not decoded yet, which also makes the counts a floor.

Tables in /opt/replay/net/evm.db: blocks(chain, number, ts, txs, ok), sandwiches(chain, number, ts, front, victim, back, pool,
token_in, profit_tokens, profit_usd), pools(chain, pool, token0, token1). `--report` prints the last 24 hours.
"""
import json, os, random, sqlite3, sys, time, urllib.request

CHAINS = {
    "ethereum": {"rpc": "https://ethereum-rpc.publicnode.com", "every": 15, "gecko": "ethereum",
                 "known": {"0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2": ("native", 18), "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48": ("usd", 6),
                           "0xdac17f958d2ee523a2206206994597c13d831ec7": ("usd", 6), "0x6b175474e89094c44da98b954eedeac495271d0f": ("usd", 18)}},
}
V2 = "0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822"
V3 = {"0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67",   # Uniswap v3
      "0x19b47279256b2a23a1665c810c8d55a1758940ee09377d4f8d26497a3577dc83"}   # PancakeSwap v3
DB = "/opt/replay/net/evm.db"
os.umask(0o002)
db = sqlite3.connect(DB, timeout=30)
db.executescript("""pragma journal_mode=wal;
create table if not exists blocks(chain text, number integer, ts integer, txs integer, ok integer, primary key(chain, number));
create table if not exists sandwiches(chain text, number integer, ts integer, front text, victim text, back text, pool text,
  token_in text, profit_tokens real, profit_usd real, primary key(chain, victim));
create table if not exists pools(chain text, pool text, token0 text, token1 text, primary key(chain, pool));""")
PRICE = {"ts": 0}

def rpc(chain, method, params):
    url = CHAINS[chain]["rpc"]
    for i in range(3):
        try:
            r = json.loads(urllib.request.urlopen(urllib.request.Request(url, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                "params": params}).encode(), headers={"Content-Type": "application/json", "User-Agent": "acrux-monitor"}), timeout=30).read(60_000_000))
            if "error" in r: raise RuntimeError(str(r["error"])[:120])
            return r["result"]
        except Exception as e:
            if i == 2: raise
            time.sleep(2 + 3 * i)

def prices():
    if time.time() - PRICE["ts"] > 600:
        try:
            ids = ",".join(c["gecko"] for c in CHAINS.values())
            g = json.loads(urllib.request.urlopen(urllib.request.Request(f"https://api.coingecko.com/api/v3/simple/price?vs_currencies=usd&ids={ids}",
                           headers={"User-Agent": "acrux-monitor"}), timeout=15).read())
            for name, c in CHAINS.items(): PRICE[name] = g[c["gecko"]]["usd"]
            PRICE["ts"] = time.time()
        except Exception: pass
    return PRICE

def tokens(chain, pool):
    r = db.execute("select token0, token1 from pools where chain=? and pool=?", (chain, pool)).fetchone()
    if r: return r
    try:
        t0 = "0x" + rpc(chain, "eth_call", [{"to": pool, "data": "0x0dfe1681"}, "latest"])[-40:]
        t1 = "0x" + rpc(chain, "eth_call", [{"to": pool, "data": "0xd21220a7"}, "latest"])[-40:]
    except Exception:
        t0 = t1 = ""
    db.execute("insert or replace into pools values(?,?,?,?)", (chain, pool, t0, t1))
    return t0, t1

def s256(word):
    v = int(word, 16); return v - (1 << 256) if v >> 255 else v

def swaps(receipts):
    """Per pool: list of (tx index, tx hash, from, to, amount0 into pool, amount1 into pool), in block order."""
    out = {}
    for rc in receipts:
        if rc.get("status") != "0x1": continue
        ti = int(rc["transactionIndex"], 16)
        for lg in rc.get("logs") or []:
            t = lg["topics"][0] if lg.get("topics") else None
            d = lg.get("data", "0x")[2:]
            if t == V2 and len(d) >= 256:
                a0in, a1in, a0out, a1out = (int(d[i:i + 64], 16) for i in range(0, 256, 64))
                a0, a1 = a0in - a0out, a1in - a1out
            elif t in V3 and len(d) >= 128:
                a0, a1 = s256(d[:64]), s256(d[64:128])
            else:
                continue
            if (a0 > 0) == (a1 > 0): continue
            out.setdefault(lg["address"].lower(), []).append((ti, rc["transactionHash"], (rc.get("from") or "").lower(), (rc.get("to") or "").lower(), a0, a1))
    return out

def find(chain, number, ts, receipts):
    known = CHAINS[chain]["known"]; p = prices(); found = []
    uses = {}
    for rc in receipts: uses[(rc.get("to") or "").lower()] = uses.get((rc.get("to") or "").lower(), 0) + 1
    for pool, sw in swaps(receipts).items():
        if len(sw) < 3: continue
        for i, f in enumerate(sw):
            d = f[4] > 0                                                  # True: token0 goes into the pool
            for k in range(i + 2, len(sw)):
                b = sw[k]
                if b[0] == f[0] or (b[4] > 0) == d: continue
                by_sender = b[2] == f[2]
                # a shared contract counts only if it is the bot's own: called by no other transaction in the block
                if not (by_sender or (b[3] == f[3] and b[3] and uses.get(b[3], 0) <= 2)): continue
                victims = [v for v in sw[i + 1:k] if v[0] not in (f[0], b[0]) and (v[4] > 0) == d and v[2] != f[2]
                           and (by_sender or v[3] != f[3])]
                if not victims: break
                # a real sandwich is tight: front, victim(s), back next to each other (at most 2 unrelated transactions in between)
                if b[0] - f[0] - 1 - len({v[0] for v in victims}) > 2: break
                t0, t1 = tokens(chain, pool)
                tin = t0 if d else t1
                paid, got = (f[4], -b[4]) if d else (f[5], -b[5])            # bot pays token_in at the front, gets it back at the back
                kind = known.get(tin)
                if not kind: break
                profit = (got - paid) / 10 ** kind[1]
                if profit <= 0: break
                usd = profit * (p.get(chain) or 0) if kind[0] == "native" else profit
                for v in victims:
                    found.append((chain, number, ts, f[1], v[1], b[1], pool, tin, profit / len(victims), usd / len(victims)))
                break
    return found

def sample(chain):
    head = int(rpc(chain, "eth_blockNumber", []), 16)
    number = head - random.randint(3, 60)
    blk = rpc(chain, "eth_getBlockByNumber", [hex(number), False])
    receipts = rpc(chain, "eth_getBlockReceipts", [hex(number)])
    ts = int(blk["timestamp"], 16)
    found = find(chain, number, ts, receipts)
    db.execute("insert or replace into blocks values(?,?,?,?,1)", (chain, number, ts, len(receipts)))
    db.executemany("insert or replace into sandwiches values(?,?,?,?,?,?,?,?,?,?)", found)
    db.commit()
    return len(found)

def report():
    for chain in CHAINS:
        n, = db.execute("select count(*) from blocks where chain=? and ts > strftime('%s','now')-86400", (chain,)).fetchone()
        v, a, usd = db.execute("""select count(*), count(distinct front||back), coalesce(sum(profit_usd),0) from sandwiches
                                  where chain=? and ts > strftime('%s','now')-86400""", (chain,)).fetchone()
        print(f"{chain}: {n} blocks sampled, {a} attacks, {v} victims, ${usd:,.2f} taken (sample)")

if __name__ == "__main__":
    if "--report" in sys.argv: report(); sys.exit()
    if "--once" in sys.argv:
        for c in CHAINS:
            for _ in range(int(os.environ.get("N", "5"))): print(c, sample(c))
        report(); sys.exit()
    due = {c: 0 for c in CHAINS}; t_log = time.time(); stats = {c: [0, 0, 0] for c in CHAINS}
    print(time.strftime("%d %H:%M"), "evm sandwich sampling:", {c: CHAINS[c]["every"] for c in CHAINS}, flush=True)
    while True:
        for c in CHAINS:
            if time.time() < due[c]: continue
            due[c] = time.time() + CHAINS[c]["every"]
            try: stats[c][1] += sample(c); stats[c][0] += 1
            except Exception as e: stats[c][2] += 1; print(c, "error:", str(e)[:120], flush=True)
        if time.time() - t_log > 3600:
            print(time.strftime("%d %H:%M"), "last hour (blocks, victims, errors):", stats, flush=True)
            stats = {c: [0, 0, 0] for c in CHAINS}; t_log = time.time()
        time.sleep(1)
