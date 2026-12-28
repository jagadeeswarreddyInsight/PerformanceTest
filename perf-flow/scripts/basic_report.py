"""Basic (plain) versions of the report pages: white page, plain tables, no charts and no scripts.

They sit next to the advanced pages (Report.html / Compare.html), open in any browser or mail client and print cleanly.
  write_report(summary, out)  -> Report_basic.html for one run   (summary = the results.json dict)
  write_compare(data, out)    -> Compare_basic.html             (data = the dict compare_servers.py gives Compare.html)
"""
import collections, datetime, html, re

CSS = """body{font:14px Arial,Helvetica,sans-serif;color:#222;background:#fff;margin:24px;max-width:1200px}
h1{font-size:20px;margin:0 0 4px}h2{font-size:16px;margin:24px 0 8px;border-bottom:1px solid #ccc;padding-bottom:3px}
.meta{color:#555;margin:0 0 12px}.note{color:#666;font-size:12px}
table{border-collapse:collapse;margin:4px 0 8px}th,td{border:1px solid #bbb;padding:4px 8px;text-align:left;vertical-align:top}
th{background:#f0f0f0}table.kv th{width:170px}table.small{font-size:12px}
.good{color:#1a7f37;font-weight:bold}.bad{color:#c62828;font-weight:bold}
.card{border:1px solid #ccc;border-left:6px solid #607d8b;padding:8px 12px;margin:8px 0;max-width:860px;line-height:1.6;break-inside:avoid}
.card.good{border-left-color:#1a7f37}.card.bad{border-left-color:#c62828}.card.mixed{border-left-color:#d4a106}.card.same{border-left-color:#777}
.card .rel{font-weight:bold;font-size:15px;margin-right:10px}.card .place{float:right}.card .steps{color:#555;font-size:13px}
.badge{padding:1px 8px;border-radius:10px;font-size:12px;font-weight:bold;color:#fff;background:#607d8b}
.badge.good{background:#1a7f37}.badge.bad{background:#c62828}.badge.mixed{background:#b38600}.badge.same{background:#777}
@media print{body{margin:0}}"""

e = lambda x: html.escape("" if x is None else str(x))


def ms(v):
    if v in (None, ""):
        return "-"
    v = float(v)
    return f"{v / 1000:.2f} s" if v >= 1000 else f"{v:.0f} ms"


def when(t):
    try:
        return datetime.datetime.fromtimestamp(t / 1000).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return e(t)


def passfail(ok):
    return '<span class="good">Pass</span>' if ok else '<span class="bad">Fail</span>'


def table(head, rows, cls=""):
    out = [f"<table{' class=' + chr(34) + cls + chr(34) if cls else ''}><tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>"]
    out += ["<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows]
    return "".join(out) + "</table>"


def page(title, body):
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{e(title)}</title><style>{CSS}</style></head>"
            f"<body>{body}</body></html>")


def error_log(rows, first=()):
    """Every failed request; `first` = extra leading columns as (header, function(row))."""
    head = [h for h, _ in first] + ["Time", "Step", "User", "Report", "Object", "HTTP", "ms", "Error code", "Token", "Message"]
    body = [[f(x) for _, f in first] + [when(x.get("time")), e(x.get("step")), e(x.get("user")), e(x.get("report")),
             e(x.get("object")), e(x.get("http")), e(x.get("ms")), e(x.get("code")), e(x.get("token")),
             e((x.get("message") or "")[:200])] for x in rows]
    return table(head, body, "small") if body else "<p>No failed requests.</p>"


# ---------------- one run ----------------
def write_report(r, out, server=""):
    steps = r.get("steps", [])
    P = [f"<h1>CDM performance run - {e(r.get('title') or r.get('label'))}</h1>",
         f"<p class='meta'>{e(server) + ' &nbsp;|&nbsp; ' if server else ''}Mode {e(r.get('mode'))} &nbsp;|&nbsp; {e(r.get('users'))} users"
         f" &nbsp;|&nbsp; {e(r.get('runsPerObject'))} run(s) per object &nbsp;|&nbsp; ramp {e(r.get('rampSec'))} s, hold {e(r.get('holdSec'))} s"
         f" &nbsp;|&nbsp; started {when(r['start']) if r.get('start') else '-'} &nbsp;|&nbsp; {float(r.get('durationMin') or 0):.1f} min</p>",
         f"<h2>1. Result: {'<span class=good>PASSED</span>' if r.get('passed') else '<span class=bad>FAILED</span>'}</h2>",
         table(["Requests", "Failed", "Error %", "Requests/min"],
               [[f"{r.get('requests', 0):,}", e(r.get("failed")), f"{float(r.get('errorPct') or 0):.2f}%", e(r.get("throughputPerMin"))]]),
         table(["Check", "Result"], [[e(c["name"]), passfail(c["ok"])] for c in r.get("checks", [])]),
         "<h2>2. Steps</h2>",
         table(["Step", "Requests", "Errors", "p50", "p90", "p95", "Average", "Max", "Target (p95)", "Result"],
               [[e(v["name"]), e(v.get("count")), e(v.get("errors")), ms(v.get("p50")), ms(v.get("p90")), ms(v.get("p95")),
                 ms(v.get("avg")), ms(v.get("max")), ms(v.get("target")), passfail(v.get("verdict") == "PASS") if v.get("target") else "-"]
                for v in steps]),
         "<p class='note'>p95 = 95% of requests were faster than this.</p>"]
    tl = r.get("timeline", [])
    if tl:
        P += ["<h2>3. Per minute</h2>",
              table(["Minute", "Requests", "Errors", "p50", "p95"],
                    [[e(t.get("minute", t.get("m"))), e(t.get("req")), e(t.get("err") or ""), ms(t.get("p50")), ms(t.get("p95"))] for t in tl], "small")]
    ud = r.get("usersDetail", [])
    if ud:
        keys = [k for k in ud[0] if not isinstance(ud[0][k], (list, dict))]
        P += ["<h2>4. Users</h2>", table([e(k) for k in keys], [[ms(u.get(k)) if k.startswith("p") and k[1:].isdigit() else e(u.get(k)) for k in keys] for u in ud], "small")]
    errs = r.get("errors", [])
    if errs:
        P += ["<h2>5. Errors by type</h2>", table(["Error", "Count"], [[e((x.get("msg") or x.get("text") or x.get("code") or "")[:160]), e(x.get("count"))] for x in errs])]
    log = r.get("errorLog", [])
    P += ["<h2>6. Error log (every failed request)</h2>", error_log(log)]
    if r.get("failed") and len(log) < r["failed"]:
        P.append(f"<p class='note'>Showing the first {len(log)} of {r['failed']} failed requests; error_log.csv has all of them.</p>")
    open(out, "w", encoding="utf-8").write(page("CDM performance run (basic)", "".join(P)))


# ---------------- several servers ----------------

def simple_words(S, names):
    """Plain-language block: each release against the one just before it, and its place out of all servers."""
    ok = [s for s in S if s.get("ok") and s.get("simple")]
    if not ok:
        return ""

    def word(v):
        return "no change" if v is None or round(abs(v)) == 0 else f"{abs(v):.0f}% {'faster' if v < 0 else 'slower'}"

    def tone(v):
        return "" if v is None or abs(v) < 2 else ("good" if v < 0 else "bad")

    n, cards = len(ok), []   # place among the servers that finished
    for s in ok:
        k, sm = s["i"], s["simple"]
        r = s.get("rank") or 0
        place = f"{r}{'st' if r % 10 == 1 and r != 11 else 'nd' if r % 10 == 2 and r != 12 else 'rd' if r % 10 == 3 and r != 13 else 'th'} of {n}" + (" (best)" if s.get("rank") == 1 else " (worst)" if s.get("rank") == n and n > 1 else "")
        if sm.get("prev") is None:
            body = "<div>Oldest release - nothing before it to compare with.</div>"
        else:
            note = " (some steps faster, some slower)" if sm["cls"] == "mixed" else ""
            body = (f"<div>Compared to {e(names[sm['prev']])}: overall <span class='{tone(sm['overall'])}'>{word(sm['overall'])}</span>{note}</div>"
                    "<div class='steps'>" + ", ".join(f"{e(st)} <span class='{tone(v)}'>{word(v)}</span>" for st, v in sm["steps"].items()) + "</div>")
        cards.append(f"<div class='card {sm['cls']}'><span class='rel'>{e(names[k])}</span><span class='badge {sm['cls']}'>{e(sm['label'])}</span>"
                     f"<span class='place'>Place: <b>{place}</b></span>{body}</div>")
    best = min(ok, key=lambda s: s.get("rank") or 99)
    slower = [e(names[s["i"]]) for s in ok if s["simple"]["cls"] == "bad"]
    mixed = [e(names[s["i"]]) for s in ok if s["simple"]["cls"] == "mixed"]
    line = f"Best release: <b>{e(names[best['i']])}</b>."
    if slower: line += f" Got slower: <b>{', '.join(slower)}</b>."
    if mixed: line += f" Mixed: <b>{', '.join(mixed)}</b>."
    failed = [e(names[s["i"]]) for s in S if not s.get("ok")]
    if failed: line += f" Did not finish: <b>{', '.join(failed)}</b>."
    return ("<h2>In simple words</h2><p class='note'>Each release is compared with the release just before it. Overall = change in the "
            "slowest 5% of requests (p95), all steps added together. Place = rank by score.</p>"
            f"<p>{line}</p>" + "".join(cards))


def write_compare(D, out):
    S, steps, m, thr = D.get("servers", []), D.get("steps", []), D.get("meta", {}), D.get("threshold", 20)
    short = [re.sub(r"^\d+\.\s*", "", s["label"]).split("/")[-1].replace("Release_", "").replace("_", ".") for s in S]
    names = [f"{i + 1}. {n}" if short.count(n) > 1 else n for i, n in enumerate(short)]
    base = S[D["baseline"]] if S and D.get("baseline") is not None else None
    ok = [s for s in S if s.get("ok")]

    def pct(v):
        if v is None:
            return ""
        cls = "bad" if v > thr else ("good" if v < -thr else "")
        return f' (<span class="{cls}">{v:+.0f}%</span>)'

    fb = D.get("firstBad")
    P = [f"<h1>CDM performance comparison - {e(m.get('title'))}</h1>",
         f"<p class='meta'>Generated {e(D.get('generated'))} &nbsp;|&nbsp; Mode {e(m.get('mode'))} &nbsp;|&nbsp; {e(m.get('users'))} users"
         f" &nbsp;|&nbsp; ramp {e(m.get('rampSec'))} s, hold {e(m.get('holdSec'))} s &nbsp;|&nbsp; regression threshold {thr:.0f}% on p95"
         f"{' &nbsp;|&nbsp; baseline ' + e(names[D['baseline']]) + ' (oldest)' if base else ''}</p>",
         simple_words(S, names),
         "<h2>1. Summary</h2>",
         "<table class='kv'>"
         f"<tr><th>Best server</th><td>{e(names[D['best']]) + ' (score ' + e(S[D['best']].get('score')) + ')' if D.get('best') is not None else '-'}</td></tr>"
         f"<tr><th>First slowdown</th><td>{e(names[fb['i']]) + (' (strong: p50/p90 also slower)' if fb.get('strong') else ' (p95 only)') if fb else 'None'}</td></tr>"
         f"<tr><th>Regressed</th><td>{', '.join(e(names[k]) for k, s in enumerate(S) if s.get('status') == 'regressed') or 'None'}</td></tr>"
         f"<tr><th>Finished</th><td>{len(ok)} of {len(S)}</td></tr>"
         f"<tr><th>Failed requests</th><td>{sum(s.get('failed', 0) for s in ok)} of {sum(s.get('requests', 0) for s in ok):,}</td></tr></table>"]
    for k, s in enumerate(S):
        if not s.get("ok"):
            P.append(f"<p class='bad'>{e(names[k])} did not finish: {e(s.get('error'))}</p>")

    P += ["<h2>2. Servers</h2>",
          table(["#", "Server", "Score", "Rank", "Status", "Requests", "Failed", "Error %", "Req/min", "Duration", "Checks met"],
                [[k + 1, e(names[k]) + f"<br><span class='note'>{e(s.get('server'))}</span>", e(s.get("score")), e(s.get("rank")), e(s.get("status")),
                  f"{s.get('requests', 0):,}", e(s.get("failed")), f"{float(s.get('errorPct') or 0):.2f}%", e(s.get("throughput")),
                  f"{float(s.get('duration') or 0):.1f} min", f"{sum(c['ok'] for c in s.get('checks', []))} / {len(s.get('checks', []))}"]
                 for k, s in enumerate(S)])]
    if base:
        P += [f"<h2>3. p95 per step (change against baseline {e(names[D['baseline']])})</h2>",
              table(["Step", "Target"] + [e(n) for n in names],
                    [[e(st), ms(base["steps"].get(st, {}).get("target"))] +
                     [ms(s.get("steps", {}).get(st, {}).get("p95")) + ("" if s is base else pct(s.get("vsBase", {}).get(st, {}).get("p95"))) for s in S]
                     for st in steps]),
              f"<p class='note'>Red = more than {thr:.0f}% slower than the baseline, green = more than {thr:.0f}% faster.</p>"]
    P += ["<h2>4. All timings</h2>",
          table(["Server", "Step", "Requests", "Errors", "p50", "p90", "p95", "Average", "Max", "Target (p95)", "Result"],
                [[e(names[k]), e(st), e(v.get("count", "-")), e(v.get("errors", "-")), ms(v.get("p50")), ms(v.get("p90")), ms(v.get("p95")),
                  ms(v.get("avg")), ms(v.get("max")), ms(v.get("target")), passfail(v.get("verdict") == "PASS") if v.get("target") else "-"]
                 for k, s in enumerate(S) for st in steps for v in [s.get("steps", {}).get(st, {})] if s.get("ok")])]
    checks = next((s["checks"] for s in S if s.get("checks")), [])
    if checks:
        P += ["<h2>5. Checks</h2>",
              table(["Check"] + [e(n) for n in names],
                    [[e(re.sub(r"\s*\([^)]*\)$", "", c["name"]))] +
                     [passfail(s["checks"][i]["ok"]) if i < len(s.get("checks", [])) else "-" for s in S] for i, c in enumerate(checks)])]
    codes = collections.OrderedDict()
    for s in S:
        for x in s.get("errors", []):
            codes.setdefault(x.get("code"), x.get("text") or x.get("code"))
    if codes:
        P += ["<h2>6. Errors by type</h2>",
              table(["Error"] + [e(n) for n in names],
                    [[e((t or "")[:120])] + [e(next((x["count"] for x in s.get("errors", []) if x.get("code") == c), "") or "") for s in S]
                     for c, t in codes.items()])]
    rows = [dict(x, _server=names[k]) for k, s in enumerate(S) for x in s.get("errorLog", [])]
    P += ["<h2>7. Error log (every failed request)</h2>", error_log(rows, first=[("Server", lambda x: e(x["_server"]))])]
    open(out, "w", encoding="utf-8").write(page("CDM performance comparison (basic)", "".join(P)))
