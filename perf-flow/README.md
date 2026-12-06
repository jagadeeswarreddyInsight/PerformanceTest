# perf-flow: one flow, two test modes

Input: the server URL and an Administrator login. Nothing else.

| Step | What happens | Where |
|---|---|---|
| 1-3 | Create N users, grant all application + report permissions + workflow access, log in, save tokens | `scripts/CreateUsers.ps1` |
| 4 | Find every Word/Excel report object per report | `plans/prep.jmx` |
| 5 | Split objects between users | `scripts/New-LoadData.ps1` |
| 6 | All users run in parallel: checkout, check-in, full refresh per object | `plans/load.jmx` |
| 7 | Plain-language `Report.html` | `scripts/make_report.py` |

## Modes
- `DifferentReports`: N users, N different reports (the biggest ones with at least `ObjectCount` objects), each user only on their own report.
- `SameReport`: N users, one report (`ReportId`, or the biggest). Its first `ObjectCount` objects are divided between the users with no overlap.

## Run locally
```powershell
$env:PERF_ADMIN_PASSWORD = "<admin password>"
$env:JMETER_HOME = "C:\path\to\apache-jmeter-5.6.3"
./perf-flow/Run-PerfFlow.ps1 -Server https://host/AppPath -Mode DifferentReports -UserCount 10 -ObjectCount 100
```

## Run from GitHub Actions
Workflow: `.github/workflows/perf-flow.yml` (Run workflow button). Inputs: `server_url`, `admin_user`, `mode`, `user_count`, `object_count`, `report_id`, `runs_per_object`, `user_prefix`.
- Secret `PERF_ADMIN_PASSWORD` (required). Secret `PERF_USER_PASSWORD` (optional; random per run if empty).
- Repository variable `JMETER_HOME`.
- Needs a self-hosted Windows runner that can reach the server, with Java, JMeter and Python.

## Notes
- Tokens last 60 minutes; the plan renews them (`scripts/execute.bat` runs `CreateUsers.ps1 -TokensOnly`).
- Fails early if the server has no reports or too few objects for the chosen mode.
- Never commit passwords. `project/configs.json` is the old local file and holds a plain-text admin password.

## Time-based ramp, verdicts, dashboard
- `-RampSec` adds users gradually; `-HoldSec` keeps every user looping over their objects for that long (JMeter scheduler, data recycled). `HoldSec 0` = one pass.
- The report judges each step's 95th percentile against `targets.json` (check-out 3 s, check-in 5 s). Full refresh is judged only when `baselines.json` has a single-user median (limit = 1.5x). Pass needs error rate < 1% and 0% check-in errors.
- Each run writes `Report.html`, `results.json` and `Dashboard.html`. `scripts/make_dashboard.py out.html a.json b.json` combines several runs into one dashboard.
- Workflow `End-to-End plan` (`.github/workflows/end-to-end-plan.yml`) runs both cases and uploads the combined dashboard; it fails when a case misses its targets.
- Not done yet: stepped ramps (25/50/75/100 with separate holds) and the plan's other operations/phases.
