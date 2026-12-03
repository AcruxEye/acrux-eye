"""Buyback verifier (user replay, acrux-buyback.timer every 30 min). Writes /opt/acrux-site/data/buyback.json.

Acrux publishes every buyback step at https://api.acrux.computer/v1/buyback (claim of launch fees, swap of SOL to ACRUX, burn),
each with its Solana signature, and burn totals at /v1/burn. Each logged step is fetched from Solana once and checked:
the transaction succeeded, it was signed by the published buyback wallet, and its amount matches the log
(claim: SOL received; swap: ACRUX received; burn: ACRUX burned from the ACRUX mint). The logged burn total is compared with
the fall in the token's supply, read from Solana. Results are kept in /opt/replay/net/verify.db (table buyback).
The API's text is untrusted: only numbers and signatures are read, and every number shown as verified comes from Solana.
"""
import datetime, json, os, sqlite3, time, urllib.request

MINT = "7Evw4uxTxLGGEFEvXLUNYyc1J7PnFk9EYwTUFagARUX"
START_SUPPLY = 1_000_000_000
API = "https://api.acrux.computer/v1"
DB = "/opt/replay/net/verify.db"; FEED = "/opt/acrux-site/data/buyback.json"
ENV = dict(l.strip().split("=", 1) for l in open("/opt/replay/.env") if "=" in l and not l.startswith("#"))
RPC = ENV["SOLANA_RPC"]; HOST = RPC.split("://")[-1].split("/")[0].split("?")[0]
os.umask(0o002)

def rpc(m, p):
    for i in range(3):
        try:
            j = json.loads(urllib.request.urlopen(urllib.request.Request(RPC, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": p}).encode(),
                                                                      headers={"Content-Type": "application/json"}), timeout=30).read())
            if "error" in j: raise RuntimeError(str(j["error"])[:100])
            return j["result"]
        except Exception as e:
            if i == 2: raise RuntimeError(str(e).replace(RPC, HOST)[:150])
            time.sleep(3)

def api(path):
    return json.loads(urllib.request.urlopen(urllib.request.Request(API + path, headers={"User-Agent": "acrux-monitor"}), timeout=20).read(3_000_000))

def check(row, wallet):
    """(ok, what the chain shows, problem) for one logged step."""
    t = rpc("getTransaction", [row["signature"], {"maxSupportedTransactionVersion": 1, "encoding": "jsonParsed"}])
    if not t: return 0, None, "not found on Solana"
    keys = t["transaction"]["message"]["accountKeys"]
    signers = [k["pubkey"] for k in keys if k.get("signer")]
    if t["meta"]["err"] is not None: return 0, None, "transaction failed on Solana"
    if wallet not in signers: return 0, None, "not signed by the buyback wallet"
    i = [k["pubkey"] for k in keys].index(wallet)
    sol = (t["meta"]["postBalances"][i] - t["meta"]["preBalances"][i]) / 1e9
    pre = sum(int(b["uiTokenAmount"]["amount"]) for b in t["meta"].get("preTokenBalances", []) if b["mint"] == MINT and b.get("owner") == wallet)
    post = sum(int(b["uiTokenAmount"]["amount"]) for b in t["meta"].get("postTokenBalances", []) if b["mint"] == MINT and b.get("owner") == wallet)
    ins = t["transaction"]["message"]["instructions"] + [x for g in t["meta"].get("innerInstructions", []) for x in g["instructions"]]
    burned = sum(int((x["parsed"]["info"].get("amount") or x["parsed"]["info"].get("tokenAmount", {}).get("amount") or 0))
                 for x in ins if isinstance(x.get("parsed"), dict) and str(x["parsed"].get("type", "")).startswith("burn")
                 and x["parsed"]["info"].get("mint") == MINT)
    a, lam, tok = row["action"], int(row.get("lamports") or 0), int(row.get("tokenAmount") or 0)
    if a == "claim":
        seen = {"sol_received": round(sol, 9)}
        ok = abs(sol * 1e9 - lam) <= 100_000            # the wallet pays the network fee in the same transaction
    elif a == "swap":
        seen = {"acrux_received": (post - pre) / 1e6, "sol_spent": round(-sol, 9)}
        ok = post - pre == tok and -sol * 1e9 >= lam * 0.99
    elif a == "burn":
        seen = {"acrux_burned": burned / 1e6}
        ok = burned == tok and tok > 0
    else:
        return 0, None, f"unknown step '{str(a)[:20]}'"
    return int(ok), seen, None if ok else "amount differs from the log"

def main():
    db = sqlite3.connect(DB, timeout=30)
    db.execute("pragma journal_mode=wal")
    db.execute("""create table if not exists buyback(sig text primary key, action text, logged_at text, lamports integer, token_amount integer,
                  ok integer, seen text, problem text, checked_at integer)""")
    b = api("/buyback"); wallet = b["wallet"]
    done = {s for (s,) in db.execute("select sig from buyback")}
    new = 0
    for row in b.get("rows") or []:
        sig = row.get("signature")
        if not sig or sig in done: continue
        try: ok, seen, prob = check(row, wallet)
        except Exception as e: ok, seen, prob = 0, None, "could not read: " + str(e)[:80]
        if prob and prob.startswith("could not read"): continue            # try again next run
        db.execute("insert into buyback values(?,?,?,?,?,?,?,?,?)", (sig, row.get("action"), row.get("createdAt"), int(row.get("lamports") or 0),
                   int(row.get("tokenAmount") or 0), ok, json.dumps(seen), prob, int(time.time()))); new += 1
    db.commit()
    supply = float(rpc("getTokenSupply", [MINT])["value"]["uiAmountString"])
    tot = b.get("totals") or {}
    logged_burned = int(tot.get("acruxBurned") or 0) / 1e6
    by = {a: dict(zip(("checked", "ok"), r)) for a, *r in db.execute("select action, count(*), sum(ok) from buyback group by action")}
    bad = [dict(zip(("sig", "action", "problem"), r)) for r in db.execute("select sig, action, problem from buyback where ok=0 order by checked_at desc limit 20")]
    sums = db.execute("""select sum(case when action='burn' and ok=1 then token_amount end), sum(case when action='swap' and ok=1 then lamports end),
                         sum(case when action='claim' and ok=1 then lamports end), min(logged_at) from buyback""").fetchone()
    recent = []
    for sig, action, at, lam, tok, ok, seen in db.execute("select sig, action, logged_at, lamports, token_amount, ok, seen from buyback order by logged_at desc limit 25"):
        recent.append({"time": at, "step": action, "ok": bool(ok), "sol": round(lam / 1e9, 6) if lam else None, "acrux": tok / 1e6 if tok else None,
                       "chain_shows": json.loads(seen) if seen else None, "solscan": f"https://solscan.io/tx/{sig}"})
    now = datetime.datetime.now(datetime.timezone.utc)
    windows = {}
    for name, hours in (("24h", 24), ("7d", 168), ("all", None)):
        since = (now - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S") if hours else ""
        b_, c_, n_ = db.execute("""select coalesce(sum(case when action='burn' then token_amount end),0), coalesce(sum(case when action='claim' then lamports end),0),
                                   count(*) from buyback where ok=1 and logged_at >= ?""", (since,)).fetchone()
        windows[name] = {"acrux_burned": b_ / 1e6, "sol_fees_claimed": c_ / 1e9, "steps": n_}
    try: fee_burned = float(((api("/burn") or {}).get("totals") or {}).get("baseFeeBurnBaseUnits") or 0) / 1e6
    except Exception: fee_burned = None
    feed = {"recent": recent, "windows": windows, "gas_fee_burned_reported": fee_burned, "wallet": wallet, "steps_checked": sum(v["checked"] for v in by.values()), "steps_ok": sum(v["ok"] or 0 for v in by.values()),
            "by_step": by, "problems": bad, "checked_since": sums[3],
            "verified_since_tracking": {"acrux_burned": (sums[0] or 0) / 1e6, "sol_swapped": (sums[1] or 0) / 1e9, "sol_claimed": (sums[2] or 0) / 1e9},
            "logged_totals": {"sol_claimed": int(tot.get("claimedLamports") or 0) / 1e9, "sol_swapped": int(tot.get("swappedLamports") or 0) / 1e9,
                              "acrux_bought": int(tot.get("acruxBought") or 0) / 1e6, "acrux_burned": logged_burned},
            "supply_now": supply, "supply_drop": START_SUPPLY - supply,
            "logged_burns_explain_pct": round(logged_burned / (START_SUPPLY - supply) * 100, 2) if supply < START_SUPPLY else None,
            "share_of_fees_to_buyback_pct": round(int(tot.get("swappedLamports") or 0) / int(tot.get("claimedLamports") or 1) * 100, 1),
            "new_this_run": new, "generated": int(time.time()),
            "method": "Each step Acrux logs (claim of launch fees, swap to ACRUX, burn) is fetched from Solana and checked: it succeeded, it was "
                      "signed by the published buyback wallet, and its amount matches the log. The logged burn total is compared with the fall "
                      "in ACRUX's supply on Solana. Per Acrux's docs, all fees went to buybacks before the token graduated and a fifth after; "
                      "the rest stays with the launch wallet."}
    with open(FEED + ".tmp", "w") as f: json.dump(feed, f, separators=(",", ":"))
    os.replace(FEED + ".tmp", FEED)
    print(f"{time.strftime('%m-%d %H:%M')} buyback: new {new} | checked {feed['steps_checked']} ok {feed['steps_ok']} | burns explain {feed['logged_burns_explain_pct']}% of supply drop")

if __name__ == "__main__":
    main()
