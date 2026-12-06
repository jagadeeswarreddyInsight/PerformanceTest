"""Plain-language HTML report + results.json (input for the dashboard).
Usage: make_report.py <results.jtl> <data_dir> <out_dir> <mode> <runs_per_object> [--ramp S] [--hold S]
                      [--targets targets.json] [--baselines baselines.json] [--label text]"""
import argparse, csv, json, os, re, statistics
from collections import defaultdict

ap = argparse.ArgumentParser()
ap.add_argument("jtl"); ap.add_argument("data"); ap.add_argument("out"); ap.add_argument("mode"); ap.add_argument("runs")
ap.add_argument("--ramp", type=int, default=0); ap.add_argument("--hold", type=int, default=0)
ap.add_argument("--targets", default=""); ap.add_argument("--baselines", default=""); ap.add_argument("--label", default="")
a = ap.parse_args()
here = os.path.dirname(os.path.abspath(__file__))
def load(path, default):
    path = path or default
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
T = load(a.targets, os.path.join(here, "..", "targets.json")); B = load(a.baselines, os.path.join(here, "..", "baselines.json"))

mp = list(csv.DictReader(open(os.path.join(a.data, "mapping.csv"))))
objuser = {}
for m in mp:
    for r in csv.DictReader(open(os.path.join(a.data, f"user_{m['Thread']}.csv"))):
        objuser[r["currentObjectId"]] = int(m["Thread"])
rows = []
for r in csv.DictReader(open(a.jtl, encoding="utf-8")):
    f = re.findall(r"(\d+)$", r["label"])
    rows.append(dict(kind=re.sub(r"\s+\d+$", "", r["label"]), ms=int(r["elapsed"]), ok=r["success"] == "true",
                     user=objuser.get(f[0]) if f else None, ts=int(r["timeStamp"]), msg=r["responseMessage"]))
if not rows:
    raise SystemExit("no samples in " + a.jtl)
t0 = min(r["ts"] for r in rows); t1 = max(r["ts"] + r["ms"] for r in rows)
dur_min = max((t1 - t0) / 60000, 1 / 60)

def pct(v, q):
    v = sorted(v); return v[min(len(v) - 1, int(-(-len(v) * q // 100)) - 1)] if v else 0
names = {"CDM Checkout Report Object": "Checkout", "CDM UpdateReportObject - Checkin": "Check-in", "CDM Full refresh Object Id": "Full refresh"}
steps = []
for k, n in names.items():
    sel = [r for r in rows if r["kind"] == k]; v = [r["ms"] for r in sel]
    err = sum(1 for r in sel if not r["ok"])
    target = T.get("p95Ms", {}).get(n)
    if n == "Full refresh" and B.get(n):
        target = B[n] * T.get("refreshFactor", 1.5)
    p95 = pct(v, 95)
    steps.append(dict(name=n, count=len(v), errors=err, p50=statistics.median(v) if v else 0, p90=pct(v, 90), p95=p95,
                      max=max(v) if v else 0, avg=statistics.mean(v) if v else 0, target=target,
                      verdict=("n/a" if target is None or not v else "PASS" if p95 <= target else "FAIL")))
fails = [r for r in rows if not r["ok"]]; tot = len(rows)
err_pct = len(fails) / tot * 100
ci = next(s for s in steps if s["name"] == "Check-in"); ci_err_pct = ci["errors"] / ci["count"] * 100 if ci["count"] else 0
checks = [("Every step within its 95th-percentile target", all(s["verdict"] != "FAIL" for s in steps)),
          (f"Error rate under {T.get('maxErrorPct', 1)}% ({err_pct:.2f}%)", err_pct < T.get("maxErrorPct", 1)),
          (f"Check-in errors at most {T.get('maxCheckinErrorPct', 0)}% ({ci_err_pct:.2f}%)", ci_err_pct <= T.get("maxCheckinErrorPct", 0))]
passed = all(c[1] for c in checks)

tl = defaultdict(list)
for r in rows: tl[int((r["ts"] - t0) // 60000)].append(r)
timeline = [dict(minute=m, req=len(v), err=sum(1 for r in v if not r["ok"]), p50=statistics.median([r["ms"] for r in v]), p95=pct([r["ms"] for r in v], 95))
            for m, v in sorted(tl.items())]
users = []
for m in mp:
    v = [r for r in rows if r["user"] == int(m["Thread"])]
    users.append(dict(user=m["User"], report=m["ReportId"], objects=int(m["Objects"]), requests=len(v), errors=sum(1 for r in v if not r["ok"]),
                      p50=statistics.median([r["ms"] for r in v]) if v else 0))
ec = defaultdict(int)
for r in fails: ec[r["msg"][:110] or "(no message)"] += 1
errors = sorted(ec.items(), key=lambda x: -x[1])[:8]
nu = len(mp)
title = (f"{nu} users on {nu} different reports" if a.mode == "DifferentReports" else f"{nu} users sharing one report (different objects)")
summary = dict(label=a.label or a.mode, mode=a.mode, title=title, users=nu, runsPerObject=a.runs, rampSec=a.ramp, holdSec=a.hold,
               durationMin=round(dur_min, 2), requests=tot, failed=len(fails), errorPct=round(err_pct, 3), throughputPerMin=round(tot / dur_min, 1),
               passed=passed, checks=[dict(name=n, ok=o) for n, o in checks], steps=steps, timeline=timeline, usersDetail=users,
               errors=[dict(msg=k, count=n) for k, n in errors], start=t0)
os.makedirs(a.out, exist_ok=True)
json.dump(summary, open(os.path.join(a.out, "results.json"), "w"), indent=1)

what = ("Each user works only on their own report." if a.mode == "DifferentReports"
        else "The report's objects were split between the users with no overlap, so nobody touches the same object.")
profile = (f"Users were added over {a.ramp}s, then the load was held; total {a.ramp + a.hold}s." if a.hold else "Each user went once through their objects.")
sec = lambda ms: f"{ms/1000:.2f} s"
kt = "".join(f"<tr><td>{s['name']}</td><td>{s['count']}</td><td>{sec(s['p50'])}</td><td>{sec(s['p95'])}</td><td>{sec(s['max'])}</td>"
             f"<td>{sec(s['target']) if s['target'] else '-'}</td><td class='{s['verdict']}'>{s['verdict']}</td><td>{s['errors']}</td></tr>" for s in steps)
ct = "".join(f"<li class='{'PASS' if o else 'FAIL'}'>{'PASS' if o else 'FAIL'}: {n}</li>" for n, o in checks)
ut = "".join(f"<tr><td>{u['user']}</td><td>Report {u['report']}</td><td>{u['objects']}</td><td>{u['requests']}</td><td>{u['errors']}</td><td>{sec(u['p50'])}</td></tr>" for u in users)
et = "".join(f"<li><b>{n}x</b> {k}</li>" for k, n in errors) or "<li>No failures.</li>"
css = ("body{font:16px/1.5 system-ui,Segoe UI,Arial;margin:0;background:#f6f7f9;color:#1c2430}main{max-width:960px;margin:auto;padding:24px 16px 48px}"
       "h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:28px 0 8px}.box{background:#fff;border:1px solid #e3e7ee;border-radius:10px;padding:14px 16px;margin:12px 0}"
       "table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e3e7ee}th,td{padding:8px 10px;border-bottom:1px solid #e3e7ee;text-align:left}th{background:#f0f2f6}"
       ".PASS{color:#12805c;font-weight:600}.FAIL{color:#b42318;font-weight:600}.n\\/a{color:#6b7280}.bad{border-left:6px solid #b42318}.good{border-left:6px solid #12805c}.scroll{overflow-x:auto}")
page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>{css}</style></head><body><main>
<h1>{title}</h1>
<p>{what} {profile} Each user did checkout, check-in and full refresh on their objects. Duration {dur_min:.1f} min.</p>
<div class="box {'good' if passed else 'bad'}"><b>{'PASSED' if passed else 'FAILED'}</b>: {tot:,} requests, {len(fails)} failed ({err_pct:.2f}%), {summary['throughputPerMin']} requests/min.<ul>{ct}</ul></div>
<h2>How long each step takes</h2><div class="scroll"><table><tr><th>Step</th><th>Requests</th><th>Typical (median)</th><th>95 in 100 faster than</th><th>Slowest</th><th>Target (95th)</th><th>Verdict</th><th>Failed</th></tr>{kt}</table></div>
<p>Targets come from the performance test plan (targets.json). Full refresh is judged only when a single-user baseline exists (baselines.json).</p>
<h2>Each user</h2><div class="scroll"><table><tr><th>User</th><th>Report</th><th>Objects</th><th>Requests</th><th>Failed</th><th>Typical wait</th></tr>{ut}</table></div>
<h2>Failures by message</h2><div class="box"><ul>{et}</ul></div></main></body></html>"""
open(os.path.join(a.out, "Report.html"), "w", encoding="utf-8").write(page)
print(os.path.join(a.out, "Report.html"), "PASS" if passed else "FAIL")
