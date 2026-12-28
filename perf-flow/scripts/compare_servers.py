"""Compare the same performance test across several servers (versions): rank them, show where performance went down.
Usage: compare_servers.py <out.html> <manifest.json> [--threshold 20] [--warmup-min 3] [--selected selected_reports.csv]
manifest.json = [{"label": "...", "server": "...", "success": true/false, "error": "...", "results": "path/results.json or empty", "dashboard": "file name"}]
Servers are listed oldest -> newest; the first server with results is the baseline.

A step is flagged when its p95 is more than --threshold % slower than the baseline. The flag is
  strong (regression)  when typical times moved too (p50 > threshold/2 or p90 > threshold) - the whole step got slower
  weak  (likely noise) when only the slowest few requests moved - re-run to confirm
The page is a single self-contained HTML file (no internet needed)."""
import argparse, csv, json, os, re, statistics, time
from html_page import write_page
import basic_report

ap = argparse.ArgumentParser()
ap.add_argument("out"); ap.add_argument("manifest")
ap.add_argument("--threshold", type=float, default=20.0)
ap.add_argument("--warmup-min", type=float, default=3.0, help="minutes at the start left out of the steady-state numbers")
ap.add_argument("--selected", default="", help="selected_reports.csv (default: next to the manifest)")
a = ap.parse_args()
T = a.threshold
base_dir = os.path.dirname(os.path.abspath(a.manifest))
man = json.load(open(a.manifest, encoding="utf-8-sig"))
if isinstance(man, dict): man = [man]


def load_results(m):
    p = m.get("results") or ""
    if not p: return None
    first = p if os.path.isabs(p) else os.path.join(base_dir, p)   # relative paths are relative to the manifest
    for c in (first, os.path.join(base_dir, os.path.basename(p.replace("\\", "/")))):
        if c and os.path.exists(c):
            return json.load(open(c, encoding="utf-8-sig"))
    return None


FRIENDLY = {
    "CoreRomReportObjectIsCheckedOutByAnotherUser": "Object is checked out by another user",
    "CoreRomReportObjectIsNotCheckedOut": "Object is not checked out",
    "CoreRomReportObjectCurrentUserNotAssignedToCurrentWorkflowState": "User not assigned to the object's workflow state",
}


def error_key(msg):
    m = re.search(r"Error Code: '(\w+)'", msg or "")
    if m:
        code = m.group(1)
        return code, FRIENDLY.get(code) or re.sub(r"(?<!^)(?=[A-Z])", " ", code.replace("CoreRom", "")).strip()
    msg = (msg or "unknown").strip()
    if msg.startswith("Object reference not set"): return "NullReference", "Server error: null reference"
    return msg[:60], msg[:120]


def agg_errors(lst):
    out = {}
    for e in lst or []:
        code, text = error_key(e.get("msg"))
        out.setdefault(code, {"code": code, "text": text, "count": 0})["count"] += int(e.get("count") or 0)
    return list(out.values())


def steady(tl):
    """Median of the per-minute p95 after the warm-up, ignoring thin minutes at the ramp-down."""
    if not tl: return None
    mx = max(t["req"] for t in tl) or 1
    pts = [t["p95"] for t in tl if t["m"] >= a.warmup_min and t["req"] >= 0.25 * mx and t.get("p95")]
    return statistics.median(pts) if pts else None


def delta(x, b):
    return None if x is None or not b else round((x - b) / b * 100, 1)


# ---- collect ------------------------------------------------------------------------------------------
S, steps, first_r = [], [], None
for i, m in enumerate(man):
    r = load_results(m)
    s = {"i": i, "label": m.get("label") or f"Server {i + 1}", "server": m.get("server", ""), "ok": bool(r),
         "error": (m.get("error") or "") if r else (m.get("error") or "no results"), "dashboard": m.get("dashboard") or "", "report": ""}
    if s["dashboard"]:
        rep = s["dashboard"].replace("Dashboard", "Report")
        if os.path.exists(os.path.join(base_dir, rep)): s["report"] = rep
    if r:
        first_r = first_r or r
        for x in r.get("steps", []):
            if x["name"] not in steps: steps.append(x["name"])
        s.update(steps={x["name"]: {k: x.get(k) for k in ("count", "errors", "p50", "p90", "p95", "max", "avg", "target", "verdict")} for x in r.get("steps", [])},
                 errorPct=r.get("errorPct", 0) or 0, failed=r.get("failed", 0), requests=r.get("requests", 0),
                 throughput=r.get("throughputPerMin", 0) or 0, duration=r.get("durationMin", 0), passed=bool(r.get("passed")),
                 checks=r.get("checks", []), errors=agg_errors(r.get("errors")), start=r.get("start"),
                 errorLog=[dict(e, key=error_key(e.get("message"))[0], friendly=error_key(e.get("message"))[1]) for e in (r.get("errorLog") or [])[:500]],
                 errorLogCsv=f"error_log_{i + 1}.csv" if os.path.exists(os.path.join(base_dir, f"error_log_{i + 1}.csv")) else "",
                 timeline=[{"m": t["minute"], "req": t["req"], "err": t.get("err", 0), "p50": t.get("p50"), "p95": t.get("p95")} for t in r.get("timeline", [])])
        s["steady"] = steady(s["timeline"])
    S.append(s)

ok = [s for s in S if s["ok"]]
base = ok[0] if ok else None

# ---- compare with baseline and with the previous version -----------------------------------------------
prev = None
for s in ok:
    s["vsBase"], s["flags"], s["vsPrev"] = {}, [], {}
    for n in steps:
        c, b = s["steps"].get(n), base["steps"].get(n)
        if not c or not b: continue
        s["vsBase"][n] = {k: delta(c.get(k), b.get(k)) for k in ("p50", "p90", "p95", "avg", "max")}
        if prev and prev["steps"].get(n): s["vsPrev"][n] = delta(c.get("p95"), prev["steps"][n].get("p95"))
        if s is base: continue
        d = s["vsBase"][n]
        if (d["p95"] or 0) > T:
            strong = (d["p50"] or 0) > T / 2 or (d["p90"] or 0) > T
            s["flags"].append({"what": f"{n} p95", "delta": d["p95"], "strong": strong,
                               "why": f"p50 {d['p50']:+.0f}%, p90 {d['p90']:+.0f}%" if d["p50"] is not None and d["p90"] is not None else ""})
    s["steadyDelta"] = delta(s["steady"], base["steady"])
    if s is not base:
        if (s["steadyDelta"] or 0) > T:
            s["flags"].append({"what": "Steady-state p95", "delta": s["steadyDelta"], "strong": True, "why": f"after the first {a.warmup_min:g} min"})
        if s["errorPct"] > base["errorPct"] + 0.5:
            s["flags"].append({"what": "Error rate", "delta": None, "strong": True, "why": f"{s['errorPct']:.2f}% vs {base['errorPct']:.2f}%"})
    s["worstPrev"] = max([v for v in s["vsPrev"].values() if v is not None], default=None)
    faster = s is not base and all((v["p95"] or 0) < -T for v in s["vsBase"].values()) and s["vsBase"]
    s["status"] = ("baseline" if s is base else "regressed" if any(f["strong"] for f in s["flags"])
                   else "weak" if s["flags"] else "faster" if faster else "ok")
    prev = s
for s in S:
    if not s["ok"]: s["status"] = "failed"

# ---- score and rank (100 = best on every measure) ------------------------------------------------------
if ok:
    best95 = {n: min(s["steps"][n]["p95"] for s in ok if s["steps"].get(n) and s["steps"][n]["p95"]) for n in steps
              if any(s["steps"].get(n) and s["steps"][n]["p95"] for s in ok)}
    best50 = {n: min(s["steps"][n]["p50"] for s in ok if s["steps"].get(n) and s["steps"][n]["p50"]) for n in steps
              if any(s["steps"].get(n) and s["steps"][n]["p50"] for s in ok)}
    top_thr = max(s["throughput"] for s in ok) or 1
    for s in ok:
        r95 = [best95[n] / s["steps"][n]["p95"] for n in best95 if s["steps"].get(n) and s["steps"][n]["p95"]]
        r50 = [best50[n] / s["steps"][n]["p50"] for n in best50 if s["steps"].get(n) and s["steps"][n]["p50"]]
        parts = {"p95": statistics.mean(r95) if r95 else 0, "p50": statistics.mean(r50) if r50 else 0,
                 "throughput": s["throughput"] / top_thr, "errors": max(0.0, 1 - s["errorPct"] / 2)}
        s["scoreParts"] = {k: round(v * 100, 1) for k, v in parts.items()}
        s["score"] = round(100 * (0.5 * parts["p95"] + 0.2 * parts["p50"] + 0.15 * parts["throughput"] + 0.15 * parts["errors"]), 1)
        s["fastestOn"] = [n for n in best95 if s["steps"].get(n) and s["steps"][n]["p95"] == best95[n]]
    for k, s in enumerate(sorted(ok, key=lambda x: -x["score"])): s["rank"] = k + 1
best = max(ok, key=lambda x: x["score"]) if ok else None
first_bad = next((s for s in ok if s["status"] == "regressed"), None) or next((s for s in ok if s["status"] == "weak"), None)


# ---- "in simple words": each release against the one just before it ------------------------------------
def simple_status(overall, changes):
    """Mixed = one step 20%+ slower and another 20%+ faster; otherwise size words on the overall p95 change."""
    if any(v >= 20 for v in changes) and any(v <= -20 for v in changes): return "mixed", "Mixed"
    if abs(overall) < 2: return "same", "About the same"
    size = "Slightly " if abs(overall) < 10 else "Much " if abs(overall) >= 30 else ""
    return ("good", (size + "faster").capitalize()) if overall < 0 else ("bad", (size + "slower").capitalize())


prev = None
for s in ok:
    s["simple"] = {"cls": "base", "label": "Starting point", "prev": None, "overall": None, "steps": {}}
    if prev:
        both = [n for n in steps if (s["steps"].get(n) or {}).get("p95") and (prev["steps"].get(n) or {}).get("p95")]
        if both:
            ch = {n: delta(s["steps"][n]["p95"], prev["steps"][n]["p95"]) for n in both}
            overall = delta(sum(s["steps"][n]["p95"] for n in both), sum(prev["steps"][n]["p95"] for n in both))
            cls, label = simple_status(overall, list(ch.values()))
            s["simple"] = {"cls": cls, "label": label, "prev": prev["i"], "overall": overall, "steps": ch}
    prev = s

# ---- the reports that were used ------------------------------------------------------------------------
sel_path = a.selected or os.path.join(base_dir, "selected_reports.csv")
reports = list(csv.DictReader(open(sel_path, encoding="utf-8-sig"))) if os.path.exists(sel_path) else []

data = {
    "generated": time.strftime("%Y-%m-%d %H:%M"), "threshold": T, "warmup": a.warmup_min, "steps": steps,
    "meta": {k: (first_r or {}).get(k) for k in ("title", "mode", "users", "rampSec", "holdSec", "runsPerObject")},
    "reports": [{"id": r.get("ReportId"), "name": r.get("Name"), "objects": r.get("Objects"), "total": r.get("TotalObjects")} for r in reports],
    "servers": S, "baseline": base["i"] if base else None, "best": best["i"] if best else None,
    "firstBad": {"i": first_bad["i"], "strong": first_bad["status"] == "regressed"} if first_bad else None,
}

write_page("compare_template.html", a.out, data)
basic_report.write_compare(data, os.path.join(os.path.dirname(os.path.abspath(a.out)), "Compare_basic.html"))   # plain version

# ---- short text summary (for the job log / step summary) -----------------------------------------------
print(a.out)
for s in sorted(S, key=lambda x: x.get("rank", 99)):
    if not s["ok"]: print(f"  -  {s['label']}: did not finish ({s['error']})"); continue
    fl = "; ".join(x["what"] + " " + ("+%.0f%%" % x["delta"] if x["delta"] is not None else x["why"]) + ("" if x["strong"] else " (weak)") for x in s["flags"])
    print("  #%d %s: score %s, status %s%s" % (s["rank"], s["label"], s["score"], s["status"], " (" + fl + ")" if fl else ""))
if best: print(f"Best host: {best['label']}")
if first_bad: print(("Performance went down at " if first_bad["status"] == "regressed" else "Possible slowdown (likely noise) at ") + first_bad["label"])
