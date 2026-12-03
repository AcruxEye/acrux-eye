"""Site feeds from the sandwich sampler (user replay, acrux-site-sw.timer every minute). Reads /opt/replay/net/net.db read-only.

saved.json        Solana sandwich attacks for 1 h, 6 h, 12 h, 24 h and 7 days: what the sample found, and the estimate for ALL blocks
                  with a 95% range; per-day history; the newest victims for the live list. What victims lost is what Acrux's
                  ordering (no last look) would have left with them, per Acrux's replay of the same blocks.
leaderboard.json  The sandwich bots, pool types and tokens most seen in the sample.

The sampler (sample_net.py --continuous) replays one random fresh finalized Solana block every ~10 s. One attack (a bot's buy
before and sell after) can catch several victims, so ranges are computed on attacks and scaled by victims per attack.
"""
import json, math, os, sqlite3, time, urllib.request
from collections import defaultdict

OUT = "/opt/acrux-site/data"
DB = "/opt/replay/net/net.db"
CACHE = "/opt/replay/net/site-cache.json"          # slot time and SOL price, refreshed every 10 minutes
ENV = dict(l.strip().split("=", 1) for l in open("/opt/replay/.env") if "=" in l and not l.startswith("#"))
RPC = ENV.get("SOLANA_RPC") or "https://api.mainnet-beta.solana.com"
WINDOWS = (("1h", 3600), ("6h", 6 * 3600), ("12h", 12 * 3600), ("24h", 86400), ("7d", 7 * 86400))
os.umask(0o002)

def write(name, obj):
    obj["generated"] = int(time.time())
    with open(f"{OUT}/.{name}.tmp", "w") as f: json.dump(obj, f, separators=(",", ":"))
    os.replace(f"{OUT}/.{name}.tmp", f"{OUT}/{name}")

def poisson95(k):
    lo = 0.0 if k == 0 else k * (1 - 1 / (9 * k) - 1.96 / (3 * math.sqrt(k))) ** 3
    hi = (k + 1) * (1 - 1 / (9 * (k + 1)) + 1.96 / (3 * math.sqrt(k + 1))) ** 3
    return lo, hi

def cached():
    try: c = json.load(open(CACHE))
    except Exception: c = {}
    if time.time() - c.get("ts", 0) < 600: return c
    try:
        req = urllib.request.Request(RPC, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getRecentPerformanceSamples", "params": [60]}).encode(),
                                     headers={"Content-Type": "application/json"})
        s = [x for x in json.loads(urllib.request.urlopen(req, timeout=20).read())["result"] if x["numSlots"]]
        c["slot_s"] = sum(x["samplePeriodSecs"] for x in s) / sum(x["numSlots"] for x in s)
    except Exception: c.setdefault("slot_s", 0.215)
    try:
        u = "https://api.coingecko.com/api/v3/simple/price?ids=solana&vs_currencies=usd"
        c["usd"] = float(json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "acrux-monitor"}), timeout=15).read())["solana"]["usd"])
    except Exception: pass
    c["ts"] = time.time()
    try:
        with open(CACHE + ".tmp", "w") as f: json.dump(c, f)
        os.replace(CACHE + ".tmp", CACHE)
    except OSError: pass
    return c

def window(db, secs, slot_s, usd, first):
    # sampling began at `first`: a window older than that is only partly covered, and the estimate covers only that part
    now = time.time(); since = now - secs; covered = min(secs, now - first) if first else 0
    ok, sk = db.execute("select coalesce(sum(ok),0), coalesce(sum(skipped),0) from blocks where ts > ?", (since,)).fetchone()
    victims, attacks, lost, unpriced = db.execute("""select count(*), count(distinct s.front||s.back), coalesce(sum(s.loss_sol),0), coalesce(sum(s.loss_sol is null),0)
        from sandwiches s join blocks b on b.slot=s.slot where b.ts > ?""", (since,)).fetchone()
    w = {"covered_hours": round(covered / 3600, 2), "complete": covered >= 0.98 * secs, "blocks_sampled": ok, "attacks_found": attacks, "victims_found": victims, "sol_lost_found": round(lost, 6), "unpriced": unpriced}
    if ok:
        blocks = covered / slot_s * ok / (ok + sk); f = blocks / ok; lo, hi = poisson95(attacks); vpa = victims / attacks if attacks else 1
        w["estimate"] = {"blocks": round(blocks), "attacks": round(attacks * f), "attacks_low": round(lo * f), "attacks_high": round(hi * f),
                         "victims": round(victims * f), "victims_low": round(lo * vpa * f), "victims_high": round(hi * vpa * f),
                         "sol_lost": round(lost * f, 2),
                         "sol_lost_low": round(lost * f * lo / attacks, 2) if attacks else 0.0,
                         "sol_lost_high": round(lost * f * hi / attacks, 2) if attacks else None,
                         "usd_lost": round(lost * f * usd) if usd else None,
                         "share_of_blocks_sampled_pct": round(ok / blocks * 100, 2)}
    return w

def main():
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=30)
    c = cached(); slot_s, usd = c.get("slot_s", 0.215), c.get("usd")
    first = db.execute("select min(ts) from blocks").fetchone()[0]
    wins = {name: window(db, secs, slot_s, usd, first) for name, secs in WINDOWS}
    days = [{"date": d, "blocks": n, "sandwiches": v, "sol_lost_found": round(l or 0, 6)} for d, n, v, l in db.execute(
        """select date(b.ts,'unixepoch') d, sum(b.ok), sum(b.sandwiches),
                  (select sum(s.loss_sol) from sandwiches s join blocks b2 on b2.slot=s.slot where date(b2.ts,'unixepoch')=date(b.ts,'unixepoch'))
           from blocks b group by d order by d""")][-30:]
    tot = db.execute("select coalesce(sum(ok),0), min(ts) from blocks").fetchone()
    stot = db.execute("select count(*), coalesce(sum(loss_sol),0), count(distinct front||back) from sandwiches").fetchone()
    victims = []
    for r in db.execute("""select s.victim, s.slot, coalesce(s.block_time, b.ts), s.victim_pos, s.front_pos, s.back_pos, s.trader, s.bought, s.paid, s.take_sol, s.loss_sol, s.pool,
                                  s.front||s.back from sandwiches s join blocks b on b.slot=s.slot order by coalesce(s.block_time, b.ts) desc limit 30"""):
        victims.append({"victim_tx": r[0], "slot": r[1], "time": int(r[2]), "positions": [r[4], r[3], r[5]], "bot": r[6], "token": r[7],
                        "paid_with": r[8], "bot_take_sol": r[9], "victim_lost_sol": r[10], "pool": r[11], "attack": r[12][:16],
                        "solscan": f"https://solscan.io/tx/{r[0]}"})
    write("saved.json", {
        "windows": wins, "last_24h": {"blocks_sampled": wins["24h"]["blocks_sampled"], "attacks_sampled": wins["24h"]["attacks_found"],
                                      "sandwiches_sampled": wins["24h"]["victims_found"], "sol_lost_sampled": wins["24h"]["sol_lost_found"],
                                      "estimate_all_blocks": wins["24h"].get("estimate")},
        "all_time_sampled": {"blocks": tot[0], "attacks": stot[2], "victims": stot[0], "sol_lost": round(stot[1], 6), "since": int(tot[1]) if tot[1] else None},
        "by_day": days, "latest_victims": victims, "usd_per_sol": usd, "slot_seconds": round(slot_s, 4),
        "method": "One random fresh Solana block is replayed every ~10 seconds with Acrux's own replay tool, which finds sandwiches "
                  "(a bot's buy right before a victim's trade and its sell right after, in one block) and reprices the victim's trade as "
                  "Acrux's ordering would have run it. Victim's loss: the SOL they overpaid, or the extra SOL they would have received. "
                  "Each window's estimate scales the sample to all blocks Solana produced in that window (or, for a window longer than "
                  "the sampling has run, in the part it covers); the range is a 95% interval on the "
                  "number of attacks, scaled by victims per attack, so short windows have wide ranges. Only classic one-block sandwiches are "
                  "counted. Acrux's protection is a model on Solana's blocks; the live Acrux chain has too little traffic to test it."})
    bots = defaultdict(lambda: {"attacks": set(), "sandwiches": 0, "victims_lost_sol": 0.0, "last_seen": 0, "pools": set(), "_take": {}})
    pools = defaultdict(lambda: {"sandwiches": 0, "victims_lost_sol": 0.0}); tokens = defaultdict(int)
    for trader, take, lost, bt, pool, bought, fb in db.execute("select trader, take_sol, loss_sol, block_time, pool, bought, front||back from sandwiches"):
        b = bots[trader]; b["attacks"].add(fb); b["sandwiches"] += 1; b["victims_lost_sol"] += lost or 0
        b["_take"][fb] = max(b["_take"].get(fb, 0), take or 0); b["last_seen"] = max(b["last_seen"], bt or 0); b["pools"].add(pool)
        pools[pool]["sandwiches"] += 1; pools[pool]["victims_lost_sol"] += lost or 0
        if bought and bought != "SOL": tokens[bought] += 1
    for d in bots.values(): d["attacks"] = len(d["attacks"]); d["bot_take_sol"] = round(sum(d.pop("_take").values()), 6); d["pools"] = sorted(map(str, d["pools"]))
    top = sorted(bots.items(), key=lambda x: (-x[1]["victims_lost_sol"], -x[1]["sandwiches"]))[:20]
    write("leaderboard.json", {
        "sample": {"blocks": tot[0], "attacks": stot[2], "victims": stot[0], "since": int(tot[1]) if tot[1] else None},
        "bots": [{"address": a, **{k: (round(v, 6) if isinstance(v, float) else v) for k, v in d.items()}} for a, d in top],
        "pool_types": [{"pool": p, "sandwiches": d["sandwiches"], "victims_lost_sol": round(d["victims_lost_sol"], 6)} for p, d in sorted(pools.items(), key=lambda x: -x[1]["sandwiches"])],
        "tokens": [{"mint": m, "sandwiches": n} for m, n in sorted(tokens.items(), key=lambda x: -x[1])[:20]],
        "method": "From the same continuous sample of Solana blocks. A small sample ranks only the most active bots reliably."})

if __name__ == "__main__":
    main()
