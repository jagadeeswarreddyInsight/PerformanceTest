"""Single-file performance dashboard from one or more results.json files.
Usage: make_dashboard.py <out.html> <results.json> [<results.json> ...]"""
import argparse, csv, html, json, os

ap = argparse.ArgumentParser()
ap.add_argument("out"); ap.add_argument("results_pos", nargs="*"); ap.add_argument("--results", action="append", default=[])
ap.add_argument("--status", default=""); ap.add_argument("--visibility", default="")
a = ap.parse_args()
out = a.out
runs = [json.load(open(f, encoding="utf-8")) for f in a.results_pos + a.results]
status = json.load(open(a.status, encoding="utf-8-sig")) if a.status and os.path.exists(a.status) else None
vis = list(csv.DictReader(open(a.visibility, encoding="utf-8-sig"))) if a.visibility and os.path.exists(a.visibility) else []


def pipeline_section():
    """Stage progress, error and what the test users could see. Present even when the run failed before any load."""
    if not status:
        return ""
    ok = status.get("success")
    col = {"passed": GOOD, "failed": BAD, "running": B}
    rows = "".join(f"<tr><td>{E(s['name'])}</td><td style='color:{col.get(s['status'], 'inherit')};font-weight:600'>{E(s['status'].upper())}</td>"
                   f"<td>{s['seconds']} s</td><td>{E(s.get('message') or '')}</td></tr>" for s in status.get("stages", []))
    err = f'<div class="box" style="border-left:6px solid {BAD}"><b>Run stopped:</b> {E(status["error"])}</div>' if status.get("error") else ""
    v = ""
    if vis:
        admin = sum(max(int(r["Admin"] or 0), 0) for r in vis); user = sum(max(int(r["User"] or 0), 0) for r in vis)
        bad = [r for r in vis if int(r["Admin"] or 0) > 0 and r["Admin"] != r["User"]]
        v = (f"<h3>What the test user can see</h3><p>Administrator sees <b>{admin}</b> Word/Excel objects in {sum(1 for r in vis if int(r['Admin'] or 0) > 0)} of {len(vis)} reports; "
             f"the test user sees <b>{user}</b>. {len(bad)} report(s) differ.</p>")
        if bad:
            v += ("<details open><summary>Reports that differ</summary><div class='scroll'><table><tr><th>Report</th><th>Administrator</th><th>Test user</th></tr>"
                  + "".join(f"<tr><td>{r['ReportId']}</td><td>{r['Admin']}</td><td>{r['User']}</td></tr>" for r in bad[:40]) + "</table></div></details>")
    note = "" if runs else '<p class="note">No load-test results exist for this run: it stopped before the test started.</p>'
    return (f'<section class="card"><h2>Pipeline run: {"succeeded" if ok else "FAILED"}</h2>'
            f'<p class="note">{E(status.get("mode", ""))} &middot; {status.get("users", "")} users &middot; {E(status.get("server", ""))} &middot; finished {E(status.get("finishedAt", "")[:19])}</p>'
            f'{err}<div class="scroll"><table><tr><th>Step</th><th>Status</th><th>Time</th><th>Message</th></tr>{rows}</table></div>{v}{note}</section>')
E = html.escape
sec = lambda ms: f"{ms/1000:.2f} s"
GOOD, BAD, A, B, GRID = "#12805c", "#b42318", "#2563eb", "#d97706", "#e3e7ee"


def bars(steps):
    """p50 and p95 per step, with the target as a tick."""
    mx = max([s["p95"] for s in steps] + [s["target"] or 0 for s in steps] + [1]) * 1.1
    h = 38 * len(steps) + 30
    o = [f'<svg viewBox="0 0 640 {h}" role="img" aria-label="Response time per step" style="width:100%;height:auto">']
    for i, s in enumerate(steps):
        y = 14 + i * 38
        w50, w95 = s["p50"] / mx * 430, s["p95"] / mx * 430
        o.append(f'<text x="0" y="{y+13}" font-size="13" fill="currentColor">{E(s["name"])}</text>')
        o.append(f'<rect x="100" y="{y}" width="{max(w95,1):.0f}" height="12" rx="3" fill="{B}" opacity=".85"/>')
        o.append(f'<rect x="100" y="{y+14}" width="{max(w50,1):.0f}" height="12" rx="3" fill="{A}"/>')
        if s["target"]:
            tx = 100 + s["target"] / mx * 430
            o.append(f'<line x1="{tx:.0f}" x2="{tx:.0f}" y1="{y-4}" y2="{y+30}" stroke="{BAD}" stroke-width="2" stroke-dasharray="3 2"/>')
        o.append(f'<text x="{100+max(w95,1)+6:.0f}" y="{y+11}" font-size="12" fill="currentColor">p95 {sec(s["p95"])}</text>')
        o.append(f'<text x="{100+max(w50,1)+6:.0f}" y="{y+25}" font-size="12" fill="currentColor">median {sec(s["p50"])}</text>')
    o.append("</svg>")
    return "".join(o)


def line(tl):
    """p95 (left axis) and requests/min (bars) per minute."""
    if len(tl) < 2:
        return "<p>Too short for a timeline (needs at least 2 minutes).</p>"
    W, H, L, Bm = 640, 220, 44, 24
    mxp = max(t["p95"] for t in tl) * 1.1 or 1
    mxr = max(t["req"] for t in tl) or 1
    n = len(tl); bw = (W - L) / n
    o = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Response time over time" style="width:100%;height:auto">']
    for g in range(5):
        y = 10 + (H - Bm - 10) * g / 4
        o.append(f'<line x1="{L}" x2="{W}" y1="{y:.0f}" y2="{y:.0f}" stroke="{GRID}"/>')
        o.append(f'<text x="0" y="{y+4:.0f}" font-size="11" fill="currentColor">{mxp*(4-g)/4/1000:.1f}s</text>')
    for i, t in enumerate(tl):
        bh = t["req"] / mxr * 60
        o.append(f'<rect x="{L+i*bw+1:.0f}" y="{H-Bm-bh:.0f}" width="{max(bw-2,1):.0f}" height="{bh:.0f}" fill="{A}" opacity=".18"/>')
    pts = " ".join(f"{L+i*bw+bw/2:.0f},{10+(H-Bm-10)*(1-t['p95']/mxp):.0f}" for i, t in enumerate(tl))
    o.append(f'<polyline points="{pts}" fill="none" stroke="{B}" stroke-width="2"/>')
    for i, t in enumerate(tl):
        if t["err"]:
            o.append(f'<circle cx="{L+i*bw+bw/2:.0f}" cy="{H-Bm-4}" r="4" fill="{BAD}"><title>minute {t["minute"]}: {t["err"]} failed</title></circle>')
    o.append(f'<text x="{L}" y="{H-6}" font-size="11" fill="currentColor">minute 0</text><text x="{W-60}" y="{H-6}" font-size="11" fill="currentColor">minute {tl[-1]["minute"]}</text></svg>')
    o.append(f'<p class="note"><span style="color:{B}">&#9632;</span> 95th percentile response time &nbsp; <span style="color:{A}">&#9632;</span> requests per minute (max {mxr}) &nbsp; <span style="color:{BAD}">&#9679;</span> minute with failures</p>')
    return "".join(o)


def card(r):
    tiles = [("Result", "PASSED" if r["passed"] else "FAILED", GOOD if r["passed"] else BAD),
             ("Users", str(r["users"]), None), ("Requests", f"{r['requests']:,}", None),
             ("Error rate", f"{r['errorPct']:.2f}%", BAD if r["failed"] else GOOD),
             ("Throughput", f"{r['throughputPerMin']:.0f}/min", None), ("Duration", f"{r['durationMin']:.1f} min", None)]
    t = "".join(f'<div class="tile"><span>{k}</span><b style="color:{c or "inherit"}">{v}</b></div>' for k, v, c in tiles)
    chk = "".join(f'<li style="color:{GOOD if c["ok"] else BAD}">{"PASS" if c["ok"] else "FAIL"}: {E(c["name"])}</li>' for c in r["checks"])
    st = "".join(f"<tr><td>{E(s['name'])}</td><td>{s['count']}</td><td>{sec(s['p50'])}</td><td>{sec(s['p95'])}</td><td>{sec(s['max'])}</td>"
                 f"<td>{sec(s['target']) if s['target'] else '-'}</td><td style='color:{GOOD if s['verdict']=='PASS' else BAD if s['verdict']=='FAIL' else 'inherit'}'>{s['verdict']}</td><td>{s['errors']}</td></tr>" for s in r["steps"])
    us = "".join(f"<tr><td>{E(u['user'])}</td><td>Report {u['report']}</td><td>{u['objects']}</td><td>{u['requests']}</td><td>{u['errors']}</td><td>{sec(u['p50'])}</td></tr>" for u in r["usersDetail"])
    er = "".join(f"<li><b>{e['count']}x</b> {E(e['msg'])}</li>" for e in r["errors"]) or "<li>No failures.</li>"
    prof = f"ramp {r['rampSec']}s + hold {r['holdSec']}s" if r["holdSec"] else "one pass over each user's objects"
    return f"""<section class="card"><h2>{E(r['title'])}</h2><p class="note">{E(r['label'])} &middot; {prof}</p>
<div class="tiles">{t}</div><ul class="checks">{chk}</ul>
<div class="grid"><div><h3>Response time per step</h3>{bars(r['steps'])}<p class="note"><span style="color:{A}">&#9632;</span> median &nbsp; <span style="color:{B}">&#9632;</span> 95th percentile &nbsp; <span style="color:{BAD}">|</span> target</p></div>
<div><h3>Response time over the run</h3>{line(r['timeline'])}</div></div>
<div class="scroll"><table><tr><th>Step</th><th>Requests</th><th>Median</th><th>95th pct</th><th>Slowest</th><th>Target</th><th>Verdict</th><th>Failed</th></tr>{st}</table></div>
<details><summary>Per user</summary><div class="scroll"><table><tr><th>User</th><th>Report</th><th>Objects</th><th>Requests</th><th>Failed</th><th>Median</th></tr>{us}</table></div></details>
<details><summary>Failures by message</summary><ul>{er}</ul></details></section>"""


cmp_rows = "".join(f"<tr><td>{E(r['title'])}</td><td>{'PASSED' if r['passed'] else 'FAILED'}</td><td>{r['users']}</td><td>{r['requests']:,}</td><td>{r['errorPct']:.2f}%</td>"
                   + "".join(f"<td>{sec(next((s['p95'] for s in r['steps'] if s['name']==n), 0))}</td>" for n in ("Checkout", "Check-in", "Full refresh"))
                   + "</tr>" for r in runs)
css = f"""body{{font:16px/1.5 system-ui,Segoe UI,Arial;margin:0;background:#f6f7f9;color:#1c2430}}main{{max-width:1100px;margin:auto;padding:24px 16px 48px}}
h1{{font-size:26px;margin:0}}h2{{font-size:20px;margin:0}}h3{{font-size:15px;margin:14px 0 6px}}.note{{font-size:13px;color:#5b6676;margin:4px 0}}
.card{{background:#fff;border:1px solid {GRID};border-radius:12px;padding:16px 18px;margin:18px 0}}.tiles{{display:flex;flex-wrap:wrap;gap:10px;margin:12px 0}}
.tile{{flex:1 1 130px;border:1px solid {GRID};border-radius:10px;padding:8px 12px}}.tile span{{display:block;font-size:12px;color:#5b6676}}.tile b{{font-size:22px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:18px}}.checks{{margin:6px 0;padding-left:20px;font-weight:600}}
table{{width:100%;border-collapse:collapse}}th,td{{padding:7px 9px;border-bottom:1px solid {GRID};text-align:left}}th{{background:#f0f2f6}}.scroll{{overflow-x:auto;margin-top:10px}}
details{{margin-top:10px}}summary{{cursor:pointer;font-weight:600}}
@media(prefers-color-scheme:dark){{body{{background:#12161c;color:#e8ecf2}}.card{{background:#1a2029;border-color:#2b3340}}.tile,th,td{{border-color:#2b3340}}th{{background:#222a36}}.note{{color:#9aa6b8}}}}"""
page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>CDM performance dashboard</title><style>{css}</style></head><body><main>
<h1>CDM performance dashboard</h1><p class="note">Check-out, check-in and full refresh under parallel users. Targets from the CDM Performance Test Plan.</p>
{pipeline_section()}
{('<section class="card"><h2>Summary</h2><div class="scroll"><table><tr><th>Scenario</th><th>Result</th><th>Users</th><th>Requests</th><th>Errors</th><th>Check-out p95</th><th>Check-in p95</th><th>Refresh p95</th></tr>' + cmp_rows + '</table></div></section>') if runs else ''}
{''.join(card(r) for r in runs)}</main></body></html>"""
open(out, "w", encoding="utf-8").write(page)
print(out)
