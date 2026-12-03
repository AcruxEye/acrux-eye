"""Permanent live-chain verifier (user replay, service acrux-verify). Runs our own source build of `acrux node follow`
(v0.4.38 tag, with the original genesis programs from the refreshed release of 1 Dec) against the live gateway and turns its
one-line-per-slot output into /opt/acrux-site/data/verify.json every 30 s: slots re-executed, mismatches, which proposers'
blocks were agreed, and when it started. Any line that is not a match is kept in /opt/replay/net/verify-mismatch.log.
The follower restarts from the gateway's newest snapshot if it exits; each restart is counted.

What this proves: every finalized slot the network publishes decrypts, merges and re-executes on our machine to the same
state hash. What it does not prove: who runs the proposers, or that the starting snapshot is honest (it comes from the
gateway; its hash is checked against the network's own record, not against an independent source).
"""
import json, os, re, sqlite3, subprocess, threading, time
from collections import Counter

# Per-cblock end states (state after the last re-executed slot of each 4-slot cblock), for anchor_check.py to compare with
# the cblocks Acrux posts to Solana. Only states that matched the network are recorded.
SDB = sqlite3.connect("/opt/replay/net/verify.db", timeout=30)
SDB.execute("pragma journal_mode=wal")
SDB.execute("create table if not exists cstate(cblock integer primary key, last_slot integer, state12 text, ts integer)")
pending, last_flush = [], time.time()

def record(cb, slot, state):
    global last_flush
    if cb is not None: pending.append((cb, slot, state, int(time.time())))
    if pending and (len(pending) >= 500 or time.time() - last_flush > 30):
        try:
            SDB.executemany("insert or replace into cstate values(?,?,?,?)", pending); SDB.commit(); pending.clear()
        except sqlite3.Error:
            pass
        last_flush = time.time()

CUR = "/opt/replay/verifier/current"          # set by release_watch.py: release bundle + our own build as acrux-own

def target():
    """(binary, working dir, label): the current verified bundle if there is one, else the original source checkout."""
    if os.path.exists(f"{CUR}/acrux-own"):
        b = os.path.realpath(CUR); return f"{b}/acrux-own", b, os.path.basename(os.path.dirname(os.path.dirname(b)))
    return "/opt/replay/acrux/node/target/release/acrux", "/opt/replay/acrux", "v0.4.38 (source checkout)"
OUT = "/opt/acrux-site/data/verify.json"
BAD = "/opt/replay/net/verify-mismatch.log"
os.umask(0o002)
SLOT = re.compile(r"^slot (\d+) re-executed\s+agreed \[([\d,\s]*)\]\s+state (\w+) (\w+)")
st = {"started": int(time.time()), "restarts": -1, "slots_checked": 0, "mismatches": 0, "other_lines": 0, "last_slot": None,
      "last_match_at": None, "first_slot": None, "agreed": Counter(), "boot": None}
lock = threading.Lock()
try:          # keep the running totals across restarts (a restart used to reset the public counter)
    _old = json.load(open(OUT))
    for k in ("started", "slots_checked", "mismatches", "other_lines", "first_slot"):
        if _old.get(k) is not None: st[k] = _old[k]
    st["agreed"] = Counter(_old.get("agreed") or {}); st["restarts"] = int(_old.get("restarts") or 0)
except Exception:
    pass

def writer():
    while True:
        time.sleep(30)
        with lock:
            d = dict(st); d["agreed"] = dict(st["agreed"]); d["generated"] = int(time.time())
        d["method"] = ("Our own build of Acrux's published source (tag v0.4.38) follows the live network: for every finalized slot "
                       "it checks the proposers' signed commitments, decrypts and merges their blocks, re-executes them, and compares "
                       "the resulting state hash with the network's. The starting snapshot comes from Acrux's gateway and is checked "
                       "against the network's own record. 'agreed' counts which of the three proposers' blocks went into each slot.")
        try:
            with open(OUT + ".tmp", "w") as f: json.dump(d, f, separators=(",", ":"))
            os.replace(OUT + ".tmp", OUT)
        except Exception:
            pass

def watch_switch(p, cwd):
    """Stop the follower when the release watcher switches `current` to a new bundle; the main loop restarts on it."""
    while p.poll() is None:
        time.sleep(60)
        if target()[1] != cwd:
            p.terminate(); return

threading.Thread(target=writer, daemon=True).start()
while True:
    binary, cwd, label = target()
    with lock:
        st["restarts"] += 1; st["version"] = label
    p = subprocess.Popen([binary, "node", "follow", "https://rpc.acrux.computer", "--genesis", "chain/genesis/acrux-net.json"],
                         cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    threading.Thread(target=watch_switch, args=(p, cwd), daemon=True).start()
    cur = None                                          # (cblock, last slot, state) of the cblock in progress
    for line in p.stdout:
        line = line.strip(); m = SLOT.match(line)
        if m and m.group(4) == "matches":
            s, cb = int(m.group(1)), int(m.group(1)) // 4
            if cur and cur[0] != cb: record(*cur)       # previous cblock complete: its last slot's state is its end state
            cur = (cb, s, m.group(3))
        elif not m and line.startswith("from cblock"):
            cur = None
        with lock:
            if m:
                slot, agreed, verdict = int(m.group(1)), m.group(2).replace(" ", ""), m.group(4)
                st["slots_checked"] += 1; st["last_slot"] = slot; st["first_slot"] = st["first_slot"] or slot
                st["agreed"][agreed] += 1
                if verdict == "matches": st["last_match_at"] = int(time.time())
                else:
                    st["mismatches"] += 1
                    with open(BAD, "a") as f: f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")
            elif line.startswith("from cblock"):
                st["boot"] = line[:160]
            elif line and not line.startswith("The configured gateway"):
                st["other_lines"] += 1
                with open(BAD, "a") as f: f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} OTHER {line[:300]}\n")
    p.wait(); time.sleep(15)
