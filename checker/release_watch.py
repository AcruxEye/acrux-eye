"""Release watcher (user replay, acrux-release-watch.timer every 30 min). Keeps the live verifier on the newest Acrux release.

1. Reads the newest published release of AcruxComputer/acrux. Its identity is tag + the digests of the Linux and source packages,
   so a re-uploaded package under the same tag (as on 1 Dec, when 0.4.38's genesis programs were replaced) counts as new.
2. Downloads the Linux package, the source package and SHA256SUMS; each package must match both SHA256SUMS and GitHub's own
   digest for the asset, or nothing further happens.
3. Builds the node from the source package with our toolchain (cargo --release --locked; shared target dir, so rebuilds are
   incremental). The genesis programs and chain files come from the Linux package (their original bytes are not reproducible
   from source).
4. Tests our build and their prebuilt binary against the live network for 2 minutes each: the starting snapshot must match and at
   least 300 slots must re-execute with every state hash matching.
5. Only if OUR build passes does /opt/replay/verifier/current switch to the new bundle; the verifier (acrux-verify) notices
   within a minute and restarts on it. Otherwise the current verifier keeps running and the failure is recorded.
Status for the site: /opt/acrux-site/data/release.json. Log: /opt/replay/verifier/watch.log. A failed release is retried every
6 hours, at most 4 times.
Running their build scripts and binary is the owner's decision (1 Dec, "try their binary"); everything runs as `replay`
in a sandbox on the keyless server.
"""
import hashlib, json, os, shutil, subprocess, tarfile, threading, time, urllib.request

REPO = "AcruxComputer/acrux"
V = "/opt/replay/verifier"; B = f"{V}/builds"; CUR = f"{V}/current"; STATE = f"{V}/state.json"; LOG = f"{V}/watch.log"
FEED = "/opt/acrux-site/data/release.json"
TARGET = f"{V}/target"; CARGO = "/opt/replay/.cargo/bin/cargo"
GW = "https://rpc.acrux.computer"
TEST_SECS, NEED = 120, 300
RETRY_AFTER, MAX_TRIES = 6 * 3600, 4
UA = {"User-Agent": "acrux-monitor", "Accept": "application/vnd.github+json"}
os.umask(0o002)

def log(m):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {m}"; print(line, flush=True)
    with open(LOG, "a") as f: f.write(line + "\n")

def gh(path):
    return json.loads(urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repos/{REPO}{path}", headers=UA), timeout=30).read())

def download(url, dest, tries=4):
    """GitHub's signed asset links occasionally answer with an error (e.g. 618 jwt:expired); a fresh request gets a fresh link."""
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "acrux-monitor"}), timeout=300) as r, open(dest, "wb") as f:
                shutil.copyfileobj(r, f)
            return
        except Exception as e:
            if i == tries - 1: raise
            log(f"download retry {i + 1} for {url.rsplit('/', 1)[-1]}: {str(e)[:80]}"); time.sleep(10 * (i + 1))

def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()

def load(p, default):
    try: return json.load(open(p))
    except Exception: return default

def save(p, obj):
    with open(p + ".tmp", "w") as f: json.dump(obj, f, indent=1)
    os.replace(p + ".tmp", p)

def follow_test(bundle, binary):
    """Run `node follow` from the bundle for TEST_SECS; pass = snapshot matched and >= NEED slots, all matching."""
    p = subprocess.Popen([binary, "node", "follow", GW, "--genesis", "chain/genesis/acrux-net.json"], cwd=bundle,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    threading.Timer(TEST_SECS, p.kill).start()
    r = {"slots": 0, "mismatches": 0, "boot": None, "other": []}
    for line in p.stdout:
        line = line.strip()
        if line.startswith("slot ") and " re-executed " in line:
            r["slots"] += 1
            if " matches" not in line: r["mismatches"] += 1
        elif line.startswith("from cblock"): r["boot"] = line[:160]
        elif line and not line.startswith("The configured gateway") and len(r["other"]) < 3: r["other"].append(line[:200])
    p.wait()
    r["passed"] = bool(r["boot"] and " matches" in r["boot"] and r["slots"] >= NEED and r["mismatches"] == 0)
    return r

def main():
    os.makedirs(B, exist_ok=True)
    state = load(STATE, {}); feed = load(FEED, {"history": []}); now = int(time.time())
    feed["last_check"] = now
    rels = [r for r in gh("/releases?per_page=10") if not r["draft"] and not r["prerelease"]]
    rel = max(rels, key=lambda r: r["published_at"]); tag = rel["tag_name"]; ver = tag.lstrip("v")
    assets = {a["name"]: a for a in rel["assets"]}
    lin, src, sums = assets.get(f"acrux-{ver}-linux-x86_64.tar.gz"), assets.get(f"acrux-{ver}-src.tar.gz"), assets.get("SHA256SUMS")
    feed.update({"latest_tag": tag, "latest_published": rel["published_at"], "live_tag": state.get("live_tag"),
                 "live_since": state.get("live_since"), "generated": now,
                 "method": "Every 30 minutes the newest Acrux release is checked; a new or re-uploaded package is verified against its "
                           "published checksums, built from source, and tested on the live network before the verifier switches to it."})
    if not (lin and src and sums):
        feed["status"] = f"{tag}: release is missing the Linux package, source package or SHA256SUMS"; save(FEED, feed); log(feed["status"]); return
    key = f"{tag}:{lin['digest'][-64:][:16]}:{src['digest'][-64:][:16]}"
    force = os.path.exists(f"{V}/force")          # `touch /opt/replay/verifier/force` reruns the whole pipeline once
    if force: os.remove(f"{V}/force"); log("forced rerun")
    if key == state.get("live_key") and not force:
        feed["status"] = f"verifier is on the newest release ({tag})"; save(FEED, feed); return
    att = state.setdefault("attempts", {}).setdefault(key, {"n": 0, "last": 0})
    if not force and (att["n"] >= MAX_TRIES or (att["n"] and now - att["last"] < RETRY_AFTER)):
        feed["status"] = f"{tag}: last attempt failed ({att.get('reason', '?')}); " + ("gave up after 4 tries" if att["n"] >= MAX_TRIES else "will retry")
        save(FEED, feed); return
    att["n"] += 1; att["last"] = now; save(STATE, state)
    entry = {"tag": tag, "key": key, "started": now}
    d = f"{B}/{tag}-{key.split(':')[1][:8]}-{now}"     # unique per attempt: never overwrite the bundle the verifier is running on
    try:
        log(f"new release {key}: preparing {d}")
        shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
        download(sums["browser_download_url"], f"{d}/SHA256SUMS"); sums_txt = open(f"{d}/SHA256SUMS").read()
        listed = {l.split()[-1].lstrip("*"): l.split()[0] for l in sums_txt.splitlines() if len(l.split()) >= 2}
        for a in (lin, src):
            p = f"{d}/{a['name']}"; download(a["browser_download_url"], p); h = sha256(p)
            if h != a["digest"].split(":")[-1] or listed.get(a["name"]) != h:
                raise RuntimeError(f"checksum mismatch for {a['name']}")
        entry["checksums"] = "ok"; log("checksums ok")
        with tarfile.open(f"{d}/{lin['name']}") as t: t.extractall(f"{d}/pkg", filter="data")
        with tarfile.open(f"{d}/{src['name']}") as t: t.extractall(f"{d}/src", filter="data")
        bundle = next(os.path.join(f"{d}/pkg", x) for x in os.listdir(f"{d}/pkg"))
        node = next(os.path.join(r, "") for r, ds, fs in os.walk(f"{d}/src") if os.path.basename(r) == "node" and "Cargo.toml" in fs)
        stamp = time.time()      # extracted files keep the archive's old times; cargo would then take our previous build as fresh
        for r, ds, fs in os.walk(os.path.dirname(os.path.dirname(node))):
            for f in fs: os.utime(os.path.join(r, f), (stamp, stamp))
        log(f"building {node}")
        env = dict(os.environ, HOME="/opt/replay", CARGO_TARGET_DIR=TARGET, PATH="/opt/replay/.cargo/bin:/usr/bin:/bin")
        t0 = time.time()
        with open(f"{d}/build.log", "w") as bl:
            b = subprocess.run([CARGO, "build", "--release", "--locked"], cwd=node, env=env, stdout=bl, stderr=subprocess.STDOUT, timeout=3 * 3600)
        if b.returncode: raise RuntimeError(f"build failed (exit {b.returncode}); see {d}/build.log")
        own = f"{bundle}/acrux-own"; shutil.copy2(f"{TARGET}/release/acrux", own); os.chmod(own, 0o755)
        entry.update({"build_minutes": round((time.time() - t0) / 60, 1), "own_sha256": sha256(own)[:16], "their_sha256": sha256(f"{bundle}/acrux")[:16]})
        log(f"built in {entry['build_minutes']} min; testing on the live network")
        entry["test_own"] = follow_test(bundle, own); entry["test_theirs"] = follow_test(bundle, f"{bundle}/acrux")
        log(f"test own: {entry['test_own']['slots']} slots, {entry['test_own']['mismatches']} mismatches, passed {entry['test_own']['passed']}; "
            f"theirs: {entry['test_theirs']['slots']} slots, passed {entry['test_theirs']['passed']}")
        if not entry["test_own"]["passed"]:
            raise RuntimeError("our build did not follow the live network" + (" (their binary did)" if entry["test_theirs"]["passed"] else " (nor did their binary)"))
        prev = os.path.realpath(CUR) if os.path.exists(CUR) else None
        os.symlink(bundle, CUR + ".new"); os.replace(CUR + ".new", CUR)
        state.update({"live_key": key, "live_tag": tag, "live_since": int(time.time()), "live_bundle": bundle, "previous_bundle": prev})
        state["attempts"].pop(key, None); save(STATE, state)
        entry["result"] = "live"; feed.update({"live_tag": tag, "live_since": state["live_since"], "status": f"verifier switched to {tag}"})
        log(f"switched verifier to {bundle}")
        keep = {os.path.dirname(os.path.dirname(bundle)), os.path.dirname(os.path.dirname(prev)) if prev else None}
        for x in sorted(os.listdir(B), key=lambda x: os.path.getmtime(f"{B}/{x}"))[:-3]:
            if f"{B}/{x}" not in keep: shutil.rmtree(f"{B}/{x}", ignore_errors=True)
    except Exception as e:
        entry["result"] = "failed"; entry["reason"] = str(e)[:200]; att["reason"] = entry["reason"]; save(STATE, state)
        feed["status"] = f"{tag}: {entry['reason']}"; log(f"FAILED {key}: {e}")
    entry["finished"] = int(time.time())
    feed["history"] = ([entry] + feed.get("history", []))[:20]; save(FEED, feed)

if __name__ == "__main__":
    main()
