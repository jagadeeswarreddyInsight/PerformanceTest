"""Report.html (same look as the comparison page) + results.json (input for the dashboard).
Usage: make_report.py <results.jtl> <data_dir> <out_dir> <mode> <runs_per_object> [--ramp S] [--hold S]
                      [--targets targets.json] [--baselines baselines.json] [--label text]"""
import argparse, csv, datetime, json, os, re, statistics
from collections import defaultdict
from html_page import write_page
import basic_report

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
    uf = os.path.join(a.data, f"user_{m['Thread']}.csv")
    if not os.path.exists(uf): continue
    for r in csv.DictReader(open(uf)):
        objuser[r["currentObjectId"]] = int(m["Thread"])
def thread_no(name):   # JMeter thread name ends in "<group>-<thread>", e.g. "... Checkout 1-6" = thread 6
    t = re.search(r"(\d+)-(\d+)$", name or "")
    return int(t.group(2)) if t else None
rows = []
for r in csv.DictReader(open(a.jtl, encoding="utf-8")):
    f = re.findall(r"(\d+)$", r["label"])
    rows.append(dict(kind=re.sub(r"\s+\d+$", "", r["label"]), ms=int(r["elapsed"]), ok=r["success"] == "true",
                     user=(objuser.get(f[0]) if f else None) or thread_no(r.get("threadName")), ts=int(r["timeStamp"]), msg=r["responseMessage"],
                     obj=f[0] if f else "", code=r.get("responseCode", ""), url=r.get("URL", ""),
                     fail=r.get("failureMessage", "")))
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

# error log: every failed request with its full server message (also written as error_log.csv next to results.json)
thread = {int(m["Thread"]): m for m in mp}
error_log = []
for r in sorted(fails, key=lambda x: x["ts"]):
    m = thread.get(r["user"]) or {}
    msg = (r["msg"] or r["fail"] or "(no message)").strip()
    tok = re.search(r"Exception Token: '([0-9a-f-]+)'", msg)
    code = re.search(r"Error Code: '(\w+)'", msg)
    error_log.append(dict(time=r["ts"], sec=round((r["ts"] - t0) / 1000), step=names.get(r["kind"], r["kind"]), user=m.get("User", ""),
                          report=m.get("ReportId", ""), object=r["obj"], http=r["code"], ms=r["ms"],
                          code=code.group(1) if code else ("NullReference" if msg.startswith("Object reference not set") else ""),
                          token=tok.group(1) if tok else "", api=re.sub(r"^https?://[^/]+", "", r["url"]), message=msg))
os.makedirs(a.out, exist_ok=True)
with open(os.path.join(a.out, "error_log.csv"), "w", newline="", encoding="utf-8-sig") as fh:
    w = csv.DictWriter(fh, fieldnames=["time", "sec", "step", "user", "report", "object", "http", "ms", "code", "token", "api", "message"])
    w.writeheader()
    for e in error_log: w.writerow({**e, "time": datetime.datetime.fromtimestamp(e["time"] / 1000).strftime("%Y-%m-%d %H:%M:%S")})
nu = len(mp)
title = (f"{nu} users on {nu} different reports" if a.mode == "DifferentReports" else f"{nu} users sharing one report (different objects)")
summary = dict(label=a.label or a.mode, mode=a.mode, title=title, users=nu, runsPerObject=a.runs, rampSec=a.ramp, holdSec=a.hold,
               durationMin=round(dur_min, 2), requests=tot, failed=len(fails), errorPct=round(err_pct, 3), throughputPerMin=round(tot / dur_min, 1),
               passed=passed, checks=[dict(name=n, ok=o) for n, o in checks], steps=steps, timeline=timeline, usersDetail=users,
               errors=[dict(msg=k, count=n) for k, n in errors], errorLog=error_log[:1000], start=t0)
os.makedirs(a.out, exist_ok=True)
json.dump(summary, open(os.path.join(a.out, "results.json"), "w"), indent=1)

write_page("run_template.html", os.path.join(a.out, "Report.html"), {"kind": "report", "runs": [summary], "generated": datetime.datetime.now().strftime("%Y-%m-%d %H:%M")})
basic_report.write_report(summary, os.path.join(a.out, "Report_basic.html"))   # plain version: tables only, no charts or scripts
print(os.path.join(a.out, "Report.html"), "PASS" if passed else "FAIL")
