"""Dashboard.html (same look as the comparison page) from one or more results.json files, plus the pipeline status.
Usage: make_dashboard.py <out.html> <results.json> [<results.json> ...] [--status status.json] [--visibility visibility.csv]"""
import argparse, csv, datetime, json, os
from html_page import write_page

ap = argparse.ArgumentParser()
ap.add_argument("out"); ap.add_argument("results_pos", nargs="*"); ap.add_argument("--results", action="append", default=[])
ap.add_argument("--status", default=""); ap.add_argument("--visibility", default="")
a = ap.parse_args()
runs = [json.load(open(f, encoding="utf-8")) for f in a.results_pos + a.results]
status = json.load(open(a.status, encoding="utf-8-sig")) if a.status and os.path.exists(a.status) else None
vis = list(csv.DictReader(open(a.visibility, encoding="utf-8-sig"))) if a.visibility and os.path.exists(a.visibility) else []
write_page("run_template.html", a.out, {"kind": "dashboard", "runs": runs, "status": status, "visibility": vis,
                                        "generated": datetime.datetime.now().strftime("%Y-%m-%d %H:%M")})
print(a.out)
