// Acrux Eye: renders the page (verification-report layout, 3 Dec 2026) from /data/summary.json (refreshed every minute) and /data/race.json (every 15 s).
"use strict";
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const get = (path, ctx) => path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), ctx);

// tiny template engine for the design's <sc-for list="{{x}}" as="y"> blocks and {{a.b}} values
function render(str, ctx) {
  let out = "", i = 0;
  while (true) {
    const s = str.indexOf("<sc-for", i);
    if (s < 0) { out += fill(str.slice(i), ctx); break; }
    out += fill(str.slice(i, s), ctx);
    const tagEnd = str.indexOf(">", s);
    const tag = str.slice(s, tagEnd + 1);
    let depth = 1, j = tagEnd + 1;
    while (depth) {
      const o = str.indexOf("<sc-for", j), c = str.indexOf("</sc-for>", j);
      if (o >= 0 && o < c) { depth++; j = o + 7; } else { depth--; j = c + 9; }
    }
    const inner = str.slice(tagEnd + 1, j - 9);
    const list = get(tag.match(/list="\{\{([\w.]+)\}\}"/)[1], ctx) || [];
    const as = tag.match(/as="(\w+)"/)[1];
    for (const item of list) out += render(inner, Object.assign({}, ctx, { [as]: item }));
    i = j;
  }
  return out;
}
const fill = (s, ctx) => s.replace(/\{\{([\w.]+)\}\}/g, (_, p) => esc(get(p, ctx)));
const n0 = (x) => Math.round(x).toLocaleString("en-US");
const approx = (x) => "≈" + n0(x >= 1000 ? Math.round(x / 100) * 100 : x >= 100 ? Math.round(x / 10) * 10 : x);
const usdAbbr = (x) => !x ? "–" : x >= 1e9 ? "$" + (x / 1e9).toFixed(1) + "B" : x >= 1e6 ? "$" + (x / 1e6).toFixed(1) + "M" : x >= 1e3 ? "$" + (x / 1e3).toFixed(1) + "K" : "$" + n0(x);
const hhmm = (t) => new Date(t * 1000).toISOString().slice(11, 16);
const hoursText = (h) => h >= 24 ? (Math.round(h / 24) === 1 ? "1 day" : Math.round(h / 24) + " days") : h >= 1 ? h.toFixed(1).replace(".0", "") + " h" : Math.round(h * 60) + " min";
const POOL = { "pump-curve": "pump.fun token", "concentrated": "Concentrated pool", "constant-product": "Constant-product pool", "Uniswap / PancakeSwap pool": "Uniswap pool" };
const WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
const method = [
  ['Replaying the live chain', "We build Acrux's open-source node from its published code, follow the live network block by block and compare our result with the network's after every block. A new release is checked and rebuilt automatically."],
  ['The record on Solana', "About every 7 hours Acrux posts a fingerprint of its chain to Solana. We decode each one and compare it with what our own node recorded for the same point."],
  ['Token, bridge, lock and buybacks', "Read straight from Solana: the supply and mint settings, the bridge vault, the Streamflow lock contract, and every buyback step Acrux logs, which we look up transaction by transaction."],
  ['Gas-fee burn', "Acrux's published code burns half of each base fee. We check that the bridge vault on Solana equals deposits minus withdrawals minus the burned fees, to the last unit."],
  ['Speed', "Acrux and Solana are read every minute; the other chains every 15 minutes, all from their own public endpoints."],
  ['Sandwich attacks', "We pick random recent blocks every few seconds. On Solana we replay each block with Acrux's own tool, which finds sandwiches and works out what the trader lost. On Ethereum we read the trades in each block and count what the bot made. Totals are scaled up from the sample, with a 95% range."],
].map(([title, text]) => ({ title, text }));
const limits = [
  ['History before 1 December.', "Acrux's public endpoint keeps only the last few minutes of blocks, so no outsider can replay older history. Our record starts at 06:50 UTC on 1 December 2026."],
  ['Protection under real trading.', 'Acrux has almost no outside trading yet. Its protection against sandwiches is shown on replayed Solana blocks, not yet on its own live chain.'],
  ['Who runs the validators.', 'Most of the stake sits with the genesis validators set at launch (see Staking). We cannot check from outside who operates any validator.'],
  ['Sample sizes.', 'Sandwich totals come from samples. Short time windows and rare very large attacks make them uncertain; Ethereum totals are a floor.'],
  ['Prices.', 'Prices and market caps come from CoinGecko and DexScreener and are not checked by us.'],
].map(([title, text], i) => ({ title, text, border: i ? '1px solid #E3E8EE' : '0' }));

const host = (u) => u.replace('https://', '').replace(/\/$/, '');
const official = [['Website', 'https://acrux.computer'], ['X', 'https://x.com/AcruxComputer'], ['Docs', 'https://acrux.computer/docs'],
  ['Whitepaper', 'https://acrux.computer/protocol/whitepaper'], ['Explorer', 'https://acrux.computer/explorer'], ['Bridge', 'https://acrux.computer/app/bridge'], ['Stake', 'https://acrux.computer/app/stake'],
  ['Source code', 'https://github.com/AcruxComputer/acrux'], ['Token page', 'https://acrux.computer/docs/token']]
  .map(([name, url], i) => ({ name, url, host: host(url), border: i ? '1px solid #E3E8EE' : '0' }));
const onchain = [['ACRUX token', 'https://solscan.io/token/7Evw4uxTxLGGEFEvXLUNYyc1J7PnFk9EYwTUFagARUX', 'Solscan'],
  ['Price chart', 'https://dexscreener.com/solana/7Evw4uxTxLGGEFEvXLUNYyc1J7PnFk9EYwTUFagARUX', 'DexScreener'],
  ['Team lock', 'https://app.streamflow.finance/contract/solana/mainnet/8pSQEef9teXFYWMKPXmEiS1fVw6abioRNuSYxzZA49BT', 'Streamflow'],
  ['Bridge vault', 'https://solscan.io/account/34X3gLEm2jnFp8WDX5DFMEcobbEEJAgYKP85Hw1eULLt', 'Solscan'],
  ['Bridge program', 'https://solscan.io/account/EDm6HxGArNEgGfWRZwvj42f4euc9oPQWVUwUbkK3PEe5', 'Solscan'],
  ['Buyback log', 'https://api.acrux.computer/v1/buyback', 'Acrux API']]
  .map(([name, url, h], i) => ({ name, url, host: h, border: i ? '1px solid #E3E8EE' : '0' }));


const ICON = { ok: "M2.5 6.2l2.2 2.2L9.5 3.6", wait: "M6 3v3.2l2 1.3", bad: "M3.5 3.5l5 5M8.5 3.5l-5 5" };
const STAMP = { verified: { cls: "ok", dcls: "okd", label: "VERIFIED", icon: ICON.ok, rank: 0 },
                checking: { cls: "wait", dcls: "waitd", label: "CHECKING", icon: ICON.wait, rank: 1 },
                problem: { cls: "bad", dcls: "badd", label: "PROBLEM", icon: ICON.bad, rank: 2 } };
const stamp = (state) => STAMP[state] || STAMP.checking;
const worst = (...ss) => ss.reduce((a, b) => (b.rank > a.rank ? b : a), STAMP.verified);
// short name and evidence link for each check, matched by words in its title (falls back to the title)
const CHECK_META = [
  [/published|code/i, "Chain matches published code", "Source code", "https://github.com/AcruxComputer/acrux"],
  [/backed|bridge/i, "Bridge fully backed", "Bridge vault", "https://solscan.io/account/34X3gLEm2jnFp8WDX5DFMEcobbEEJAgYKP85Hw1eULLt"],
  [/\blocked\b|\block\b/i, "Team lock until 2029", "Streamflow lock", "https://app.streamflow.finance/contract/solana/mainnet/8pSQEef9teXFYWMKPXmEiS1fVw6abioRNuSYxzZA49BT"],
  [/supply/i, "Supply only goes down", "Token on Solscan", "https://solscan.io/token/7Evw4uxTxLGGEFEvXLUNYyc1J7PnFk9EYwTUFagARUX"],
  [/buy back|buyback/i, "Fees buy back and burn", "Buyback log", "https://api.acrux.computer/v1/buyback"],
  [/gas/i, "Half of gas is burned", "Bridge vault", "https://solscan.io/account/34X3gLEm2jnFp8WDX5DFMEcobbEEJAgYKP85Hw1eULLt"],
  [/millisecond|blocks come/i, null, "How we measure", "#method"],
  [/record|solana/i, "Matches the record on Solana", "How we compare", "#method"],
];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
function vals(S) {
  const v = {};
  const rp = S.replay || {};
  v.sinceText = rp.since ? `since ${hhmm(rp.since)} UTC, ${new Date(rp.since * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })}` : "";
  v.mismatches = rp.mismatches ?? "–"; v.mismatchColor = rp.mismatches ? "#F49A90" : "#FFFFFF";
  v.checks = (S.checks || []).map((c) => {
    const m = CHECK_META.find(([re]) => re.test(c.title)) || [null, null, "", ""];
    const ms = (c.title.match(/(\d+) millisecond/) || [])[1];
    return { ...stamp(c.state), state: c.state, title: c.title, detail: c.detail,
             short: m[1] || (ms ? `Block every ${ms} ms` : c.title), evidence: m[2], url: m[3] || "#method" };
  });
  const nOk = v.checks.filter((c) => c.state === "verified").length, nBad = v.checks.filter((c) => c.state === "problem").length, nAll = v.checks.length;
  v.chipText = `${nOk} of ${nAll} hold`;
  v.chipCls = nBad ? "bad" : nOk === nAll ? "ok" : "wait";
  v.headline = !nAll ? "Checking now." : nOk === nAll ? `All ${nAll} checks hold right now.`
    : nBad ? `${nOk} of ${nAll} checks hold. ${nBad} ${nBad > 1 ? "differ" : "differs"} from what Acrux says.` : `${nOk} of ${nAll} checks hold. The rest are being checked.`;
  v.heroLead = nOk === nAll && nAll ? "Acrux's live chain does what its published code says. We replay every block it makes on our own server, and read the token, its bridge and the stake straight from the chain."
    : "We replay every block Acrux makes on our own server, and read the token, its bridge and the stake straight from the chain. Each check below says what we found.";
  if (S.generated) { const d = new Date(S.generated * 1000);
    v.reportTime = `Status report for ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}, ${hhmm(S.generated)} UTC. Refreshed every minute.`; } else v.reportTime = "";
  const ck = (re) => { const c = v.checks.find((x) => re.test(x.title)); return c ? stamp(c.state) : STAMP.checking; };
  v.speed = ck(/millisecond|blocks come/i);
  v.chains = (S.chains || []).map((c) => ({ name: c.name, ms: c.block, age: c.since, cap: c.cap, bg: c.acrux ? "#E2F2EA" : "#FFFFFF" }));
  v.allChains = (S.all_chains || []).map((c) => ({ name: c.name, type: c.type, block: c.block, bg: c.name === "Acrux" ? "#E2F2EA" : "#FFFFFF", w: c.name === "Acrux" ? 700 : 500 }));
  const ot = S.sandwich_over_time || {};
  let tot = 0, partial = false;
  v.byChain = Object.entries(ot).filter(([, w]) => w["24h"]).map(([chain, w]) => {
    const d = w["24h"], sol = chain === "Solana"; tot += d.victims || 0; if (!d.complete) partial = true;
    return { chain, trades: approx(d.victims || 0), lost: approx(d.usd || 0).replace("≈", "≈$"),
             lostLabel: sol ? "lost by traders" : "taken by bots, at least",
             note: d.complete ? `95% range ${n0(d.victims_low)} to ${n0(d.victims_high)}` : `First ${hoursText(d.hours)} of sampling` };
  });
  v.sandwichFinding = `Bots sandwiched about ${approx(tot).replace("≈", "")} trades in the last 24 hours on the ${WORDS[v.byChain.length] || v.byChain.length} chains we sample` + (partial ? ", counting what we have sampled so far." : ".");
  const cell = (d) => !d ? ["–", ""] : ["$" + n0(d.usd || 0), `${n0(d.victims || 0)} trades` + (d.complete ? "" : `, first ${hoursText(d.hours)}`)];
  v.overTime = Object.entries(ot).map(([chain, w]) => { const [h1, h1t] = cell(w["1h"]), [d1, d1t] = cell(w["24h"]), [d7, d7t] = cell(w["7d"]);
    return { chain, h1, h1t, d1, d1t, d7, d7t }; });
  v.victims = (S.sandwich_latest_all || []).slice(0, 8).map((x) => ({ when: hhmm(x.time), chain: x.chain, pool: POOL[x.where] || x.where,
    lost: x.usd == null ? "–" : x.usd < 0.01 ? "<$0.01" : "$" + x.usd.toFixed(2), link: x.link, explorer: x.chain === "Solana" ? "Solscan" : "Etherscan" }));
  const t = S.token || {};
  const price = t.price_usd ? "$" + (t.price_usd < 0.01 ? t.price_usd.toPrecision(3) : t.price_usd.toFixed(4)) : "–";
  const ch = t.change_24h_pct;
  v.stats = [
    { label: "Price", value: price, sub: ch == null ? "" : `${ch < 0 ? "−" : "+"}${Math.abs(ch).toFixed(1)}% in 24 hours`, subColor: ch < 0 ? "#A3261B" : "#0B5E45" },
    { label: "Market cap", value: usdAbbr(t.market_cap), sub: t.supply ? (t.supply / 1e6).toFixed(1) + "M ACRUX on Solana" : "", subColor: "#44546A" },
    { label: "Pool liquidity", value: usdAbbr(t.liquidity_usd), sub: t.volume_24h ? usdAbbr(t.volume_24h) + " traded in 24 hours" : "", subColor: "#44546A" },
    { label: "Burned so far", value: t.burned ? (t.burned / 1e6).toFixed(1) + "M" : "–", sub: (t.burned_pct ? t.burned_pct.toFixed(1) + "%" : "") + (t.burned_24h != null ? `, ${(t.burned_24h / 1e6).toFixed(1)}M in 24 hours` : ""), subColor: "#44546A" },
  ];
  v.feesLine = t.fees_claimed_24h_sol ? `${t.fees_claimed_24h_sol.toFixed(2)} SOL of fees in 24 h` : "";
  const STEP = { claim: "Fees collected", swap: "Bought ACRUX", burn: "Burned" };
  v.buys = ((S.buybacks || {}).recent || []).slice(0, 7).map((b) => ({
    when: (b.time || "").slice(11, 16), step: STEP[b.step] || b.step, w: b.step === "burn" ? 700 : 500, link: b.solscan,
    amount: b.step === "claim" ? `${(b.sol || 0).toFixed(4)} SOL` : b.step === "swap" ? `${n0(b.acrux || 0)} for ${(b.sol || 0).toFixed(4)} SOL` : `${n0(b.acrux || 0)} ACRUX` }));
  const H = S.holders || {}, top = H.top || [], max = Math.max(...top.map((h) => h.pct), 1);
  const KIND = { lock: ["Team lock", "Locked until 31 Dec 2029", "#0F1B2D"], pool: ["Raydium trading pool", "Tokens available for trading", "#1E4FA8"],
                 team: ["Launch wallet (team)", "Unlocked", "#0B8A62"], bridge: ["Acrux bridge", "Backs ACRUX on Acrux", "#5B7FC4"] };
  v.holders = top.map((h) => { const addr = (h.solscan || "").split("/").pop(); const k = KIND[h.kind];
    return { rank: h.rank, label: k ? k[0] : `Wallet ${addr.slice(0, 4)}…${addr.slice(-4)}`, note: k ? k[1] : "", pct: h.pct.toFixed(1) + "%",
             bar: (h.pct / max * 100).toFixed(0) + "%", color: k ? k[2] : "#7C8DA3", w: k ? 700 : 500, link: h.solscan }; });
  const BK = { lock: ["Team lock", "#0F1B2D"], pool: ["Trading pool", "#1E4FA8"], bridge: ["Bridge", "#5B7FC4"], wallet: ["Top wallets", "#7C8DA3"], team: ["Team wallets", "#0B8A62"] };
  const bk = H.by_kind_pct || {}; let used = 0;
  v.kinds = Object.entries(bk).filter(([, p]) => p > 0).map(([k, p]) => { used += p; const b = BK[k] || [k, "#9AA8B8"];
    return { label: b[0], color: b[1], pct: p.toFixed(1) + "%", w: p.toFixed(2) + "%" }; });
  if (v.kinds.length && used < 100) v.kinds.push({ label: "Everyone else", color: "#D5DDE6", pct: (100 - used).toFixed(1) + "%", w: (100 - used).toFixed(2) + "%" });
  v.top10 = H.top10_wallets_pct != null ? H.top10_wallets_pct.toFixed(1) + "%" : "–";
  const lockPct = bk.lock;
  v.tokenFind = { ...worst(ck(/supply/i), ck(/\blocked\b|\block\b/i)),
    text: `No one can mint ACRUX. ${t.burned_pct != null ? t.burned_pct.toFixed(1) + "% is burned so far" : "Burns are counted below"}` + (lockPct ? ` and ${Math.round(lockPct)}% is locked until 2029.` : ".") };
  const K = S.staking || {}, KV = K.validators || [];
  const mfmt = (x) => x == null ? "–" : x >= 999500 ? (x / 1e6).toFixed(1) + "M" : x >= 999.5 ? (x / 1e3).toFixed(1) + "K" : x >= 1 ? n0(x) : x > 0 ? String(+x.toPrecision(2)) : "0";
  const pfmt = (p) => p >= 99.95 && p < 100 ? ">99.9%" : p >= 10 ? p.toFixed(0) + "%" : p >= 0.1 ? p.toFixed(1) + "%" : p > 0 ? "<0.1%" : "0%";
  const kshare = (x) => K.total ? pfmt((x || 0) / K.total * 100) : "–";
  const KG = K.genesis || {}, KO = K.outside || {}, KF = K.fees || {};
  v.stakeTotal = K.total ? mfmt(K.total) : "–";
  v.stakeGenesisLine = K.total ? `${kshare(KG.stake)} with genesis validators` : "";
  v.stakeFinding = K.total ? `${mfmt(K.total)} ACRUX is staked, ${pfmt(K.pct_of_supply || 0)} of supply. The ${KG.n ?? ""} genesis validators hold ${kshare(KG.stake)} of it.` : "Staking figures are not available right now.";
  v.stakeStats = [
    { label: "Total staked", value: K.total ? mfmt(K.total) + " ACRUX" : "–", sub: K.pct_of_supply != null ? pfmt(K.pct_of_supply) + " of the supply" : "" },
    { label: `Genesis validators (${KG.n ?? "–"})`, value: kshare(KG.stake), sub: "of the stake, set at launch" },
    { label: `Outside validators (${KO.n ?? "–"})`, value: kshare(KO.stake), sub: `of the stake, ${mfmt(KO.stake)} ACRUX` },
    { label: "Fees earned by all validators", value: KF.since_open_acrux != null ? mfmt(KF.since_open_acrux) + " ACRUX" : "–", sub: KF.epochs ? `in ${KF.epochs} epochs since staking opened` + (KF.complete === false ? " (some epochs not read yet)" : "") : "" },
  ];
  const each = (x) => x.toLocaleString("en-US", { maximumFractionDigits: 1 });
  const short = (id) => id.slice(0, 4) + "…" + id.slice(-4);
  v.stakeGroups = [["genesis", "genesis validator", "Set at launch"], ["outside", "outside validator", "Joined since staking opened"]].map(([kind, name, sub]) => {
    const g = KV.filter((x) => x.kind === kind); if (!g.length) return null;
    const hubs = [...new Set(g.map((x) => x.hub).filter(Boolean))].sort().join(", ") || "–";
    const sum = g.reduce((a, x) => a + x.stake, 0), same = g.every((x) => x.stake === g[0].stake);
    const off = g.filter((x) => x.delinquent).length;
    return { title: `${g.length} ${name}${g.length > 1 ? "s" : ""}`, sub: (g.length <= 3 ? g.map((x) => short(x.identity)).join(", ") : sub) + (off ? `, ${off} offline` : ""), hubs,
             stake: g.length > 1 && same ? each(g[0].stake) + " each" : each(sum), pct: g.length > 1 && same ? kshare(g[0].stake) + " each" : kshare(sum) };
  }).filter(Boolean);
  v.stakeCount = KV.length;
  v.stakeRows = KV.map((x) => ({ who: short(x.identity), kind: (x.kind === "genesis" ? "Genesis" : "Outside") + (x.delinquent ? ", offline" : ""),
    hub: x.hub || "–", stake: mfmt(x.stake), pct: pfmt(K.total ? x.stake / K.total * 100 : 0), w: x.kind === "genesis" ? 500 : 700 }));
  v.stakeEpoch = K.epoch != null ? `Epoch ${K.epoch}, ${Math.round(K.epoch_pct || 0)}% done.` : "";
  v.stakeNote = K.stale ? "These staking figures are more than 30 minutes old." : "";
  v.method = method; v.limits = limits; v.official = official; v.onchain = onchain;
  v.updated = S.generated ? `${hhmm(S.generated)} UTC` : "–";
  return v;
}


// daily record, real use, team wallet and changes (history.json from history.py, usage.json from usage_feed.py)
function extra(v, H, U) {
  H = H || {}; U = U || {};
  const dd = (d) => { const [y, m, x] = d.split("-").map(Number); return `${x} ${MONTHS[m - 1].slice(0, 3)}`; };
  const days = H.days || [];
  v.recDays = days.map((d) => ({ day: d.day, label: dd(d.day), cls: d.in_progress ? (d.all_verified ? "live" : "wait") : d.all_verified ? "ok" : d.min_verified < d.checks ? "bad" : "wait",
    note: d.in_progress ? "today" : d.all_verified ? "all held" : `${d.min_verified} of ${d.checks}`,
    aria: `${dd(d.day)}: ` + (d.in_progress ? "in progress" : d.all_verified ? "all checks held all day" : `at worst ${d.min_verified} of ${d.checks} checks held`) }));
  const full = days.filter((d) => !d.in_progress), allOk = full.filter((d) => d.all_verified).length, today = days.find((d) => d.in_progress);
  v.record = full.length && allOk < full.length ? STAMP.checking : STAMP.verified;
  v.recordFinding = !days.length ? "The record starts with the next run." :
    (full.length ? `${allOk} of ${full.length} full day${full.length === 1 ? "" : "s"} with every check holding all day.` : `Record started ${dd(days[0].day)}. The first daily report is saved after 00:00 UTC.`) +
    (today ? (today.all_verified ? ` Today so far: all ${today.checks} checks held in every run.` : ` Today so far: at worst ${today.min_verified} of ${today.checks} held.`) : "");
  v.repoSentence = H.repo ? ", and every report is also published on GitHub, so none can be changed later without it showing." : ", so none can be changed later without it showing.";
  const u = U.days || [];
  const tx7 = U.outside_tx_7d, tx24 = U.outside_tx_24h;
  v.useFinding = tx7 == null ? "Use figures are not available right now." :
    `Acrux's own node reports ${n0(tx7)} transaction${tx7 === 1 ? "" : "s"} from outside users in the last 7 days.`;
  const c7 = U.circulating_7d_ago, cn = U.circulating_now;
  const last = u.length ? u[u.length - 1] : {};
  v.useStats = [
    { label: "Outside transactions, 24 h", value: tx24 == null ? "–" : n0(tx24), sub: U.outside_tx_since ? `${n0(U.outside_tx_total || 0)} since ${dd(U.outside_tx_since.slice(0, 10))}` : "" },
    { label: "Outside transactions, 7 days", value: tx7 == null ? "–" : n0(tx7), sub: "as Acrux's node reports them" },
    { label: "ACRUX on Acrux", value: cn == null ? "–" : (cn >= 1e6 ? (cn / 1e6).toFixed(2) + "M" : n0(cn)), sub: c7 == null || cn == null ? "bridged from Solana" : (Math.abs(cn - c7) < 1 ? "no change in 7 days" : `${cn > c7 ? "+" : "−"}${n0(Math.abs(cn - c7))} in 7 days`) },
    { label: "Outside validators", value: last.outside_validators_end == null ? "–" : String(last.outside_validators_end), sub: last.outside_stake_end == null ? "" : `${n0(last.outside_stake_end)} ACRUX staked with them` },
  ];
  v.useDays = u.slice(-10).reverse().map((d) => ({ day: dd(d.day), tx: d.outside_tx == null ? "–" : n0(d.outside_tx), bridged: d.bridged_end == null ? "–" : n0(d.bridged_end),
    val: d.outside_validators_end == null ? "–" : String(d.outside_validators_end) }));
  const T = H.team_wallet || {};
  const m = (x) => x == null ? "–" : (Math.abs(x) >= 1e6 ? (x / 1e6).toFixed(2) + "M" : n0(x));
  const sgn = (x) => x == null ? "–" : (x > 0 ? "+" : x < 0 ? "−" : "") + m(Math.abs(x));
  v.teamAddress = T.address || "";
  v.teamStats = [{ label: "Holds now", value: m(T.now) }, { label: "Change, 24 h", value: T.change_24h == null ? "–" : sgn(T.change_24h) },
                 { label: T.tracked_since ? `Since ${dd(new Date(T.tracked_since * 1000).toISOString().slice(0, 10))}` : "Since tracking began", value: T.now == null || T.at_start == null ? "–" : sgn(T.now - T.at_start) }];
  v.changes = (H.changes || []).slice(0, 6).map((c) => { const d = new Date(c.ts * 1000).toISOString(); return { when: `${dd(d.slice(0, 10))}, ${d.slice(11, 16)}`, text: c.text }; });
  v.changesNote = v.changes.length ? "Moves of 1M ACRUX or more within an hour, and changes in the number of outside validators." :
    "No move of 1M ACRUX or more within an hour, and no change in outside validators" + (T.tracked_since ? ` since ${dd(new Date(T.tracked_since * 1000).toISOString().slice(0, 10))}.` : ".");
}

let RACE = { acrux: 56.8, solana: 214.7 }, REPLAY = null, T0 = Date.now();
function applyRace(v) {
  v.acruxMs = Math.round(RACE.acrux); v.solMs = Math.round(RACE.solana);
  const r = Math.round(RACE.solana / RACE.acrux); v.ratioWord = WORDS[r] || String(r);
}
async function load() {
  try {
    const opt = (p) => fetch(p, { cache: "no-store" }).then((x) => (x.ok ? x.json() : null)).catch(() => null);
    const [s, r, h, u] = await Promise.all([fetch("/data/summary.json", { cache: "no-store" }).then((x) => x.json()),
                                            opt("/data/race.json"), opt("/data/history.json"), opt("/data/usage.json")]);
    if (r && r.acrux && r.solana && !r.acrux.stale) RACE = { acrux: r.acrux.ms_per_slot, solana: r.solana.ms_per_slot };
    const v = vals(s); applyRace(v); extra(v, h, u);
    const y = window.scrollY, d = document.getElementById("allval"), open = d ? d.open : false;
    document.getElementById("app").innerHTML = render(document.getElementById("page").innerHTML, v);
    if (open) document.getElementById("allval").open = true;
    window.scrollTo(0, y);
    if (s.replay && s.replay.blocks != null) REPLAY = { blocks: s.replay.blocks, at: s.generated * 1000 };
  } catch (e) { console.log("load failed", e); }
}
const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
function tick() {
  const el = document.getElementById("replayed");
  if (el && REPLAY) el.textContent = n0(REPLAY.blocks + Math.max(0, Date.now() - REPLAY.at) / RACE.acrux);
  const lanes = document.getElementById("lanes"), tpl = document.getElementById("lane-tpl");
  if (lanes && tpl) {
    const ms = reduce ? 2000 : Date.now() - T0, cyc = ms % 2600, t = Math.min(cyc, 2000);
    const lane = (name, every, color) => { const total = Math.floor(2000 / every), made = Math.floor(t / every);
      return { name, color, grow: Math.round(every), countText: made === 1 ? "1 block" : `${made} blocks`, blocks: Array.from({ length: total }, (_, i) => ({ o: i < made ? 1 : 0.14 })) }; };
    const L = [lane("Acrux", RACE.acrux, "#3FBF8A"), lane("Solana", RACE.solana, "#7C8DA3")];
    lanes.innerHTML = L.map((l) => render(tpl.innerHTML, { l })).join("");
  }
  setTimeout(tick, reduce ? 1000 : 60);
}
load().then(tick); setInterval(load, 60000);
