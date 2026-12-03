# Acrux Eye

The code behind [acruxeye.com](https://acruxeye.com): an independent, read-only check of the
[Acrux](https://acrux.computer) chain, plus a daily record of the results.

Acrux Eye is not made, paid for or approved by the Acrux team. It is run by
[@ck05203](https://x.com/ck05203), who holds ACRUX. Nothing here is investment advice.
It publishes good and bad results the same way, and this repository exists so that anyone can check how.

## What it checks

| Check | How | Code |
|---|---|---|
| The live chain runs the code Acrux published | Builds Acrux's open-source node from each release and replays the live network block by block, comparing state after every block | `checker/release_watch.py`, `checker/verify_follow.py` |
| Our replay matches the record Acrux posts on Solana | Decodes the chain fingerprint Acrux posts to Solana about every 7 hours and compares it with our own node at the same point | `checker/anchor_check.py` |
| Every ACRUX on Acrux is backed on Solana | Bridge vault balance on Solana against ACRUX issued on Acrux, read at the same moment | `monitor/site_monitor.py` |
| Supply only goes down; half of gas is burned | Mint authority, supply and the bridge's fee burns, read on chain | `monitor/site_monitor.py`, `checker/site_summary.py` |
| Trading fees buy back and burn ACRUX | Every buyback step Acrux logs is looked up on Solana and its amounts compared | `checker/buyback_check.py` |
| Team lock until December 2029 | The Streamflow lock contract and the largest holders, read on chain | `checker/holders_check.py` |
| Block time | Acrux and Solana every minute, 16 other chains every 15 minutes, each from its own public data | `monitor/collect.py`, `monitor/chains.py`, `monitor/race.py` |
| Sandwich attacks on Solana and Ethereum | Random recent blocks: Solana replayed with Acrux's own detector, Ethereum trades read from logs; totals scaled from the sample with a 95% range | `checker/sample_net.py`, `checker/evm_sandwich.py`, `checker/site_sandwich.py` |
| Staking | Stake, validators, hubs and fees from Acrux's public RPC and hub registry | `checker/stake_check.py` |
| Use and team wallet | Outside transactions as Acrux's node reports them; the launch (team) wallet's ACRUX read hourly from Solana | `monitor/usage_feed.py`, `checker/history.py` |

`checker/site_summary.py` turns all of this into the front page's `summary.json`.
The page itself is `site/` (no framework, no trackers besides Cloudflare's own analytics script).

## Daily record

Every 10 minutes `checker/history.py` saves the state of each front-page check. When a UTC day ends it writes
that day's report to `reports/YYYY-MM-DD.json`, once. Each report includes the SHA-256 of the previous report,
so the reports form a chain, and each is committed here within the hour. See `reports/README.md` to check one.

## Running it

The server runs Ubuntu with Python 3 (standard library, plus Pillow for the share card) and Rust for building
Acrux's node. Each job is a systemd timer running as an unprivileged user with a hardened sandbox
(`deploy/systemd`). API keys for RPC providers live in `.env` files outside this repository and are never printed.
None of this code holds a wallet key or signs a transaction.

## What it cannot check yet

- History before 1 December 2026: Acrux's public endpoint keeps only the last few minutes of blocks.
- Sandwich protection under real trading on Acrux itself: there is almost none yet.
- Who operates each validator.
- Outside transactions are counted by Acrux's own node; we cannot count them independently yet.
- Prices and market caps come from CoinGecko and DexScreener.

## License

MIT
