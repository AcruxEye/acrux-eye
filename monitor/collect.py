"""Acrux network monitor: collector. Read-only. Run once a minute by systemd (acrux-collect.timer).

Asks the public Acrux RPC a few questions and stores the answers in /opt/acrux-monitor/monitor.db.
Two kinds of figures are kept apart on purpose:
  - measured here: slot speed from two slot readings a known time apart, whether the RPC answered, how fast;
  - reported by the network: its own facts (pacing, finality, commit spread), validators, supply, outside use.
No keys, no wallets, no transactions sent. Python standard library only.
"""
import json, sqlite3, sys, time, urllib.request

RPC = "https://rpc.acrux.computer"
DB = "/opt/acrux-monitor/monitor.db"
UA = "acrux-monitor/0.1 (independent, read-only)"
GAP = 15                      # seconds between the two slot readings of one sample

db = sqlite3.connect(DB, timeout=30)
db.executescript("""
create table if not exists samples(ts real primary key, ok integer, err text, rpc_ms real,
  slot integer, slot_ms_measured real, version text, epoch integer,
  window_hub text, proposers_online integer, proposers_total integer, outside_proposers integer,
  pacing_p50_us real, pacing_p99_us real, final_p50_us real, final_p99_us real, commit_p50_us real, commit_p99_us real,
  finalized_cblocks integer, skips integer, tx_last_min integer);
create table if not exists facts(ts real primary key, json text);
create table if not exists validators(ts real primary key, epoch integer, voting integer, delinquent integer,
  genesis integer, outside integer, outside_stake real, total_stake real, json text);
create table if not exists supply(ts real primary key, circulating real, credited real, withdrawn real, fee_burned real, json text);
create table if not exists outside_use(hour text primary key, transactions integer, fee_payers integer, seen real);
""")

def rpc(method, params):
    t = time.time()
    req = urllib.request.Request(RPC, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": UA})
    j = json.loads(urllib.request.urlopen(req, timeout=15).read(4_000_000))
    if "error" in j: raise RuntimeError(f"{method}: {str(j['error'])[:120]}")
    return j["result"], (time.time() - t) * 1000

def num(x):
    try: return float(x)
    except (TypeError, ValueError): return None

def dig(d, *path):
    for p in path:
        if not isinstance(d, dict): return None
        d = d.get(p)
    return d

def last_ts(table):
    r = db.execute(f"select max(ts) from {table}").fetchone()[0]
    return r or 0

now = time.time()
row = {"ts": round(now, 3), "ok": 0, "err": None}
try:
    s1, ms = rpc("getSlot", [])
    t1 = time.time(); time.sleep(GAP)
    s2, _ = rpc("getSlot", [])
    t2 = time.time()
    row.update(ok=1, rpc_ms=round(ms, 1), slot=s2, slot_ms_measured=round((t2 - t1) * 1000 / (s2 - s1), 2) if s2 > s1 else None)
    try: row["version"] = rpc("getVersion", [])[0].get("solana-core")
    except Exception: pass
    try: row["epoch"] = rpc("getEpochInfo", [])[0].get("epoch")
    except Exception: pass
    try:
        w = rpc("getCurrentWindow", {})[0]; P = w.get("proposers") or []
        row.update(window_hub=w.get("hubCode"), proposers_total=len(P), proposers_online=sum(p.get("status") == "online" for p in P),
                   outside_proposers=sum(p.get("validatorKind") != "genesis" for p in P))
    except Exception: pass
    try:
        c = rpc("getCounters", {})[0]
        row.update(finalized_cblocks=c.get("finalizedCblocks"), skips=c.get("skips"))
    except Exception: pass
    try:
        f = rpc("getFacts", {})[0]
        pace = f.get("pacingUs") or f.get("slotPacingUs") or {}
        row.update(pacing_p50_us=num(pace.get("p50")), pacing_p99_us=num(pace.get("p99")),
                   final_p50_us=num(dig(f, "cblockFinalizationUs", "p50")), final_p99_us=num(dig(f, "cblockFinalizationUs", "p99")),
                   commit_p50_us=num(dig(f, "commitSpreadUs", "p50")), commit_p99_us=num(dig(f, "commitSpreadUs", "p99")))
        if now - last_ts("facts") >= 600: db.execute("insert or replace into facts values(?,?)", (now, json.dumps(f, separators=(",", ":"))))
    except Exception: pass
    try:
        perf = rpc("getRecentPerformanceSamples", [1])[0]
        if perf: row["tx_last_min"] = perf[0].get("numNonVoteTransactions")
    except Exception: pass
    # hourly: validators, supply, outside use
    if now - last_ts("validators") >= 3600:
        try:
            va = rpc("getVoteAccounts", [])[0]; vs = rpc("getValidatorSet", {})[0]
            gen = set(vs.get("genesisIdentities") or [])
            cur = va.get("current") or []; dl = va.get("delinquent") or []
            out = [v for v in cur + dl if v.get("nodePubkey") not in gen]
            tot = sum(v.get("activatedStake", 0) for v in cur + dl) / 1e9
            db.execute("insert or replace into validators values(?,?,?,?,?,?,?,?,?)", (now, vs.get("epoch"), len(cur), len(dl),
                       sum(v.get("nodePubkey") in gen for v in cur + dl), len(out), sum(v.get("activatedStake", 0) for v in out) / 1e9, tot,
                       json.dumps({"voteAccounts": va, "validatorSet": vs}, separators=(",", ":"))))
        except Exception as e: print("validators:", type(e).__name__, str(e)[:120], file=sys.stderr)
    if now - last_ts("supply") >= 3600:
        try:
            n = rpc("getNativeSupply", {})[0]; sc = num(n.get("scale")) or 1000
            to_acrux = lambda k: (num(n.get(k)) or 0) / 1e6 / sc      # lamports -> ACRUX: 6 decimals on Solana, times the native scale
            db.execute("insert or replace into supply values(?,?,?,?,?,?)", (now, to_acrux("circulatingLamports"), to_acrux("creditedLamports"),
                       to_acrux("withdrawnLamports"), to_acrux("feeBurnedLamports"), json.dumps(n)))
        except Exception as e: print("supply:", type(e).__name__, str(e)[:120], file=sys.stderr)
        try:
            for h in rpc("getOutsideUse", {"hours": 48})[0].get("hours") or []:
                db.execute("insert or replace into outside_use values(?,?,?,?)", (h["hour"], h.get("transactions"), h.get("feePayers"), now))
        except Exception as e: print("outside use:", type(e).__name__, str(e)[:120], file=sys.stderr)
except Exception as e:
    row["err"] = (type(e).__name__ + " " + str(e))[:200]

cols = [c[1] for c in db.execute("pragma table_info(samples)")]
db.execute(f"insert or replace into samples({','.join(cols)}) values({','.join('?' * len(cols))})", [row.get(c) for c in cols])
db.commit()
print(time.strftime("%H:%M:%S"), "ok" if row["ok"] else "FAIL", row.get("slot"), row.get("slot_ms_measured"), row.get("window_hub"), row.get("err") or "")
