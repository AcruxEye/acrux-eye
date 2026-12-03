"""ACRUX staking, read from the Acrux chain (user replay, acrux-stake.timer every 10 min). Writes /opt/acrux-site/data/stake.json.

Reads Acrux's public RPC (getEpochInfo, getVoteAccounts, getValidatorEarnings) and the Hub Registry (api /v1/hubs): every
validator's active stake, whether it is a genesis validator (set at launch) or an outside one, its hub, and what validators
earned in fees. Acrux pays no staking rewards: no new ACRUX is created and fees go to the validators whose blocks carry them.
Earnings of finished epochs are cached in /opt/replay/net/stake-cache.json so each run asks only for new epochs.
"""
import json, os, time, urllib.request

RPC, API = "https://rpc.acrux.computer", "https://api.acrux.computer/v1/hubs"
FEED, CACHE, HOLDERS = "/opt/acrux-site/data/stake.json", "/opt/replay/net/stake-cache.json", "/opt/acrux-site/data/holders.json"
OPEN_EPOCH = 12          # staking opened at the first slot of epoch 12 (docs: Stake ACRUX)
LAMPORTS = 1e9
os.umask(0o002)


def rpc(method, params=None):
    body = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None: body["params"] = params
    for i in range(3):
        try:
            j = json.loads(urllib.request.urlopen(urllib.request.Request(RPC, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "User-Agent": "acrux-eye"}), timeout=20).read())
            if "error" in j: raise RuntimeError(str(j["error"])[:120])
            return j["result"]
        except Exception as e:
            if i == 2: raise
            time.sleep(3)


def main():
    ei = rpc("getEpochInfo"); epoch = ei["epoch"]
    va = rpc("getVoteAccounts")
    hubs = json.loads(urllib.request.urlopen(urllib.request.Request(API, headers={"User-Agent": "acrux-eye"}), timeout=20).read()).get("items", [])
    kind, hub_of = {}, {}
    for h in hubs:
        for m in h.get("members", []):
            kind[m["identity"]] = "genesis" if m.get("validatorKind") == "genesis" else "outside"
            hub_of[m["identity"]] = h.get("code")
    vals = []
    for state in ("current", "delinquent"):
        for v in va.get(state, []):
            ident = v["nodePubkey"]
            vals.append({"identity": ident, "vote": v["votePubkey"], "kind": kind.get(ident, "outside"), "hub": hub_of.get(ident),
                         "stake": v["activatedStake"] / LAMPORTS, "commission": v.get("commission"), "delinquent": state == "delinquent"})
    total = sum(v["stake"] for v in vals) or 1
    for v in vals: v["pct"] = round(v["stake"] / total * 100, 3)
    vals.sort(key=lambda v: (-v["stake"], v["identity"]))
    gen = [v for v in vals if v["kind"] == "genesis"]; out_ = [v for v in vals if v["kind"] != "genesis"]
    # fees earned by validators, per finished epoch (cached) plus the epoch in progress
    try: cache = json.load(open(CACHE))
    except Exception: cache = {}
    def earned(e):
        rows = (rpc("getValidatorEarnings", {"epoch": e}) or {}).get("rows", [])
        return sum(int(r.get("base", 0)) + int(r.get("priority", 0)) + int(r.get("inclusion", 0)) for r in rows) / LAMPORTS
    for e in range(OPEN_EPOCH, epoch):
        if str(e) not in cache:
            try: cache[str(e)] = earned(e)
            except Exception as ex: print("earnings", e, str(ex)[:80]); break
    with open(CACHE + ".tmp", "w") as f: json.dump(cache, f)
    os.replace(CACHE + ".tmp", CACHE)
    try: now_e = earned(epoch)
    except Exception: now_e = None
    last = epoch - 1
    try: supply = json.load(open(HOLDERS)).get("supply")
    except Exception: supply = None
    out = {"epoch": epoch, "epoch_pct": round(ei["slotIndex"] / ei["slotsInEpoch"] * 100, 1), "slot": ei["absoluteSlot"],
           "total": total, "pct_of_supply": round(total / supply * 100, 3) if supply else None,
           "genesis": {"n": len(gen), "stake": sum(v["stake"] for v in gen)}, "outside": {"n": len(out_), "stake": sum(v["stake"] for v in out_)},
           "validators": vals,
           "hubs": [{"code": h.get("code"), "region": h.get("region"), "members": len(h.get("members", [])),
                     "outside_members": sum(1 for m in h.get("members", []) if m.get("validatorKind") != "genesis"),
                     "stake": sum(int(m.get("stake", 0)) for m in h.get("members", [])) / LAMPORTS} for h in hubs],
           "fees": {"last_epoch": last, "last_epoch_acrux": cache.get(str(last)), "this_epoch_acrux": now_e,
                    "since_open_acrux": sum(cache.get(str(e), 0) for e in range(OPEN_EPOCH, epoch)) + (now_e or 0), "epochs": epoch - OPEN_EPOCH + 1,
                    "complete": all(str(e) in cache for e in range(OPEN_EPOCH, epoch)) and now_e is not None},          # False if any epoch could not be read
           "method": "Read from Acrux's public RPC and Hub Registry every 10 minutes: each validator's active stake (getVoteAccounts), its hub and "
                     "whether it was set at launch (genesis) or joined later, and the fees validators earned (getValidatorEarnings). "
                     "Acrux has no staking rewards; fees are all validators earn.",
           "generated": int(time.time())}
    with open(FEED + ".tmp", "w") as f: json.dump(out, f, separators=(",", ":"))
    os.replace(FEED + ".tmp", FEED)
    print(f"epoch {epoch} ({out['epoch_pct']}%) | {len(vals)} validators ({len(gen)} genesis, {len(out_)} outside) | staked {total:,.0f} ACRUX"
          f" | outside {out['outside']['stake']:,.2f} | fees since open {out['fees']['since_open_acrux']:.6f} ACRUX")


if __name__ == "__main__":
    main()
