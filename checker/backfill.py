"""One-time backfill: random blocks from the last 24 hours, so the 24 h figures start complete (user replay).
usage: backfill.py solana|ethereum|bnb N"""
import os, random, sys, time
chain, n = sys.argv[1], int(sys.argv[2])
sys.path.insert(0, "/opt/replay/checker")
if chain == "solana":
    sys.argv = ["sample_net.py", "--import-only"]
    src = open("/opt/replay/checker/sample_net.py").read()
    src = src.split('if "--report" in sys.argv')[0]                  # functions and setup only, no main loop
    g = {"__name__": "backfill"}; exec(compile(src, "sample_net.py", "exec"), g)
    # the process() function is defined after the --report line; pull it in too
    full = open("/opt/replay/checker/sample_net.py").read()
    a = full.index("FOUND = [0]"); b = full.index('if "--continuous" in sys.argv:')
    exec(compile(full[a:b], "sample_net.py", "exec"), g)
    rpc, process, db = g["rpc"], g["process"], g["db"]
    head = rpc("getSlot", [{"commitment": "finalized"}]); slot_s = 0.2145; span = int(86400 / slot_s)
    done = 0
    for i in range(n):
        slot = head - random.randint(100, span)
        try:
            r = process(slot)
            ts = time.time() - (head - slot) * slot_s
            db.execute("update blocks set ts=? where slot=?", (ts, slot)); db.commit(); done += 1
        except Exception as e:
            print("err", str(e)[:100], flush=True)
        if i % 50 == 0: print(chain, i, flush=True)
    print(chain, "done", done, flush=True)
else:
    import evm_sandwich as E
    head = int(E.rpc(chain, "eth_blockNumber", []), 16)
    h0 = E.rpc(chain, "eth_getBlockByNumber", [hex(head), False]); h1 = E.rpc(chain, "eth_getBlockByNumber", [hex(head - 5000), False])
    rate = 5000 / (int(h0["timestamp"], 16) - int(h1["timestamp"], 16)); span = int(86400 * rate)
    print(chain, "blocks per second", round(rate, 3), flush=True)
    done = 0
    for i in range(n):
        num = head - random.randint(60, span)
        try:
            blk = E.rpc(chain, "eth_getBlockByNumber", [hex(num), False]); rc = E.rpc(chain, "eth_getBlockReceipts", [hex(num)])
            ts = int(blk["timestamp"], 16); found = E.find(chain, num, ts, rc)
            E.db.execute("insert or replace into blocks values(?,?,?,?,1)", (chain, num, ts, len(rc)))
            E.db.executemany("insert or replace into sandwiches values(?,?,?,?,?,?,?,?,?,?)", found); E.db.commit(); done += 1
        except Exception as e:
            print("err", str(e)[:100], flush=True)
        if i % 50 == 0: print(chain, i, flush=True)
    print(chain, "done", done, flush=True)
