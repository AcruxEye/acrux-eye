"""Acrux Eye history (user replay, acrux-history.timer every 10 min).

Keeps the site's track record:
- every run: the state of each check on the front page (from summary.json) -> history.db runs
- every hour: key figures, including the launch (team) wallet's ACRUX read straight from Solana -> history.db snaps
- after each UTC day ends: a daily report /opt/acrux-site/data/reports/YYYY-MM-DD.json, written once and never changed.
  Each report carries the SHA-256 of the previous one, so the reports form a chain; acrux-ghpush copies them to GitHub.
- /opt/acrux-site/data/history.json for the site (day strip, series, changes we noticed, report fingerprints)
- /opt/acrux-site/data/og.png, the share preview card (og_card.py)
"""
import hashlib, json, os, sqlite3, sys, time, urllib.request
from datetime import datetime, timezone

DATA = "/opt/acrux-site/data"
DB = "/opt/replay/net/history.db"
REPORTS = DATA + "/reports"
def _repo():
    try: return open("/opt/replay/checker/report_repo.txt").read().strip()   # e.g. https://github.com/AcruxEye/acrux-eye
    except OSError: return ""
REPO_URL = _repo()
MINT = "7Evw4uxTxLGGEFEvXLUNYyc1J7PnFk9EYwTUFagARUX"
TEAM_OWNER = "G9Hx9dH8tNCKdL1FogM2Qsy493Hp6SrG6re1hxkq5aD6"   # launch wallet (team), as named in holders_check.py
TEAM_MOVE = 1_000_000          # a change this large in the launch wallet between two hourly reads is listed as a change
os.umask(0o002)

def day_of(ts): return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")
def load(name, default=None):
    try:
        with open(os.path.join(DATA, name)) as f: return json.load(f)
    except Exception: return default
def write(path, obj, raw=None):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(raw if raw is not None else json.dumps(obj, separators=(",", ":")).encode())
    os.replace(tmp, path)

def solana_rpc(method, params):
    env = dict(l.strip().split("=", 1) for l in open("/opt/replay/.env") if "=" in l and not l.startswith("#"))
    url = env["SOLANA_RPC"]; host = url.split("://")[-1].split("/")[0].split("?")[0]
    for i in range(3):
        try:
            req = urllib.request.Request(url, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                         headers={"Content-Type": "application/json"})
            j = json.loads(urllib.request.urlopen(req, timeout=30).read())
            if "error" in j: raise RuntimeError(str(j["error"])[:100])
            return j["result"]
        except Exception as e:
            if i == 2: raise RuntimeError(str(e).replace(url, host)[:150])
            time.sleep(3)

def team_wallet():
    r = solana_rpc("getTokenAccountsByOwner", [TEAM_OWNER, {"mint": MINT}, {"encoding": "jsonParsed"}])
    return sum(float(a["account"]["data"]["parsed"]["info"]["tokenAmount"]["uiAmountString"]) for a in r["value"])

def figures(S, usage):
    K = S.get("staking") or {}; t = S.get("token") or {}; H = S.get("holders") or {}
    lock = sum(h["acrux"] for h in H.get("top", []) if h.get("kind") == "lock")
    f = {"replay_blocks": (S.get("replay") or {}).get("blocks"), "mismatches": (S.get("replay") or {}).get("mismatches"),
         "burned": t.get("burned"), "supply_solana": t.get("supply"), "price_usd": t.get("price_usd"), "lock": lock or None,
         "staked": K.get("total"), "genesis_stake": (K.get("genesis") or {}).get("stake"), "outside_validators": (K.get("outside") or {}).get("n"),
         "outside_stake": (K.get("outside") or {}).get("stake"), "epoch": K.get("epoch"),
         "bridged_to_acrux": (usage or {}).get("circulating_now"), "outside_tx_24h": (usage or {}).get("outside_tx_24h")}
    try: f["team_wallet"] = team_wallet()
    except Exception as e: print("team wallet:", e, file=sys.stderr); f["team_wallet"] = None
    return f

def report_for(db, day, prev_sha):
    runs = db.execute("select ts, states from runs where day=? order by ts", (day,)).fetchall()
    snaps = db.execute("select ts, json from snaps where day=? order by ts", (day,)).fetchall()
    if not runs: return None
    per = {}
    for ts, st in runs:
        for c in json.loads(st):
            p = per.setdefault(c["title"], {"title": c["title"], "runs": 0, "verified": 0, "checking": 0, "problem": 0, "first_problem": None})
            p["runs"] += 1; p[c["state"] if c["state"] in ("verified", "checking", "problem") else "checking"] += 1
            if c["state"] == "problem" and not p["first_problem"]: p["first_problem"] = datetime.fromtimestamp(ts, timezone.utc).strftime("%H:%M UTC")
    checks = []
    for p in per.values():
        p["worst"] = "problem" if p["problem"] else "checking" if p["checking"] else "verified"
        checks.append(p)
    first = json.loads(snaps[0][1]) if snaps else {}; last = json.loads(snaps[-1][1]) if snaps else {}
    keys = ["replay_blocks", "mismatches", "burned", "supply_solana", "lock", "staked", "genesis_stake", "outside_validators",
            "outside_stake", "bridged_to_acrux", "team_wallet", "price_usd"]
    rep = {"day": day, "what": "Acrux Eye daily report: the state of every front-page check through the day, and key figures at the first and last hourly read.",
           "runs": len(runs), "covered_from": datetime.fromtimestamp(runs[0][0], timezone.utc).strftime("%H:%M UTC"),
           "covered_to": datetime.fromtimestamp(runs[-1][0], timezone.utc).strftime("%H:%M UTC"),
           "all_verified_all_day": all(c["worst"] == "verified" for c in checks), "checks": checks,
           "figures_start": {k: first.get(k) for k in keys}, "figures_end": {k: last.get(k) for k in keys},
           "outside_tx_day": last.get("outside_tx_day"), "previous_report_sha256": prev_sha,
           "source": "https://acruxeye.com"}
    raw = (json.dumps(rep, indent=1, sort_keys=True) + "\n").encode()
    return raw

def main():
    os.makedirs(REPORTS, exist_ok=True)
    db = sqlite3.connect(DB, timeout=60)
    db.execute("create table if not exists runs(ts real primary key, day text, states text, n integer, verified integer)")
    db.execute("create table if not exists snaps(ts real primary key, day text, json text)")
    db.execute("create table if not exists reports(day text primary key, sha256 text, prev text, made real)")
    S = load("summary.json"); usage = load("usage.json", {})
    now = time.time()
    if not S or now - S.get("generated", 0) > 600:
        print("summary.json missing or older than 10 min; skipped this run", file=sys.stderr)
    else:
        st = [{"title": c["title"], "state": c["state"]} for c in S.get("checks", [])]
        db.execute("insert or replace into runs values(?,?,?,?,?)", (now, day_of(now), json.dumps(st), len(st), sum(c["state"] == "verified" for c in st)))
        last = db.execute("select max(ts) from snaps").fetchone()[0] or 0
        if now - last >= 3540:
            f = figures(S, usage)
            u_days = {d["day"]: d for d in (usage or {}).get("days", [])}
            f["outside_tx_day"] = (u_days.get(day_of(now)) or {}).get("outside_tx")
            db.execute("insert or replace into snaps values(?,?,?)", (now, day_of(now), json.dumps(f)))
        db.commit()
    # daily reports for finished days, once each, in order, chained by hash
    today = day_of(now)
    done = {d for (d,) in db.execute("select day from reports")}
    for (day,) in db.execute("select distinct day from runs where day<? order by day", (today,)).fetchall():
        if day in done: continue
        prev = db.execute("select sha256 from reports order by day desc limit 1").fetchone()
        raw = report_for(db, day, prev[0] if prev else None)
        if not raw: continue
        path = f"{REPORTS}/{day}.json"
        if os.path.exists(path):  # never overwrite a published report
            raw = open(path, "rb").read()
        else:
            write(path, None, raw)
        sha = hashlib.sha256(raw).hexdigest()
        db.execute("insert into reports values(?,?,?,?)", (day, sha, prev[0] if prev else None, now)); db.commit()
        print("report", day, sha)
    # site feed
    days = []
    for day, n, allv, runs, worst_n in db.execute(
            "select day, max(n), min(verified=n), count(*), min(verified) from runs group by day order by day"):
        days.append({"day": day, "checks": n, "all_verified": bool(allv), "runs": runs, "min_verified": worst_n,
                     "in_progress": day == today})
    reps = {d: s for d, s in db.execute("select day, sha256 from reports")}
    for d in days:
        d["sha256"] = reps.get(d["day"])
        if REPO_URL and d["sha256"]: d["github"] = f"{REPO_URL}/blob/main/reports/{d['day']}.json"
    snaps = [(ts, json.loads(j)) for ts, j in db.execute("select ts, json from snaps order by ts")]
    team = [(ts, f["team_wallet"]) for ts, f in snaps if f.get("team_wallet") is not None]
    changes = []
    for (t0, a), (t1, b) in zip(team, team[1:]):
        if abs(b - a) >= TEAM_MOVE:
            changes.append({"ts": t1, "what": "team_wallet", "delta": b - a, "now": b,
                            "text": f"Launch wallet (team) {'received' if b > a else 'sent out'} {abs(b - a)/1e6:.1f}M ACRUX within an hour."})
    for (t0, a), (t1, b) in zip(snaps, snaps[1:]):
        if a.get("outside_validators") is not None and b.get("outside_validators") is not None and b["outside_validators"] != a["outside_validators"]:
            changes.append({"ts": t1, "what": "outside_validators", "delta": b["outside_validators"] - a["outside_validators"], "now": b["outside_validators"],
                            "text": f"Outside validators went from {a['outside_validators']} to {b['outside_validators']}."})
    changes.sort(key=lambda c: c["ts"], reverse=True)
    team_first = team[0] if team else None
    team_now = team[-1][1] if team else None
    past = next((x for x in reversed(team) if x[0] <= now - 86400), None)
    out = {"generated": now, "record_starts": days[0]["day"] if days else None, "repo": REPO_URL or None, "days": days[-60:],
           "team_wallet": {"now": team_now, "read_at": team[-1][0] if team else None, "tracked_since": team_first[0] if team_first else None,
                           "at_start": team_first[1] if team_first else None,
                           "change_24h": (team_now - past[1]) if past and team_now is not None else None, "address": TEAM_OWNER},
           "changes": changes[:20]}
    write(DATA + "/history.json", out)
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import og_card
        og_card.render(S, out, DATA + "/og.png")
    except Exception as e:
        print("og card:", type(e).__name__, str(e)[:200], file=sys.stderr)

if __name__ == "__main__":
    main()
