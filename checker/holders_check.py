"""Top ACRUX holders on Solana (user replay, acrux-holders.timer every 10 min). Writes /opt/acrux-site/data/holders.json.

Reads the 20 largest ACRUX token accounts and the token's supply from Solana, then says what each holder is, from the chain
itself: the program that owns the holder's account (Streamflow = a lock, Raydium = a trading pool, the Acrux bridge program =
tokens backing ACRUX on Acrux), or a plain wallet. Known wallets checked earlier (the launch wallet) are named.
"""
import json, os, time, urllib.request

MINT = "7Evw4uxTxLGGEFEvXLUNYyc1J7PnFk9EYwTUFagARUX"
DEC = 6
FEED = "/opt/acrux-site/data/holders.json"
ENV = dict(l.strip().split("=", 1) for l in open("/opt/replay/.env") if "=" in l and not l.startswith("#"))
RPC = ENV["SOLANA_RPC"]; HOST = RPC.split("://")[-1].split("/")[0].split("?")[0]
PROGRAMS = {
    "strmRqUCoQUgGUan5YhzUZa6KqdzwX5L6FpUxfmKg5m": ("lock", "Team lock (Streamflow)"),
    "CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C": ("pool", "Raydium trading pool"),
    "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8": ("pool", "Raydium trading pool"),
    "LanMV9sAd7wArD4vJFi2qDdfnVhFxYSUg6eADduJ3uj": ("pool", "Raydium LaunchLab curve"),
    "EDm6HxGArNEgGfWRZwvj42f4euc9oPQWVUwUbkK3PEe5": ("bridge", "Acrux bridge (backs ACRUX on Acrux)"),
}
OWNERS = {  # holder addresses whose role was checked earlier on Solana
    "GpMZbSM2GgvTKHJirzeGfMFoaZ8UR2X7F4v8vHTvxFbL": ("pool", "Raydium trading pool"),
    "34X3gLEm2jnFp8WDX5DFMEcobbEEJAgYKP85Hw1eULLt": ("bridge", "Acrux bridge (backs ACRUX on Acrux)"),
    "G9Hx9dH8tNCKdL1FogM2Qsy493Hp6SrG6re1hxkq5aD6": ("team", "Launch wallet (team)"),
    "fynCVprFp5ByuirLjjZEn9dxvBNzx13nuYvb198QoCX": ("lock", "Team lock (Streamflow)"),
}
NOTES = {"lock": "Locked until 31 December 2029. The lock cannot be cancelled or moved.",
         "pool": "Tokens available for trading. Not owned by a person.",
         "bridge": "Held by the bridge while the same amount exists on Acrux."}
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

def main():
    supply = int(rpc("getTokenSupply", [MINT])["value"]["amount"])
    top = rpc("getTokenLargestAccounts", [MINT])["value"][:20]
    accs = rpc("getMultipleAccounts", [[t["address"] for t in top], {"encoding": "jsonParsed"}])["value"]
    owners = [a["data"]["parsed"]["info"]["owner"] if a else None for a in accs]
    oinfo = rpc("getMultipleAccounts", [[o for o in owners if o], {"encoding": "base64", "dataSlice": {"offset": 0, "length": 0}}])["value"]
    prog = dict(zip([o for o in owners if o], [x["owner"] if x else None for x in oinfo]))
    rows, groups = [], {}
    for rank, (t, owner) in enumerate(zip(top, owners), 1):
        amt = int(t["amount"])
        kind, label = OWNERS.get(owner) or OWNERS.get(t["address"]) or PROGRAMS.get(prog.get(owner)) or \
            (("wallet", "Wallet") if prog.get(owner) == "11111111111111111111111111111111" or prog.get(owner) is None else ("program", "Program account"))
        rows.append({"rank": rank, "holder": owner, "token_account": t["address"], "acrux": amt / 10 ** DEC,
                     "pct": round(amt / supply * 100, 3), "kind": kind, "label": label, "note": NOTES.get(kind),
                     "solscan": f"https://solscan.io/account/{owner or t['address']}"})
        groups[kind] = groups.get(kind, 0) + amt
    free10 = sum([r["acrux"] for r in rows if r["kind"] in ("wallet", "team", "program")][:10])
    out = {"supply": supply / 10 ** DEC, "burned": 1_000_000_000 - supply / 10 ** DEC, "top": rows,
           "by_kind_pct": {k: round(v / supply * 100, 2) for k, v in groups.items()},
           "top10_wallets_pct": round(free10 * 10 ** DEC / supply * 100, 2),
           "method": "Read from Solana every 10 minutes: the 20 largest ACRUX accounts and the supply. Each holder is named by the "
                     "program that controls it (a lock, a trading pool, the Acrux bridge) or as a wallet. Percentages are of the "
                     "current supply, after burns. The ten largest wallets exclude the lock, pools and the bridge.",
           "generated": int(time.time())}
    with open(FEED + ".tmp", "w") as f: json.dump(out, f, separators=(",", ":"))
    os.replace(FEED + ".tmp", FEED)
    for r in rows[:8]: print(r["rank"], r["label"], f'{r["acrux"]:,.0f}', f'{r["pct"]}%', (r["holder"] or "")[:6])
    print("by kind", out["by_kind_pct"], "| top10 wallets", out["top10_wallets_pct"], "%")

if __name__ == "__main__":
    main()
