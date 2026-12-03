"""Network-wide sandwich sampler. Read-only. Run hourly by systemd (sandwich-sample.timer) as user `replay`.

Each run picks random finalized Solana slots from the period since the last run, replays each block
through Acrux's own `acrux replay` (built from source), and stores:
  blocks:      every sampled slot, whether it held a block, its transaction count, how many sandwiches;
  sandwiches:  every sandwich found, with the victim's transaction, the trader, and what the victim lost.
The daily estimate is (sandwiches per sampled block) x (blocks produced that day); `--report` prints it
with a 95% range. Only same-block sandwiches are found (Acrux's detector).

What a victim lost, in SOL, is taken from Acrux's repricing:
  victim paid SOL:            keptPaid lamports (the SOL it would have kept with no front leg);
  victim bought SOL (sold a token): victimWouldGet - victimGot, in lamports;
  anything else (e.g. a stablecoin pair): not valued in SOL, counted as unpriced.
The RPC URL is read from /opt/replay/.env (SOLANA_RPC=...) when present, else the public endpoint; it is never printed.
"""
import json, math, os, random, sqlite3, subprocess, sys, time, urllib.error, urllib.request

ACRUX = "/opt/replay/acrux/node/target/release/acrux"
DB = "/opt/replay/net/net.db"
PER_RUN, PACE, MAX_MINUTES = int(os.environ.get("PER_RUN", "100")), float(os.environ.get("PACE", "3.0")), 45
ENV = dict(l.strip().split("=", 1) for l in open("/opt/replay/.env") if "=" in l and not l.startswith("#")) if os.path.exists("/opt/replay/.env") else {}
RPC = ENV.get("SOLANA_RPC") or "https://api.mainnet-beta.solana.com"
HOST = RPC.split("://")[-1].split("/")[0].split("?")[0]
SOL = "SOL"

os.makedirs(os.path.dirname(DB), exist_ok=True)
db = sqlite3.connect(DB, timeout=30)
db.executescript("""
create table if not exists blocks(slot integer primary key, ts real, ok integer, skipped integer, err text, transactions integer, sandwiches integer, rpc_host text);
create table if not exists sandwiches(victim text primary key, slot integer, block_time integer, found_ts real,
  victim_pos integer, front text, front_pos integer, back text, back_pos integer, trader text,
  bought text, paid text, take_raw text, take_sol real, loss_sol real, pool text, repricing text);
create table if not exists runs(ts real primary key, from_slot integer, to_slot integer, sampled integer, blocks integer, skipped integer, errors integer, found integer, seconds real);
""")

def rpc(method, params, tries=5):
    for i in range(tries):
        try:
            req = urllib.request.Request(RPC, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                         headers={"Content-Type": "application/json", "User-Agent": "sandwich-sampler/0.1"})
            j = json.loads(urllib.request.urlopen(req, timeout=30).read())
            if "error" in j:
                if i < tries - 1 and "Too many" in str(j["error"]): time.sleep(10 * (i + 1)); continue
                raise RuntimeError(str(j["error"])[:160])
            return j["result"]
        except urllib.error.HTTPError as e:
            if i < tries - 1 and e.code in (429, 502, 503, 504): time.sleep(10 * (i + 1)); continue
            raise RuntimeError(f"HTTP {e.code} from {HOST}")
        except (TimeoutError, urllib.error.URLError) as e:
            if i < tries - 1: time.sleep(5 * (i + 1)); continue
            raise RuntimeError(f"{type(e).__name__} from {HOST}")

def loss_in_sol(s):
    r = s.get("repricing") or {}
    try:
        if s["paid"] == SOL and r.get("keptPaid") is not None: return int(r["keptPaid"]) / 1e9
        if s["bought"] == SOL and r.get("victimWouldGet") is not None: return (int(r["victimWouldGet"]) - int(r["victimGot"])) / 1e9
    except (TypeError, ValueError): pass
    return None

def replay(slot):
    path = f"/opt/replay/net/tmp-{slot}.json"
    for attempt in range(4):
        r = subprocess.run([ACRUX, "replay", "--rpc", RPC, "--slot", str(slot), "--rows", "0", "--json", path], capture_output=True, text=True, timeout=240)
        out = (r.stderr + r.stdout).replace(RPC, HOST)
        if r.returncode == 0 and os.path.exists(path): break
        if "Too many requests" not in out: break
        time.sleep(15 * (attempt + 1))
    if r.returncode != 0 or not os.path.exists(path):
        last = out.strip().splitlines()[-1] if out.strip() else f"exit {r.returncode}"
        return None, ("skipped" if "skipped" in last.lower() or "not available" in last.lower() else last[:200])
    rec = json.load(open(path)); os.remove(path)
    return rec, None

def report():
    """Per UTC day: blocks sampled, sandwiches found, rate, and the estimate for all blocks that day with a 95% range."""
    rows = db.execute("""select date(b.ts, 'unixepoch') d, count(*) n, sum(b.ok) ok, sum(b.skipped) sk, sum(b.sandwiches) sw, sum(b.transactions) tx
        from blocks b group by d order by d""").fetchall()
    for d, n, ok, sk, sw, tx in rows:
        if not ok: continue
        loss = db.execute("select count(*), sum(loss_sol), sum(case when paid='SOL' then take_sol end), sum(loss_sol is null) from sandwiches s join blocks b on b.slot = s.slot where date(b.ts,'unixepoch') = ?", (d,)).fetchone()
        blocks_day = slots_per_day() * ok / (ok + (sk or 0))  # measured slot time; produced share taken from the sample
        rate = (sw or 0) / ok; lo, hi = poisson95(sw or 0)
        print(f"{d}: {ok} blocks sampled ({tx:,} tx), {sw} sandwiches = 1 per {ok / sw:.0f} blocks | est. {rate * blocks_day:,.0f} a day ({lo / ok * blocks_day:,.0f} to {hi / ok * blocks_day:,.0f})"
              f" | victims lost {loss[1] or 0:.3f} SOL in the sample ({loss[3]} unpriced), est. {(loss[1] or 0) / ok * blocks_day:,.0f} SOL a day" if sw else f"{d}: {ok} blocks sampled, no sandwich")

_SPD = []
def slots_per_day():
    """Slots a day from Solana's own last hour of performance samples (was a fixed 216,000 = 400 ms slots: wrong since slots became ~215 ms)."""
    if not _SPD:
        try:
            s = [x for x in rpc("getRecentPerformanceSamples", [60]) if x["numSlots"]]
            _SPD.append(86400 * sum(x["numSlots"] for x in s) / sum(x["samplePeriodSecs"] for x in s))
        except Exception:
            _SPD.append(86400 / 0.215)
    return _SPD[0]

def poisson95(k):
    """95% range for a count of k events (Wilson-Hilferty form of the exact Poisson limits): never below zero, honest for small k."""
    lo = 0.0 if k == 0 else k * (1 - 1 / (9 * k) - 1.96 / (3 * math.sqrt(k))) ** 3
    hi = (k + 1) * (1 - 1 / (9 * (k + 1)) + 1.96 / (3 * math.sqrt(k + 1))) ** 3
    return lo, hi

if "--report" in sys.argv: report(); sys.exit()

FOUND = [0]
def process(slot):
    """Replay one block, store it and any sandwiches in it. Returns 'ok', 'skipped' or 'error'; FOUND[0] = sandwiches found."""
    FOUND[0] = 0
    rec, err = replay(slot)
    if err == "skipped":
        db.execute("insert or replace into blocks values(?,?,0,1,null,0,0,?)", (slot, time.time(), HOST))
    elif err:
        db.execute("insert or replace into blocks values(?,?,0,0,?,null,null,?)", (slot, time.time(), err, HOST))
    else:
        S = rec.get("sandwiches") or []
        db.execute("insert or replace into blocks values(?,?,1,0,null,?,?,?)", (slot, time.time(), rec.get("transactions"), len(S), HOST))
        bt = None
        if S:
            try: bt = rpc("getBlockTime", [slot])
            except RuntimeError: pass
        for s in S:
            FOUND[0] += 1; r = s.get("repricing") or {}
            take_sol = int(s["take"]) / 1e9 if s["paid"] == SOL else None
            db.execute("insert or replace into sandwiches values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (s["victim"], slot, bt, time.time(), s.get("victimPosition"), s.get("front"), s.get("frontPosition"), s.get("back"), s.get("backPosition"),
                        s.get("trader"), s.get("bought"), s.get("paid"), s.get("take"), take_sol, loss_in_sol(s), r.get("pool"), json.dumps(r)))
    db.commit()
    return "skipped" if err == "skipped" else ("error" if err else "ok")

if "--continuous" in sys.argv:
    # one random block from the newest finalized ones every EVERY seconds: a steady, unbiased sample through the whole day
    EVERY = float(os.environ.get("EVERY", "10"))
    print(time.strftime("%d %H:%M"), f"continuous sampling every {EVERY:.0f} s | rpc {HOST}", flush=True)
    stats = {"ok": 0, "skipped": 0, "error": 0}; found_total = 0; t_log = time.time()
    while True:
        t = time.time()
        try:
            slot = rpc("getSlot", [{"commitment": "finalized"}]) - random.randint(1, 40)
            stats[process(slot)] += 1; found_total += FOUND[0]
        except Exception as e:
            stats["error"] += 1; print("error:", str(e).replace(RPC, HOST)[:120], flush=True)
        if time.time() - t_log > 3600:
            print(time.strftime("%d %H:%M"), f"last hour: {stats} | sandwiches {found_total}", flush=True)
            stats = {"ok": 0, "skipped": 0, "error": 0}; found_total = 0; t_log = time.time()
        time.sleep(max(1.0, EVERY - (time.time() - t)))


t0 = time.time()
top = rpc("getSlot", [{"commitment": "finalized"}]) - 32
last = db.execute("select max(to_slot) from runs").fetchone()[0] or top - 17000          # first run: the last hour
lo = max(last + 1, top - 17000)
pool = [s for s in range(lo, top + 1)]
pick = sorted(random.sample(pool, min(PER_RUN, len(pool))), reverse=True)
n = ok = sk = er = found = 0
for slot in pick:
    if time.time() - t0 > MAX_MINUTES * 60: break
    n += 1
    r = process(slot); ok += r == 'ok'; sk += r == 'skipped'; er += r == 'error'; found += FOUND[0]
    time.sleep(PACE)
db.execute("insert into runs values(?,?,?,?,?,?,?,?,?)", (t0, lo, top, len(pick), ok, sk, er, found, round(time.time() - t0, 1)))
db.commit()
print(time.strftime("%d %H:%M"), f"sample | slots {lo:,} to {top:,} | asked {n}: {ok} blocks, {sk} skipped, {er} errors | sandwiches {found} | {time.time() - t0:.0f} s | rpc {HOST}", flush=True)
