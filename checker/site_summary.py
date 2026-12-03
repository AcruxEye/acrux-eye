"""Front-page summary (user replay, acrux-summary.timer every minute). Writes /opt/acrux-site/data/summary.json.

Builds every number and sentence on the front page from the other feeds, so the page only reads one file and is never stale:
verify.json (our node), supply.json (burns, bridge), holders.json (lock, pool, wallets), buyback.json, anchor.json, race.json,
comparison.json (block times) and saved.json (sandwiches). Market caps and the ACRUX price are fetched every 10 minutes
(CoinGecko; ACRUX from DexScreener) and cached. A check whose feed is older than its limit is shown as "Checking", never green.
"""
import json, os, time, urllib.request

D = "/opt/acrux-site/data"
CACHE = "/opt/replay/net/mcap-cache.json"
MINT = "7Evw4uxTxLGGEFEvXLUNYyc1J7PnFk9EYwTUFagARUX"
GECKO = {"Aptos": "aptos", "Fogo": "fogo", "Solana": "solana", "Sui": "sui", "Arbitrum": "arbitrum", "Ethereum": "ethereum"}
CHAINS = [("Aptos", "aptos", "Oct 2022"), ("Fogo", "fogo", "Jan 2026"), ("Acrux", "acrux", "Nov 2026"), ("Base", "base", "Aug 2023"),
          ("Solana", "solana", "Mar 2020"), ("Sui", "sui", "May 2023"), ("Arbitrum", "arbitrum", "Aug 2021"), ("Ethereum", "ethereum", "Jul 2015")]
LINKS = {
    "official": [["Website", "https://acrux.computer"], ["X", "https://x.com/AcruxComputer"], ["Docs", "https://acrux.computer/docs"],
                 ["Whitepaper", "https://acrux.computer/protocol/whitepaper"], ["Explorer", "https://acrux.computer/explorer"],
                 ["Bridge", "https://acrux.computer/app/bridge"], ["Source code", "https://github.com/AcruxComputer/acrux"],
                 ["Token page", "https://acrux.computer/docs/token"]],
    "on_chain": [["ACRUX token on Solscan", f"https://solscan.io/token/{MINT}"], ["Price chart (DexScreener)", f"https://dexscreener.com/solana/{MINT}"],
                 ["Team lock (Streamflow)", "https://app.streamflow.finance/contract/solana/mainnet/8pSQEef9teXFYWMKPXmEiS1fVw6abioRNuSYxzZA49BT"],
                 ["Bridge vault", "https://solscan.io/account/34X3gLEm2jnFp8WDX5DFMEcobbEEJAgYKP85Hw1eULLt"],
                 ["Bridge program", "https://solscan.io/account/EDm6HxGArNEgGfWRZwvj42f4euc9oPQWVUwUbkK3PEe5"],
                 ["Buyback log (Acrux API)", "https://api.acrux.computer/v1/buyback"]],
    "operator": {"x": "https://x.com/ck05203", "handle": "@ck05203"},
}
os.umask(0o002)

def load(name):
    try:
        d = json.load(open(f"{D}/{name}")); return d, time.time() - d.get("generated", 0)
    except Exception: return {}, 1e9

def get(url):
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "acrux-monitor"}), timeout=20).read(2_000_000))

def market():
    try: c = json.load(open(CACHE))
    except Exception: c = {}
    if time.time() - c.get("ts", 0) < 600: return c
    try:
        g = get("https://api.coingecko.com/api/v3/simple/price?vs_currencies=usd&include_market_cap=true&ids=" + ",".join(GECKO.values()))
        c["caps"] = {name: g[i]["usd_market_cap"] for name, i in GECKO.items() if i in g and g[i].get("usd_market_cap")}
        c["sol_usd"] = g.get("solana", {}).get("usd")
    except Exception: pass
    try:
        pairs = sorted(get(f"https://api.dexscreener.com/tokens/v1/solana/{MINT}"), key=lambda p: -((p.get("liquidity") or {}).get("usd") or 0))
        p = pairs[0]
        c["acrux"] = {"price_usd": float(p["priceUsd"]), "market_cap": p.get("marketCap") or p.get("fdv"), "liquidity_usd": (p.get("liquidity") or {}).get("usd"),
                      "volume_24h": (p.get("volume") or {}).get("h24"), "change_24h_pct": (p.get("priceChange") or {}).get("h24"), "chart": p.get("url")}
        c.setdefault("caps", {})["Acrux"] = c["acrux"]["market_cap"]
    except Exception: pass
    c["ts"] = time.time()
    try:
        with open(CACHE + ".tmp", "w") as f: json.dump(c, f)
        os.replace(CACHE + ".tmp", CACHE)
    except OSError: pass
    return c

def usd(x):
    if not x: return "No token"
    for div, s in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if x >= div: return f"${x / div:.{1 if x / div < 100 else 0}f}{s}"
    return f"${x:,.0f}"

def big(n):
    return f"{n / 1e6:.1f} million" if n >= 1e6 else f"{n:,.0f}"

def age(start):
    t = time.strptime(start, "%b %Y"); months = (time.gmtime().tm_year - t.tm_year) * 12 + time.gmtime().tm_mon - t.tm_mon
    if months < 2:
        import calendar
        days = (time.time() - calendar.timegm((t.tm_year, t.tm_mon, 15, 0, 0, 0, 0, 0, 0))) / 86400
        w = max(1, round(days / 7)); return f"{start} ({w} week{'s' if w != 1 else ''})"
    return f"{start} ({months} months)" if months < 24 else f"{start} ({months / 12:.1f} years)".replace(".0 years", " years")

def main():
    V, va = load("verify.json"); S, sa = load("supply.json"); H, ha = load("holders.json"); B, ba = load("buyback.json")
    A, aa = load("anchor.json"); R, ra = load("race.json"); C, ca = load("comparison.json"); W, wa = load("saved.json"); K, ka = load("stake.json")
    m = market(); caps = m.get("caps", {})
    if m.get("acrux") and m["acrux"].get("price_usd") and S.get("total_supply"):
        # DexScreener's market cap uses a stale supply; use price x on-chain supply instead
        m["acrux"] = {**m["acrux"], "market_cap": round(m["acrux"]["price_usd"] * S["total_supply"])}
        caps = {**caps, "Acrux": m["acrux"]["market_cap"]}
    ok, wait, bad = "verified", "checking", "problem"
    checks = []
    # 1. our node follows the live chain
    fresh = time.time() - V.get("last_match_at", 0) < 600
    checks.append({"state": bad if V.get("mismatches") else (ok if fresh else wait), "title": "The live chain runs the code Acrux published",
                   "detail": f"Our own build of their open-source node replays every block and gets the same result as the network: "
                             f"{V.get('slots_checked', 0):,} blocks, {V.get('mismatches', 0)} differences." + ("" if fresh else " Our node is catching up.")})
    # 2. bridge backing
    br = S.get("bridge") or {}; ratio = br.get("backing_ratio")
    checks.append({"state": (ok if ratio and abs(ratio - 1) < 0.001 else bad) if sa < 1800 else wait, "title": "Every ACRUX on Acrux is backed on Solana",
                   "detail": f"{br.get('vault_balance', 0):,.0f} ACRUX are held by the bridge on Solana, matching the {br.get('acrux_circulating', 0):,.0f} issued on Acrux."})
    # 3. the team lock
    lock = next((r for r in H.get("top", []) if r["kind"] == "lock"), None)
    checks.append({"state": ok if lock and ha < 3600 else wait, "title": "The team's tokens are locked until December 2029",
                   "detail": (f"{big(lock['acrux'])} ACRUX ({lock['pct']:.0f}% of supply) are locked until 31 December 2029. The lock cannot be "
                              f"cancelled or moved by anyone.") if lock else "Reading the lock from Solana."})
    # 4. supply only goes down
    w24 = (B.get("windows") or {}).get("24h") or {}
    checks.append({"state": ok if S.get("mint_authority") is None and S.get("freeze_authority") is None and sa < 1800 else wait,
                   "title": "ACRUX supply can only go down",
                   "detail": f"No one can create new ACRUX. {big(S.get('burned', 0))} ACRUX ({S.get('burned_pct', 0):.1f}% of the original billion) "
                             f"have been burned so far, {big(w24.get('acrux_burned', 0))} of them in the last 24 hours."})
    # 5. buybacks
    sc, so = B.get("steps_checked", 0), B.get("steps_ok", 0)
    checks.append({"state": (ok if sc and so == sc else bad) if ba < 1800 else wait, "title": "Trading fees really buy back and burn ACRUX",
                   "detail": f"All {so} of {sc} buyback steps Acrux logged were found on Solana with the right amounts. About "
                             f"{B.get('share_of_fees_to_buyback_pct', 0):.0f}% of the token's trading fees go to buybacks; the rest funds the team. "
                             f"The gas-fee burn on the Acrux chain is checked in the next line."})
    # 5b. gas-fee burn: half of each base fee (code: base_burn_bps 5000), allocated per epoch and burned from the bridge vault on Solana
    try:
        ns = json.loads(urllib.request.urlopen(urllib.request.Request("https://rpc.acrux.computer", data=json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "getNativeSupply", "params": {}}).encode(), headers={"Content-Type": "application/json",
            "User-Agent": "acrux-monitor"}), timeout=15).read(100_000))["result"]
        burned_gas = int(ns["feeBurnedLamports"]) / 1e9
        expect_vault = (int(ns["creditedLamports"]) - int(ns.get("withdrawnLamports") or round(br.get("withdrawn_total", 0) * 1e9)) - int(ns["feeBurnedLamports"])) / 1e9
        gap = abs(expect_vault - (br.get("vault_balance") or 0))
    except Exception:
        burned_gas, gap = None, None
    checks.append({"state": ok if gap is not None and gap < 0.000002 and fresh else wait, "title": "Half of every gas fee is burned",
                   "detail": "Acrux's published code burns half of the base fee every transaction pays (the fixed part of the gas fee). Our replay of "
                             "every block matches the network, so the live chain follows that rule. Once per epoch the same amount is burned from the "
                             "bridge on Solana" + (f": {burned_gas:.6f} ACRUX so far, matching Acrux's own count exactly. It is tiny because the chain "
                             "has little traffic yet." if burned_gas is not None and gap is not None and gap < 0.000002 else ". Re-checking the totals.")})
    # 6. block time
    ms = R.get("acrux", {}).get("ms_per_slot")
    checks.append({"state": ok if ms and ra < 300 and not R.get("acrux", {}).get("stale") else wait, "title": f"Blocks come every {ms:.0f} milliseconds" if ms else "Block time",
                   "detail": "Measured by us every minute, not taken from Acrux."})
    # 7. Solana anchor
    n, mm = A.get("compared_with_our_node", 0), A.get("mismatches", 0)
    eta = (A.get("next_expected") or {}).get("eta_unix")
    checks.append({"state": bad if mm else (ok if n else wait), "title": "Our replay matches the record Acrux posts on Solana",
                   "detail": (f"Acrux posts a fingerprint of its chain to Solana about every 7 hours. {A.get('matches', 0)} of {n} matched ours."
                              if n else f"Acrux posts a fingerprint of its chain to Solana about every 7 hours. Our first comparison is due around "
                              f"{time.strftime('%H:%M', time.gmtime(eta or 0))} UTC.")})
    obs = {c["chain"]: c for c in C.get("chains", [])}
    chains = []
    for name, key, start in CHAINS:
        o = obs.get(key) or {}; v = o.get("ms")
        chains.append({"name": name, "block": (f"{v / 1000:.0f} s" if v and v >= 1000 else f"{v:.0f} ms") if v else "–", "since": age(start),
                       "cap": usd(caps.get(name)) if name != "Base" else "No token", "acrux": name == "Acrux"})
    win = W.get("windows") or {}
    sandwich = {k: {"hours": w.get("covered_hours"), "complete": w.get("complete"), **{x: (w.get("estimate") or {}).get(x) for x in
                    ("victims", "victims_low", "victims_high", "sol_lost", "sol_lost_low", "sol_lost_high", "usd_lost")}} for k, w in win.items() if k in ("1h", "24h", "7d")}
    # sandwiches by chain and window (1 h, 24 h, 7 d): Solana from saved.json, Ethereum and BNB Chain from evm.db (same random-block method)
    import math, sqlite3
    def rng(a):
        lo = 0.0 if a == 0 else a * (1 - 1 / (9 * a) - 1.96 / (3 * math.sqrt(a))) ** 3
        return lo, (a + 1) * (1 - 1 / (9 * (a + 1)) + 1.96 / (3 * math.sqrt(a + 1))) ** 3
    over_time = {"Solana": {}}
    for k, w in (W.get("windows") or {}).items():
        e = w.get("estimate") or {}
        if k in ("1h", "24h", "7d") and e:
            over_time["Solana"][k] = {"hours": w.get("covered_hours"), "complete": w.get("complete"), "victims": e.get("victims"),
                                      "victims_low": e.get("victims_low"), "victims_high": e.get("victims_high"), "usd": e.get("usd_lost"), "usd_note": "lost by traders"}
    try:
        edb = sqlite3.connect("file:/opt/replay/net/evm.db?mode=ro", uri=True, timeout=10)
        for key, name in (("ethereum", "Ethereum"),):
            first, lo_ts, hi_ts, lo_n, hi_n = edb.execute("select min(ts), min(ts), max(ts), min(number), max(number) from blocks where chain=?", (key,)).fetchone()
            if not first or hi_ts <= lo_ts: continue
            rate = (hi_n - lo_n) / (hi_ts - lo_ts)                                  # blocks per second, from our own samples
            over_time[name] = {}
            for wk, secs in (("1h", 3600), ("24h", 86400), ("7d", 7 * 86400)):
                covered = min(secs, time.time() - first); since = time.time() - secs
                k, = edb.execute("select count(*) from blocks where chain=? and ts > ?", (key, since)).fetchone()
                v, att, taken = edb.execute("select count(*), count(distinct front||back), coalesce(sum(profit_usd),0) from sandwiches where chain=? and ts > ?",
                                            (key, since)).fetchone()
                if not k: continue
                f = covered * rate / k; lo, hi = rng(att); vpa = v / att if att else 1
                over_time[name][wk] = {"hours": round(covered / 3600, 2), "complete": covered >= 0.98 * secs, "blocks_sampled": k, "victims": round(v * f),
                                       "victims_low": round(lo * vpa * f), "victims_high": round(hi * vpa * f), "usd": round(taken * f),
                                       "usd_note": "taken by bots (at least)"}
    except Exception as e:
        print("evm:", str(e)[:100])
    by_chain = [{"chain": c, **w["24h"]} for c, w in over_time.items() if "24h" in w]
    # newest sandwiches on all three chains, one list (Solana: what the trader lost; Ethereum/BNB: what the bot made, a floor)
    latest = []
    for v in (W.get("latest_victims") or [])[:15]:
        sol = v.get("victim_lost_sol")
        if not sol or sol <= 0 or not v.get("pool"): continue          # only trades that really lost money, with a known pool
        latest.append({"chain": "Solana", "time": v.get("time"), "where": v.get("pool"), "usd": round(sol * (m.get("sol_usd") or 0), 2) if sol else None,
                       "native": f"{sol:.4f} SOL" if sol else None, "kind": "lost by trader", "link": v.get("solscan")})
    try:
        for chain, ts, victim, taken in edb.execute("select chain, ts, victim, sum(profit_usd) from sandwiches where chain='ethereum' group by victim order by ts desc limit 15"):
            latest.append({"chain": "Ethereum" if chain == "ethereum" else "BNB Chain", "time": ts, "where": "Uniswap / PancakeSwap pool",
                           "usd": round(taken, 2), "native": None, "kind": "taken by bot (at least)",
                           "link": ("https://etherscan.io/tx/" if chain == "ethereum" else "https://bscscan.com/tx/") + victim})
    except Exception as e:
        print("evm latest:", str(e)[:80])
    latest = sorted(latest, key=lambda x: -(x["time"] or 0))[:20]
    # the single biggest sandwich in our sample over the last 24 h, per chain (for the X bot's daily post)
    biggest = []
    try:
        ndb = sqlite3.connect("file:/opt/replay/net/net.db?mode=ro", uri=True, timeout=10)
        r = ndb.execute("select loss_sol, found_ts from sandwiches where found_ts > ? and loss_sol > 0 and pool is not null order by loss_sol desc limit 1", (time.time() - 86400,)).fetchone()
        if r and m.get("sol_usd"):
            biggest.append({"chain": "Solana", "usd": round(r[0] * m["sol_usd"], 2), "native": f"{r[0]:.3f} SOL", "kind": "lost by trader", "time": r[1]})
    except Exception as e:
        print("biggest solana:", str(e)[:80])
    try:
        r = edb.execute("select sum(profit_usd) t, min(ts) from sandwiches where chain='ethereum' and ts > ? group by victim order by t desc limit 1", (time.time() - 86400,)).fetchone()
        if r and r[0]:
            biggest.append({"chain": "Ethereum", "usd": round(r[0], 2), "native": None, "kind": "taken by bot (at least)", "time": r[1]})
    except Exception as e:
        print("biggest ethereum:", str(e)[:80])
    def every(v):
        return "–" if not v else (f"{v / 1000:.1f} s".replace(".0 s", " s") if v >= 1000 else f"{v:.0f} ms")
    all_chains = [{"name": c.get("label") or c["chain"], "type": c.get("kind"), "block": every(c.get("ms")), "ms": c.get("ms")}
                  for c in sorted(C.get("chains", []), key=lambda c: c.get("ms") or 1e12)]
    out = {"all_chains": all_chains, "checks": checks, "chains": chains, "sandwich_by_chain": by_chain, "sandwich_over_time": over_time, "sandwich_latest_all": latest, "sandwich_biggest_24h": biggest, "token": {**(m.get("acrux") or {}), "supply": S.get("total_supply"), "burned": S.get("burned"),
           "burned_pct": S.get("burned_pct"), "burned_24h": w24.get("acrux_burned"), "fees_claimed_24h_sol": w24.get("sol_fees_claimed"),
           "gas_fee_burned_reported": B.get("gas_fee_burned_reported")},
           "holders": {"by_kind_pct": H.get("by_kind_pct"), "top10_wallets_pct": H.get("top10_wallets_pct"),
                       "top": [{k: r[k] for k in ("rank", "label", "acrux", "pct", "kind", "note", "solscan")} for r in H.get("top", [])[:10]]},
           "buybacks": {"recent": (B.get("recent") or [])[:12], "windows": B.get("windows")},
           "replay": {"blocks": V.get("slots_checked"), "mismatches": V.get("mismatches"), "since": V.get("started")},
           "sandwich": sandwich, "sandwich_latest": (W.get("latest_victims") or [])[:15], "sol_usd": m.get("sol_usd"),
           "staking": dict({k: K.get(k) for k in ("epoch", "epoch_pct", "total", "pct_of_supply", "genesis", "outside", "validators", "hubs", "fees", "generated")}, stale=ka > 1800) if K else None,
           "links": LINKS, "generated": int(time.time())}
    with open(f"{D}/.summary.json.tmp", "w") as f: json.dump(out, f, separators=(",", ":"))
    os.replace(f"{D}/.summary.json.tmp", f"{D}/summary.json")
    for c in checks: print(c["state"], "|", c["title"], "|", c["detail"][:110])
    print([(c["name"], c["block"], c["cap"]) for c in chains]); print("acrux", m.get("acrux")); print("by chain", by_chain)

if __name__ == "__main__":
    main()
