"""Site data feeds from the monitor side (user monitor, acrux-site.timer every 5 minutes). Writes JSON to /opt/acrux-site/data.

comparison.json  latest and 24 h median per chain from chain_obs, plus who orders transactions and front-running protection.
uptime.json      Acrux halts seen by our once-a-minute collector (slot not advancing), the current streak, known history.
supply.json      ACRUX on Solana: total supply, burned since launch, mint authority; bridge vault vs ACRUX circulating on
                 Acrux (backing ratio). Public Solana RPC, a few calls. History in table supply_check.
velocity.json    GitHub AcruxComputer/acrux: releases, commits per day (30 days), issues closed. Refreshed hourly (unauthenticated API).
Every feed carries "generated" (unix time) and "method" text for the site's methodology notes.
"""
import json, os, sqlite3, statistics, time, urllib.request
from collections import Counter
from datetime import datetime, timezone

OUT = "/opt/acrux-site/data"
DB = "/opt/acrux-monitor/monitor.db"
SOL = "https://api.mainnet-beta.solana.com"
MINT = "7Evw4uxTxLGGEFEvXLUNYyc1J7PnFk9EYwTUFagARUX"
VAULT = "34X3gLEm2jnFp8WDX5DFMEcobbEEJAgYKP85Hw1eULLt"      # bridge vault: received every Deposit, paid every Release (checked 1 Dec)
BRIDGE = "EDm6HxGArNEgGfWRZwvj42f4euc9oPQWVUwUbkK3PEe5"
START_SUPPLY = 1_000_000_000                                   # supply at launch (standard 1B, 6 decimals)
REPO = "AcruxComputer/acrux"
os.umask(0o002)

SEQ = "One sequencer orders all transactions"
NONE = "None in the protocol: the block producer sees and orders transactions"
CHAIN_INFO = {  # name: (label, kind, who orders, front-running protection, protection status)
    "acrux": ("Acrux", "L1 (Solana fork)", None, "Built into consensus: three proposers seal their blocks before seeing each other's (no last look)",
              "Live chain re-executed slot by slot by our own node since 1 Dec (see verify.json); the code's protection checked on real Solana blocks; who runs the three proposers cannot be seen from outside"),
    "fogo": ("Fogo", "L1 (SVM)", None, "Not in consensus; some apps use batch auctions", "From Fogo's materials"),
    "solana": ("Solana", "L1", None, NONE, None),
    "aptos": ("Aptos", "L1", "Validator set", NONE, None),
    "sui": ("Sui", "L1", "Validator set", NONE, None),
    "base": ("Base", "Ethereum L2", SEQ, "Sequencer decides order (users must trust it)", None),
    "megaeth": ("MegaETH", "Ethereum L2", SEQ, "Sequencer decides order (users must trust it)", None),
    "unichain": ("Unichain", "Ethereum L2", SEQ, "Sequencer decides order (users must trust it)", None),
    "arbitrum": ("Arbitrum One", "Ethereum L2", SEQ, "Sequencer decides order (users must trust it)", None),
    "optimism": ("Optimism", "Ethereum L2", SEQ, "Sequencer decides order (users must trust it)", None),
    "monad": ("Monad", "L1 (EVM)", "Validator set", NONE, None),
    "sei": ("Sei (EVM)", "L1", "Validator set", NONE, None),
    "bnb": ("BNB Chain", "L1 (EVM)", "Validator set", NONE, None),
    "hyperevm": ("Hyperliquid EVM", "L1 (EVM)", "Validator set", NONE, None),
    "avalanche": ("Avalanche C", "L1 (EVM)", "Validator set", NONE, None),
    "polygon": ("Polygon PoS", "L1 (EVM)", "Validator set", NONE, None),
    "sonic": ("Sonic", "L1 (EVM)", "Validator set", NONE, None),
    "ethereum": ("Ethereum", "L1", "Validator set", NONE, None),
}
KNOWN_HALTS = [  # reported by the projects themselves or by the press; not seen by our collector
    {"chain": "acrux", "when": "2026-11-22/23", "hours": 7, "source": "Acrux on X: node memory grew until the host ran out"},
    {"chain": "fogo", "when": "2026-08-29 to early Sep", "hours": 46, "source": "Press (The Defiant, The Block): halted after 400M FOGO taken from the Foundation; 46 h without blocks at last report"},
]

def write(name, obj):
    obj["generated"] = int(time.time())
    tmp = f"{OUT}/.{name}.tmp"
    with open(tmp, "w") as f: json.dump(obj, f, separators=(",", ":"))
    os.replace(tmp, f"{OUT}/{name}")

def post(u, m, p):
    req = urllib.request.Request(u, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": p}).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": "acrux-monitor"})
    j = json.loads(urllib.request.urlopen(req, timeout=20).read())
    if "error" in j: raise RuntimeError(str(j["error"])[:80])
    return j["result"]

def comparison(db):
    now = time.time(); rows = []
    for name, (label, kind, orders, prot, status) in CHAIN_INFO.items():
        last = db.execute("select ts, ms, tps, finality_s, producers, n33, top, note, err from chain_obs where chain=? and err is null order by ts desc limit 1", (name,)).fetchone()
        day = db.execute("select ms, tps from chain_obs where chain=? and err is null and ts>?", (name, now - 86400)).fetchall()
        med = lambda i: round(statistics.median(r[i] for r in day if r[i] is not None), 1) if any(r[i] is not None for r in day) else None
        heads = [h for (h,) in db.execute("select head from chain_obs where chain=? and head is not null and ts>? order by ts", (name, now - 7 * 86400))]
        rows.append({"chain": name, "label": label, "kind": kind,
                     "ms": last[1] if last else None, "ms_24h": med(0), "tps": last[2] if last else None, "tps_24h": med(1),
                     "finality_lag_s": last[3] if last else None,
                     "producers": last[4] if last else None, "can_halt": last[5] if last else None, "top_share": last[6] if last else None,
                     "orders": orders or (f"{last[4]} validators with stake; {last[5]} together hold over a third" if last and last[4] else None),
                     "frontrun_protection": prot, "protection_status": status,
                     "stalls_7d": sum(1 for a, b in zip(heads, heads[1:]) if b <= a), "runs_7d": max(len(heads) - 1, 0),
                     "measured_at": int(last[0]) if last else None})
    write("comparison.json", {"chains": rows, "method": (
        "Measured every 15 minutes from each chain's own public RPC. ms: block or slot time (SVM: Solana-style performance samples; "
        "EVM: average of the last 1,000 blocks; Aptos blocks; Sui checkpoints). tps: real use (SVM chains exclude validator votes; "
        "EVM from 10 sampled blocks). finality_lag_s: how far the finalized block trails the newest (to about one block; for L2s, "
        "settlement on Ethereum). can_halt: fewest validators holding over a third of stake. Front-running protection: what the "
        "protocol itself guarantees, as of Dec 2026 to our knowledge; apps can add their own.")})

def uptime(db):
    rows = db.execute("select ts, ok, slot from samples order by ts").fetchall()
    events, cur, prev, prev_ts = [], None, None, None
    for ts, ok, slot in rows:
        stalled = ok and prev is not None and slot is not None and slot <= prev
        if stalled:
            cur = cur or {"start": prev_ts}; cur["end"] = ts
        elif cur:
            events.append(cur); cur = None
        if ok and slot is not None: prev, prev_ts = slot, ts
    if cur: events.append(cur)
    first = rows[0][0] if rows else None; now = time.time()
    unreachable = sum(1 for r in rows if not r[1])
    since = events[-1]["end"] if events else first
    write("uptime.json", {
        "monitoring_since": int(first) if first else None, "samples": len(rows), "rpc_unreachable_samples": unreachable,
        "halts_seen": [{"start": int(e["start"]), "end": int(e["end"]), "minutes": round((e["end"] - e["start"]) / 60, 1)} for e in events],
        "streak_hours": round((now - since) / 3600, 1) if since else None,
        "streak_from": "last halt we saw" if events else "start of our monitoring",
        "known_halts": KNOWN_HALTS,
        "method": "Acrux's slot number is read once a minute; a halt is the slot not advancing between two readings. "
                  "Readings where the RPC did not answer are counted separately (they can be the RPC, not the chain)."})

def supply(db):
    db.execute("create table if not exists supply_check(ts real primary key, total real, vault real, acrux_circ real, acrux_ts real)")
    s = post(SOL, "getTokenSupply", [MINT])["value"]; total = float(s["uiAmountString"])
    mint = post(SOL, "getAccountInfo", [MINT, {"encoding": "jsonParsed"}])["value"]["data"]["parsed"]["info"]
    vault = float(post(SOL, "getTokenAccountBalance", [VAULT])["value"]["uiAmountString"])
    try:
        aj = post("https://rpc.acrux.computer", "getNativeSupply", {}); a = (time.time(), None)     # live, same moment as the vault read
    except Exception:
        a = db.execute("select ts, json from supply order by ts desc limit 1").fetchone(); aj = json.loads(a[1]) if a else {}
    circ = int(aj.get("circulatingLamports", 0)) / 1e9 if a else None
    credited = int(aj.get("creditedLamports", 0)) / 1e9 if a else None
    withdrawn = int(aj.get("withdrawnLamports", 0)) / 1e9 if a else None
    now = time.time()
    db.execute("insert or replace into supply_check values(?,?,?,?,?)", (now, total, vault, circ, a[0] if a else None)); db.commit()
    wk = db.execute("select total from supply_check where ts < ? order by ts desc limit 1", (now - 7 * 86400,)).fetchone()
    first = db.execute("select ts, total from supply_check order by ts limit 1").fetchone()
    write("supply.json", {
        "mint": MINT, "total_supply": total, "start_supply": START_SUPPLY, "burned": START_SUPPLY - total,
        "burned_pct": round((START_SUPPLY - total) / START_SUPPLY * 100, 3),
        "burned_7d": (wk[0] - total) if wk else None, "tracking_since": int(first[0]),
        "burned_since_tracking": first[1] - total,
        "mint_authority": mint.get("mintAuthority"), "freeze_authority": mint.get("freezeAuthority"),
        "bridge": {"vault": VAULT, "program": BRIDGE, "vault_balance": vault, "acrux_circulating": circ,
                   "acrux_reported_at": int(a[0]) if a else None, "credited_total": credited, "withdrawn_total": withdrawn,
                   "acrux_reserve": int(aj.get("reserveLamports", 0)) / 1e9 if aj else None,
                   "backing_ratio": round(vault / circ, 6) if circ else None},
        "method": "Solana side read from Solana's public RPC: total supply and mint authority of the ACRUX mint, and the balance of the "
                  "bridge vault (the account that received every bridge deposit and paid every release). Acrux side: the circulating "
                  "ACRUX Acrux reports (getNativeSupply). Backing ratio = vault / circulating on Acrux; 1.0 or more means every ACRUX "
                  "on Acrux is matched by locked ACRUX on Solana. Burned = launch supply minus current supply."})

def velocity():
    p = f"{OUT}/velocity.json"
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < 3600: return
    g = lambda path: json.loads(urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repos/{REPO}{path}",
        headers={"User-Agent": "acrux-monitor", "Accept": "application/vnd.github+json"}), timeout=20).read())
    repo = g("")
    rel = g("/releases?per_page=100")
    commits = []
    for page in range(1, 6):
        c = g(f"/commits?per_page=100&page={page}"); commits += c
        if len(c) < 100: break
    issues = [i for i in g("/issues?state=closed&per_page=100") if "pull_request" not in i]
    day = lambda s: s[:10]
    per_day = Counter(day(c["commit"]["committer"]["date"]) for c in commits)
    today = datetime.now(timezone.utc).date()
    last30 = [{"date": str(d), "commits": per_day.get(str(d), 0)} for d in (today.fromordinal(today.toordinal() - i) for i in range(29, -1, -1))]
    rels = sorted(({"tag": r["tag_name"], "published": r["published_at"]} for r in rel if r.get("published_at")), key=lambda r: r["published"], reverse=True)
    week = lambda ts: ts and ts >= (datetime.now(timezone.utc).timestamp() - 7 * 86400)
    iso = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    write("velocity.json", {
        "repo": REPO, "created": repo.get("created_at"), "last_push": repo.get("pushed_at"), "stars": repo.get("stargazers_count"),
        "open_issues": repo.get("open_issues_count"),
        "releases": rels[:20], "releases_total": len(rels), "releases_7d": sum(1 for r in rels if week(iso(r["published"]))),
        "commits_fetched": len(commits), "commits_7d": sum(1 for c in commits if week(iso(c["commit"]["committer"]["date"]))),
        "commits_by_day_30d": last30,
        "issues_closed": len(issues), "issues_closed_7d": sum(1 for i in issues if i.get("closed_at") and week(iso(i["closed_at"]))),
        "method": "GitHub's public API for the repository, read hourly. Commits counted up to the latest 500."})

def main():
    db = sqlite3.connect(DB, timeout=30)
    for name, fn in (("comparison", lambda: comparison(db)), ("uptime", lambda: uptime(db)), ("supply", lambda: supply(db)), ("velocity", velocity)):
        try: fn()
        except Exception as e: print(f"{datetime.now(timezone.utc):%m-%d %H:%M} {name} error: {str(e)[:150]}")

if __name__ == "__main__":
    main()
