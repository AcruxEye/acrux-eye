"""Solana anchor check (user replay, acrux-anchor.timer every 15 min).

Acrux's bridge program on Solana (EDm6HxGArNEgGfWRZwvj42f4euc9oPQWVUwUbkK3PEe5) receives, once per Acrux epoch, a
`post_cblock(hash, outbox_root, preimage)`; the program checks hash == sha256(preimage || outbox_root), and later
`attest_cblock` transactions carry the validators' ed25519 votes on that hash, verified by Solana itself. The preimage is
bincode (cblock, parent, accepted slots, end-state hash as 64 hex chars, lane hashes) - see cblock_format.rs.

This script reads every such post from Solana, re-checks the hash, extracts the end-state hash, notes the attestations and
hand-off that followed, and compares the state with what OUR verifier computed for that cblock (verify_follow.py records
the state after each cblock's last slot in /opt/replay/net/verify.db). A match ties our independent re-execution to a
public, signed, timestamped record that cannot be changed later.

What it shows: the history our node re-executes is the one the validators signed on Solana at the time.
What it does not: who the validators are (the team's, as of 1 Dec); the follower prints a 48-bit prefix of each state
hash, so the comparison is on that prefix (a false match is about 1 in 280 trillion).
Writes /opt/acrux-site/data/anchor.json.
"""
import hashlib, json, os, re, sqlite3, time, urllib.request

PROG = "EDm6HxGArNEgGfWRZwvj42f4euc9oPQWVUwUbkK3PEe5"
DB = "/opt/replay/net/verify.db"
FEED = "/opt/acrux-site/data/anchor.json"
EPOCH_SLOTS = 432000
ENV = dict(l.strip().split("=", 1) for l in open("/opt/replay/.env") if "=" in l and not l.startswith("#"))
RPC = ENV["SOLANA_RPC"]; HOST = RPC.split("://")[-1].split("/")[0].split("?")[0]
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
DISC = {hashlib.sha256(f"global:{n}".encode()).digest()[:8]: n for n in ("post_cblock", "attest_cblock", "hand_off", "close_cblock")}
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

def b58d(s):
    n = 0
    for ch in s: n = n * 58 + B58.index(ch)
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return b"\0" * (len(s) - len(s.lstrip("1"))) + b

def schema(db):
    db.execute("pragma journal_mode=wal")
    db.execute("create table if not exists cstate(cblock integer primary key, last_slot integer, state12 text, ts integer)")
    db.execute("""create table if not exists anchors(cblock integer primary key, posted_at integer, sig text, hash text, state text,
                  preimage_ok integer, attests integer default 0, handoff integer default 0, own_state12 text, own_match integer)""")
    db.execute("create table if not exists bridge_txs(sig text primary key, block_time integer, kind text, cblock_hash text)")

def scan(db):
    """Read new bridge-program transactions (newest first, until one we have)."""
    known = {s for (s,) in db.execute("select sig from bridge_txs")}
    before, new = None, []
    while True:
        p = {"limit": 1000}; p.update({"before": before} if before else {})
        batch = rpc("getSignaturesForAddress", [PROG, p])
        fresh = [s for s in batch if s["signature"] not in known]
        new += fresh
        if len(fresh) < len(batch) or len(batch) < 1000: break
        before = batch[-1]["signature"]
    for s in reversed(new):
        if s.get("err"): db.execute("insert or ignore into bridge_txs values(?,?,?,?)", (s["signature"], s.get("blockTime"), "failed", None)); continue
        t = rpc("getTransaction", [s["signature"], {"maxSupportedTransactionVersion": 1, "encoding": "json"}])
        keys = t["transaction"]["message"]["accountKeys"] + [k for v in (t["meta"].get("loadedAddresses") or {}).values() for k in v]
        kind, chash = "other", None
        for ix in t["transaction"]["message"]["instructions"]:
            if keys[ix["programIdIndex"]] != PROG: continue
            d = b58d(ix["data"]); kind = DISC.get(d[:8], "other")
            if kind == "post_cblock":
                h, ob = d[8:40], d[40:72]; n = int.from_bytes(d[72:76], "little"); pre = d[76:76 + n]
                m = re.search(rb"\x40\x00\x00\x00\x00\x00\x00\x00([0-9a-f]{64})", pre)
                cb = int.from_bytes(pre[:8], "little"); chash = h.hex()
                db.execute("insert or ignore into anchors(cblock, posted_at, sig, hash, state, preimage_ok) values(?,?,?,?,?,?)",
                           (cb, s.get("blockTime"), s["signature"], chash, m.group(1).decode() if m else None,
                            int(hashlib.sha256(pre + ob).digest() == h)))
        db.execute("insert or ignore into bridge_txs values(?,?,?,?)", (s["signature"], s.get("blockTime"), kind, chash))
    db.commit()
    return len(new)

def main():
    db = sqlite3.connect(DB, timeout=30); schema(db)
    n_new = scan(db)
    # attestations and hand-off: the attest/hand-off transactions that follow a post within 10 minutes (they come in one burst)
    for cb, t0 in db.execute("select cblock, posted_at from anchors").fetchall():
        a = db.execute("select count(*) from bridge_txs where kind='attest_cblock' and block_time between ? and ?", (t0, t0 + 600)).fetchone()[0]
        h = db.execute("select count(*) from bridge_txs where kind='hand_off' and block_time between ? and ?", (t0, t0 + 600)).fetchone()[0]
        db.execute("update anchors set attests=?, handoff=? where cblock=?", (a, int(h > 0), cb))
    # compare with our own node
    for cb, state in db.execute("select cblock, state from anchors where own_match is null").fetchall():
        r = db.execute("select state12 from cstate where cblock=?", (cb,)).fetchone()
        if r: db.execute("update anchors set own_state12=?, own_match=? where cblock=?", (r[0], int(bool(state) and state.startswith(r[0])), cb))
    db.commit()
    rows = db.execute("select cblock, posted_at, sig, hash, state, preimage_ok, attests, handoff, own_state12, own_match from anchors order by cblock").fetchall()
    first_own = db.execute("select min(cblock), max(cblock), count(*) from cstate").fetchone()
    last = rows[-1] if rows else None
    try: vf = json.load(open("/opt/acrux-site/data/verify.json"))
    except Exception: vf = {}
    nxt = None
    if last:
        ep = last[0] * 4 // EPOCH_SLOTS + 1; target = ep * EPOCH_SLOTS + EPOCH_SLOTS // 2
        rate = 1000 / 56.5
        if vf.get("last_slot"): nxt = {"epoch": ep, "around_slot": target, "eta_unix": int(time.time() + max(target - vf["last_slot"], 0) / rate)}
    compared = [r for r in rows if r[9] is not None]
    feed = {"anchors_on_solana": len(rows), "all_preimages_consistent": all(r[5] for r in rows),
            "all_carry_state": all(r[4] for r in rows), "all_attested": all(r[6] > 0 for r in rows),
            "compared_with_our_node": len(compared), "matches": sum(r[9] for r in compared), "mismatches": sum(1 for r in compared if not r[9]),
            "our_node_records": {"from_cblock": first_own[0], "to_cblock": first_own[1], "count": first_own[2]},
            "latest": dict(zip(("cblock", "posted_at", "solana_tx", "hash", "state", "preimage_ok", "attest_txs", "handoff", "our_state12", "our_match"), last)) if last else None,
            "comparisons": [{"cblock": r[0], "posted_at": r[1], "solana_tx": r[2], "state12": (r[4] or "")[:12], "ours": r[8], "match": bool(r[9])} for r in compared][-20:],
            "next_expected": nxt, "new_bridge_txs_this_run": n_new, "generated": int(time.time()),
            "method": "Once per Acrux epoch the bridge posts a cblock to Solana; Solana's program checks its hash against the preimage, "
                      "which contains the chain's end state, and verifies the validators' signed votes on that hash. Our node, which "
                      "re-executes every live slot from Acrux's published source, records the state it computed for each cblock; each "
                      "new Solana anchor is compared with it. A match means the history we re-executed is the one the validators signed "
                      "publicly on Solana at the time. The validators themselves are still the team's (1 Dec 2026)."}
    with open(FEED + ".tmp", "w") as f: json.dump(feed, f, separators=(",", ":"))
    os.replace(FEED + ".tmp", FEED)
    # keep 4 days of our own per-cblock states (about 1.5 million rows)
    db.execute("delete from cstate where ts < ?", (int(time.time()) - 4 * 86400,)); db.commit()
    print(f"{time.strftime('%m-%d %H:%M')} anchors {len(rows)} | new bridge txs {n_new} | compared {len(compared)}, mismatches {feed['mismatches']}")

if __name__ == "__main__":
    main()
