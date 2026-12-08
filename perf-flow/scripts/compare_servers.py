"""Compare the same performance test across several servers (versions) and show where it got slower.
Usage: compare_servers.py <out.html> <manifest.json> [--threshold 20]
manifest.json = [{"label": "...", "server": "...", "success": true/false, "error": "...", "results": "path/results.json or empty", "dashboard": "file name"}]
The servers are listed oldest -> newest; the first server with results is the baseline."""
import argparse, html, json, os

ap = argparse.ArgumentParser()
ap.add_argument("out"); ap.add_argument("manifest"); ap.add_argument("--threshold", type=float, default=20.0)
a = ap.parse_args()
E = lambda s: html.escape(str(s))
man = json.load(open(a.manifest, encoding="utf-8-sig"))
if isinstance(man, dict): man = [man]
for m in man:
    m["r"] = json.load(open(m["results"], encoding="utf-8")) if m.get("results") and os.path.exists(m["results"]) else None
ok = [m for m in man if m["r"]]
steps = []
for m in ok:
    for s in m["r"]["steps"]:
        if s["name"] not in steps: steps.append(s["name"])
def step(m, n): return next((s for s in m["r"]["steps"] if s["name"] == n), None) if m["r"] else None
base = ok[0] if ok else None

# regressions against the baseline
for m in man:
    m["flags"] = []
    if m["r"] and base and m is not base:
        for n in steps:
            b, c = step(base, n), step(m, n)
            if b and c and b["p95"]:
                d = (c["p95"] - b["p95"]) / b["p95"] * 100
                if d > a.threshold: m["flags"].append(f"{n} p95 +{d:.0f}%")
        if base["r"]["errorPct"] + 0.5 < m["r"]["errorPct"]: m["flags"].append(f"errors {m['r']['errorPct']:.2f}% (baseline {base['r']['errorPct']:.2f}%)")
first_bad = next((m for m in man if m["flags"]), None)

def cell(m, n):
    s = step(m, n)
    if not s: return "<td>-</td>"
    txt = f"{s['p95']/1000:.2f} s"; cls = ""
    if base and m is not base and step(base, n) and step(base, n)["p95"]:
        d = (s["p95"] - step(base, n)["p95"]) / step(base, n)["p95"] * 100
        txt += f" <small>({d:+.0f}%)</small>"
        cls = "bad" if d > a.threshold else ("good" if d < -a.threshold else "")
    return f'<td class="{cls}">{txt}</td>'

rows = []
for m in man:
    r = m["r"]
    if not r:
        link = '<a href="' + E(m["dashboard"]) + '">dashboard</a>' if m.get("dashboard") else ""
        rows.append(f'<tr><td>{E(m["label"])}<br><small>{E(m["server"])}</small></td><td colspan="{len(steps) + 4}" class="bad">Did not finish: {E(m.get("error") or "no results")} {link}</td></tr>')
        continue
    verdict = "PASS" if r["passed"] else "FAIL"
    rows.append(f'<tr><td>{E(m["label"])}<br><small>{E(m["server"])}</small></td>' + "".join(cell(m, n) for n in steps) +
                f'<td>{r["errorPct"]:.2f}%</td><td>{r["throughputPerMin"]:.0f}/min</td><td class="{"good" if r["passed"] else "bad"}">{verdict}</td>'
                f'<td>{"<br>".join(E(f) for f in m["flags"]) or ("baseline" if m is base else "no regression")}'
                + ('<br><a href="' + E(m["dashboard"]) + '">dashboard</a>' if m.get("dashboard") else "") + '</td></tr>')

# grouped bar chart: p95 per step, one bar per server
COL = ["#2563eb", "#16a34a", "#d97706", "#9333ea", "#dc2626", "#0891b2", "#4b5563", "#be185d", "#65a30d", "#7c3aed"]
mx = max([s["p95"] for m in ok for s in m["r"]["steps"] if s["p95"]] or [1])
W, H, L, B = 760, 280, 50, 40
gw = (W - L - 10) / max(len(steps), 1)
svg = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="p95 per step and server" style="width:100%;height:auto">']
for i in range(5):
    y = H - B - (H - B - 20) * i / 4
    svg.append(f'<line x1="{L}" y1="{y:.0f}" x2="{W-10}" y2="{y:.0f}" stroke="#ddd"/><text x="{L-6}" y="{y+4:.0f}" font-size="10" text-anchor="end" fill="#555">{mx*i/4/1000:.1f}s</text>')
for gi, n in enumerate(steps):
    bw = gw * 0.8 / max(len(ok), 1)
    for k, m in enumerate(ok):
        s = step(m, n)
        if not s: continue
        h = (H - B - 20) * s["p95"] / mx
        x = L + gi * gw + gw * 0.1 + k * bw
        svg.append(f'<rect x="{x:.1f}" y="{H-B-h:.1f}" width="{bw-1:.1f}" height="{h:.1f}" fill="{COL[k % len(COL)]}"><title>{E(m["label"])} {E(n)} p95 {s["p95"]} ms</title></rect>')
    svg.append(f'<text x="{L + gi*gw + gw/2:.0f}" y="{H-B+16}" font-size="11" text-anchor="middle" fill="#333">{E(n)}</text>')
svg.append("</svg>")
legend = " ".join(f'<span><i style="background:{COL[k % len(COL)]}"></i>{E(m["label"])}</span>' for k, m in enumerate(ok))

if not ok: banner = '<div class="box bad">No server produced results.</div>'
elif first_bad: banner = f'<div class="box bad"><b>Performance went down at {E(first_bad["label"])}</b> (compared with {E(base["label"])}): {E("; ".join(first_bad["flags"]))}</div>'
else: banner = f'<div class="box good"><b>No regression</b> against {E(base["label"])} (threshold +{a.threshold:.0f}% on p95).</div>'

head = "".join(f"<th>{E(n)} p95</th>" for n in steps)
page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Server comparison</title><style>
body{{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#1f2937;max-width:1100px}}h1{{margin:0 0 4px}}.note{{color:#6b7280}}
table{{border-collapse:collapse;width:100%;margin:12px 0}}th,td{{border:1px solid #e5e7eb;padding:6px 8px;text-align:left;vertical-align:top}}th{{background:#f3f4f6}}
.bad{{background:#fee2e2}}.good{{background:#dcfce7}}.box{{padding:10px 14px;border-radius:6px;margin:12px 0}}small{{color:#6b7280}}
.legend span{{margin-right:14px}}.legend i{{display:inline-block;width:12px;height:12px;margin-right:4px;vertical-align:middle}}</style></head><body>
<h1>Server comparison</h1><p class="note">Same test on each server, listed oldest to newest. The first server with results is the baseline; a step is flagged when its 95th percentile is more than {a.threshold:.0f}% slower.</p>
{banner}
<div class="legend">{legend}</div>{"".join(svg)}
<table><tr><th>Server</th>{head}<th>Error rate</th><th>Throughput</th><th>Targets</th><th>Compared with baseline</th></tr>{"".join(rows)}</table>
</body></html>"""
open(a.out, "w", encoding="utf-8").write(page)
print(a.out)
