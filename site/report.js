// Acrux Eye daily reports: lists /data/history.json days and shows one saved report (/data/reports/YYYY-MM-DD.json).
const esc = (x) => String(x ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const n0 = (x) => x == null ? "–" : Number(x).toLocaleString("en-US", { maximumFractionDigits: 0 });
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dd = (d) => { const [y, m, x] = d.split("-").map(Number); return `${x} ${MON[m - 1]} ${y}`; };
const STAMP = { verified: ["ok", "VERIFIED"], checking: ["wait", "CHECKING"], problem: ["bad", "PROBLEM"] };
const stamp = (s) => { const [c, l] = STAMP[s] || STAMP.checking; return `<span class="st ${c}">${l}</span>`; };
let H = null;
async function show() {
  if (!H) H = await fetch("/data/history.json", { cache: "no-store" }).then((r) => r.json()).catch(() => null);
  const days = ((H && H.days) || []).slice().reverse();
  document.getElementById("repo").innerHTML = H && H.repo ? `Every report is also committed to <a href="${esc(H.repo)}">${esc(H.repo.replace("https://", ""))}</a> the hour after it is written, so you can check that the file here still matches.` : "";
  document.getElementById("days").innerHTML = !days.length ? '<div class="row sub">The record has not started yet.</div>' :
    '<div class="row head" style="grid-template-columns:1fr 1.2fr 2fr"><span>Day (UTC)</span><span>Checks</span><span>Report fingerprint (SHA-256)</span></div>' +
    days.map((d) => `<a class="row num" href="#${esc(d.day)}" style="grid-template-columns:1fr 1.2fr 2fr;text-decoration:none;color:#0F1B2D">
      <b>${esc(dd(d.day))}</b><span>${d.in_progress ? '<span class="st meas">IN PROGRESS</span>' : d.all_verified ? stamp("verified") + " all day" : stamp(d.min_verified < d.checks ? "problem" : "checking") + ` at worst ${d.min_verified} of ${d.checks}`}</span>
      <span class="sub" style="overflow-wrap:anywhere">${d.sha256 ? esc(d.sha256) : d.in_progress ? "saved after 00:00 UTC" : "–"}</span></a>`).join("");
  const want = location.hash.slice(1) || (days.find((d) => d.sha256) || {}).day;
  const det = document.getElementById("detail");
  const meta = days.find((d) => d.day === want);
  if (!meta) { det.innerHTML = ""; return; }
  if (!meta.sha256) { det.innerHTML = `<h2>${esc(dd(meta.day))}</h2><p class="lead">This day is still in progress: ${meta.runs} runs saved so far. Its report is written after 00:00 UTC.</p>`; return; }
  const raw = await fetch(`/data/reports/${meta.day}.json`, { cache: "no-store" }).then((r) => r.ok ? r.arrayBuffer() : null).catch(() => null);
  if (!raw) { det.innerHTML = `<h2>${esc(dd(meta.day))}</h2><p class="lead">The report file could not be loaded.</p>`; return; }
  let match = "";
  if (window.crypto && crypto.subtle) {
    const h = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", raw))).map((b) => b.toString(16).padStart(2, "0")).join("");
    match = h === meta.sha256 ? `${stamp("verified")} Your browser computed the same SHA-256 for this file.` : `${stamp("problem")} Your browser computed ${esc(h)}, which differs from the listed fingerprint.`;
  }
  const R = JSON.parse(new TextDecoder().decode(raw));
  const fig = [["replay_blocks", "Blocks replayed by us"], ["mismatches", "Results that differ"], ["burned", "ACRUX burned (total)"], ["staked", "ACRUX staked"],
               ["outside_validators", "Outside validators"], ["bridged_to_acrux", "ACRUX on Acrux"], ["team_wallet", "Launch wallet (team)"], ["lock", "Team lock"]];
  det.innerHTML = `<h2>${esc(dd(R.day))}</h2>
    <p class="lead">${R.runs} runs, ${esc(R.covered_from)} to ${esc(R.covered_to)}. ${R.all_verified_all_day ? "Every check held in every run." : "Not every check held all day; see below."}</p>
    <p class="note">${match} <a href="/data/reports/${esc(R.day)}.json">Download the report file</a>${meta.github ? ` or <a href="${esc(meta.github)}">see it on GitHub</a>` : ""}. Previous report's fingerprint: <span class="num" style="overflow-wrap:anywhere">${esc(R.previous_report_sha256 || "none, this is the first")}</span></p>
    <div class="panel" style="margin-top:16px">${R.checks.map((c) => `<div class="row" style="grid-template-columns:140px minmax(0,1fr) 140px">${stamp(c.worst)}<span>${esc(c.title)}</span><span class="r sub num">${c.verified} of ${c.runs} runs verified${c.first_problem ? `, first problem ${esc(c.first_problem)}` : ""}</span></div>`).join("")}</div>
    <div class="panel" style="margin-top:16px"><div class="row head" style="grid-template-columns:minmax(0,1.4fr) 1fr 1fr"><span>Figure</span><span>First read</span><span>Last read</span></div>
    ${fig.map(([k, l]) => `<div class="row num" style="grid-template-columns:minmax(0,1.4fr) 1fr 1fr"><span>${l}</span><span>${n0(R.figures_start[k])}</span><span>${n0(R.figures_end[k])}</span></div>`).join("")}</div>`;
}
window.addEventListener("hashchange", show);
show();
