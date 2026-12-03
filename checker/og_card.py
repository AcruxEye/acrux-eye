"""Share preview card for acruxeye.com (1200x630 PNG), drawn from summary.json. Called by history.py."""
import os
from datetime import datetime, timezone
from PIL import Image, ImageDraw, ImageFont

FONTS = "/usr/local/share/fonts/publicsans/PublicSans-%s.ttf"
NAVY, TILE, EDGE, WHITE, MUTE, GREEN, AMBER, RED = "#0F1B2D", "#15263D", "#2A3F5A", "#FFFFFF", "#A9B6C6", "#7EE0B5", "#F5C76B", "#F49A90"

def font(w, size): return ImageFont.truetype(FONTS % w, size)

def short_num(x):
    if x is None: return "–"
    if x >= 1e6: return f"{x/1e6:.2f}M" if x < 1e7 else f"{x/1e6:.1f}M"
    if x >= 1e3: return f"{x/1e3:.1f}K"
    return f"{x:,.0f}"

def render(S, H, path):
    W, Hh = 1200, 630
    im = Image.new("RGB", (W, Hh), NAVY); d = ImageDraw.Draw(im)
    # logo dots + name
    for cx, cy, r in [(13, 4, 2.6), (13, 22, 3.2), (4.5, 12, 2.2), (21, 11, 2.2), (17, 16, 1.3)]:
        x, y, rr = 64 + cx * 1.6, 56 + cy * 1.6, r * 1.6
        d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=WHITE)
    d.text((118, 58), "Acrux Eye", font=font("ExtraBold", 34), fill=WHITE)
    d.text((300, 66), "Independent checks of the Acrux chain", font=font("SemiBold", 22), fill=MUTE)
    checks = S.get("checks", []) if S else []
    ok = sum(c.get("state") == "verified" for c in checks); n = len(checks); bad = sum(c.get("state") == "problem" for c in checks)
    head = f"All {n} checks hold right now." if n and ok == n else (f"{ok} of {n} checks hold." if n else "Checking now.")
    d.text((64, 140), head, font=font("ExtraBold", 72), fill=WHITE)
    # 8 stamp tiles
    x0, y0, tw, th, gap = 64, 250, 124, 58, 10
    col = {"verified": GREEN, "checking": AMBER, "problem": RED}
    for i, c in enumerate(checks[:8]):
        x = x0 + i * (tw + gap)
        d.rounded_rectangle([x, y0, x + tw, y0 + th], radius=8, fill=TILE, outline=EDGE, width=2)
        cc = col.get(c.get("state"), AMBER)
        if c.get("state") == "verified":
            d.line([(x + 46, y0 + 30), (x + 56, y0 + 40), (x + 78, y0 + 18)], fill=cc, width=6, joint="curve")
        elif c.get("state") == "problem":
            d.line([(x + 50, y0 + 16), (x + 74, y0 + 40)], fill=cc, width=6); d.line([(x + 74, y0 + 16), (x + 50, y0 + 40)], fill=cc, width=6)
        else:
            d.ellipse([x + 50, y0 + 17, x + 74, y0 + 41], outline=cc, width=5)
    # readings
    rp = (S or {}).get("replay") or {}; K = (S or {}).get("staking") or {}
    ms = None
    for c in (S or {}).get("all_chains", []):
        if c.get("name") == "Acrux": ms = c.get("ms")
    rows = [(short_num(rp.get("blocks")), "blocks replayed by us"), (str(rp.get("mismatches", "–")), "results that differ"),
            (f"{ms:.0f} ms" if ms else "–", "per Acrux block"), (short_num(K.get("total")), "ACRUX staked")]
    d.line([(64, 360), (W - 64, 360)], fill=EDGE, width=2)
    for i, (v, lab) in enumerate(rows):
        x = 64 + i * 272
        d.text((x, 384), v, font=font("ExtraBold", 54), fill=RED if (i == 1 and rp.get("mismatches")) else WHITE)
        d.text((x, 450), lab, font=font("SemiBold", 22), fill=MUTE)
    days = [x for x in (H or {}).get("days", []) if not x.get("in_progress")]
    rec = (f"Daily record: {sum(x['all_verified'] for x in days)} of {len(days)} full day{'s' if len(days) != 1 else ''} all verified") if days else "Refreshed every minute"
    gen = (S or {}).get("generated")
    when = datetime.fromtimestamp(gen, timezone.utc).strftime("%-d %b %Y, %H:%M UTC") if gen else ""
    d.text((64, 530), f"acruxeye.com    {rec}    Updated {when}", font=font("SemiBold", 22), fill=MUTE)
    d.text((64, 566), "Run by a holder of ACRUX, not by the Acrux team. Not investment advice.", font=font("Regular", 20), fill=MUTE)
    tmp = path + ".tmp.png"; im.save(tmp, "PNG", optimize=True); os.replace(tmp, path)
