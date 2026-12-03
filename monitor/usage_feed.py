"""Acrux use, by day (user monitor, acrux-usage.timer every 30 min). Writes /opt/acrux-site/data/usage.json from monitor.db:
- outside_use: transactions from outside users per hour, as Acrux's own RPC reports them (getOutsideUse, read hourly by collect.py)
- supply: ACRUX bridged to Acrux (circulating on Acrux), hourly
- validators: outside validators and their stake, hourly
"""
import json, os, sqlite3, time
os.umask(0o002)
DB = "/opt/acrux-monitor/monitor.db"; OUT = "/opt/acrux-site/data/usage.json"
db = sqlite3.connect("file:%s?mode=ro" % DB, uri=True, timeout=30)
now = time.time()
days = {}
for day, tx, payers, hours in db.execute("select substr(hour,1,10), sum(transactions), max(fee_payers), count(*) from outside_use group by 1 order by 1"):
    days.setdefault(day, {"day": day})["outside_tx"] = tx or 0; days[day]["outside_payers_max_hour"] = payers or 0; days[day]["hours_read"] = hours
for day, circ, burned in db.execute("select date(ts,'unixepoch'), circulating, fee_burned from supply s where ts=(select max(ts) from supply where date(ts,'unixepoch')=date(s.ts,'unixepoch')) order by ts"):
    days.setdefault(day, {"day": day})["bridged_end"] = circ; days[day]["gas_burned_total_end"] = burned
for day, outside, ostake, total, voting, gen in db.execute(
        "select date(ts,'unixepoch'), outside, outside_stake, total_stake, voting, genesis from validators v where ts=(select max(ts) from validators where date(ts,'unixepoch')=date(v.ts,'unixepoch')) order by ts"):
    d = days.setdefault(day, {"day": day}); d.update({"outside_validators_end": outside, "outside_stake_end": ostake, "staked_end": total, "validators_end": (voting or 0)})
cut = time.strftime("%Y-%m-%dT%H", time.gmtime(now - 86400))
tx24 = db.execute("select coalesce(sum(transactions),0), count(*) from outside_use where hour>=?", (cut,)).fetchone()
cut7 = time.strftime("%Y-%m-%dT%H", time.gmtime(now - 7 * 86400))
tx7 = db.execute("select coalesce(sum(transactions),0), count(*) from outside_use where hour>=?", (cut7,)).fetchone()
first = db.execute("select min(hour) from outside_use").fetchone()[0]
circ = db.execute("select circulating, ts from supply order by ts desc limit 1").fetchone()
circ7 = db.execute("select circulating from supply where ts<=? order by ts desc limit 1", (now - 7 * 86400,)).fetchone()
out = {"generated": now, "outside_tx_24h": tx24[0], "hours_read_24h": tx24[1], "outside_tx_7d": tx7[0], "hours_read_7d": tx7[1],
       "outside_tx_since": first, "outside_tx_total": db.execute("select coalesce(sum(transactions),0) from outside_use").fetchone()[0],
       "circulating_now": circ[0] if circ else None, "circulating_7d_ago": circ7[0] if circ7 else None,
       "days": [days[k] for k in sorted(days)][-60:]}
tmp = OUT + ".tmp"
with open(tmp, "w") as f: json.dump(out, f, separators=(",", ":"))
os.replace(tmp, OUT)
