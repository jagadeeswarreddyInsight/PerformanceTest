<#
 One flow, start to finish. Needs only: server URL + an Administrator login.
   1. create N users   2. give them every permission   3. get + save tokens
   4. find objects     5. split them between users     6. run JMeter (users in parallel)   7. report
 Mode DifferentReports : N users on N different reports (each user on its own report)
 Mode SameReport       : N users on ONE report, its objects split between them
 Secrets come from the environment (PERF_ADMIN_PASSWORD) so they never sit in files or on the command line.
#>
param(
  [Parameter(Mandatory)][string]$Server,                       # e.g. https://host/AppPath  (with or without /api)
  [string]$AdminUser = $(if ($env:PERF_ADMIN_USER) { $env:PERF_ADMIN_USER } else { "Administrator" }),
  [string]$AdminPassword = $env:PERF_ADMIN_PASSWORD,
  [ValidateSet("DifferentReports", "SameReport")][string]$Mode = "DifferentReports",
  [int]$UserCount = 10,
  [int]$ObjectCount = 100,           # objects per report (DifferentReports) / in total (SameReport); 0 = all
  [int]$ReportId = 0,                # SameReport: which report, 0 = the biggest
  [int]$RunsPerObject = 1,
  [int]$RampSec = 0,                 # time over which users are added (0 = all at once)
  [int]$HoldSec = 0,                 # >0: keep looping over the objects for this long after the ramp (time-based run)
  [string]$ReferenceDir = "",        # compare-servers: folder with the baseline's selected.csv + objects.csv; reuse those reports (fail if missing)
  [string]$UserPrefix = "PerfUser_",
  [string]$UserPassword = $env:PERF_USER_PASSWORD,   # empty = random password for this run
  [string]$WorkDir = (Join-Path $PWD "perf-work"),
  [string]$JMeterHome = $(if ($env:PERF_JMETER_HOME) { $env:PERF_JMETER_HOME } elseif ($env:JMETER_HOME) { $env:JMETER_HOME } else { "" })
)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
if (-not $AdminPassword) { throw "Admin password missing: set PERF_ADMIN_PASSWORD (GitHub secret)" }
if (-not $UserPassword) {
  $UserPassword = (-join ((48..57) + (65..90) + (97..122) | Get-Random -Count 16 | ForEach-Object { [char]$_ })) + "#9aZ"
}
Write-Host "::add-mask::$UserPassword"
Write-Host "::add-mask::$AdminPassword"
$jm = if ($JMeterHome) { Join-Path $JMeterHome "bin\jmeter.bat" } else { (Get-Command jmeter.bat -ErrorAction SilentlyContinue).Source }
if (-not $jm -or -not (Test-Path $jm)) { throw "JMeter not found (JMETER_HOME='$JMeterHome'): set the repo variable JMETER_HOME to the JMeter folder that contains bin\jmeter.bat, as seen by the runner account ($env:USERNAME)" }
# jmeter.bat trusts JMETER_HOME and quietly exits (code 0) when it points elsewhere, so point it at the JMeter used here
$env:JMETER_HOME = Split-Path (Split-Path $jm)
if (-not (Get-Command java -ErrorAction SilentlyContinue)) { throw "Java not found on PATH for the runner account ($env:USERNAME); JMeter needs it" }
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw "Python not found on PATH for the runner account ($env:USERNAME); the report needs it" }

# server URL -> scheme / host[:port] / app path
$u = [Uri](($Server -replace '/+$', '' -replace '/api$', '') -replace '^(?!https?://)', 'https://')
$hostPort = if ($u.IsDefaultPort) { $u.Host } else { "$($u.Host):$($u.Port)" }
$basePath = $u.AbsolutePath.TrimEnd('/'); if ($basePath -eq "/") { $basePath = "" }

# fresh work folder
New-Item -ItemType Directory -Force $WorkDir | Out-Null
$WorkDir = (Resolve-Path $WorkDir).Path
$proj = Join-Path $WorkDir "project"
Get-ChildItem $WorkDir -Filter "report_*.csv" | Remove-Item -Force
foreach ($p in "report_object_data.csv", "allusers.csv", "selected.csv", "objects.csv", "project", "data") { Remove-Item (Join-Path $WorkDir $p) -Recurse -Force -ErrorAction SilentlyContinue }
New-Item -ItemType Directory $proj | Out-Null
Copy-Item "$here\scripts\CreateUsers.ps1", "$here\scripts\execute.bat" $proj
$run = Join-Path $WorkDir ("run_" + (Get-Date -Format yyyyMMdd_HHmmss)); New-Item -ItemType Directory $run | Out-Null

# inputs for CreateUsers.ps1 and for the token-renewal step inside JMeter (child processes inherit these)
$env:PERF_SERVER = "$($u.Scheme)://$hostPort$basePath"; $env:PERF_ADMIN_USER = $AdminUser; $env:PERF_ADMIN_PASSWORD = $AdminPassword
$env:PERF_USER_PASSWORD = $UserPassword; $env:PERF_USER_COUNT = $UserCount; $env:PERF_USER_PREFIX = $UserPrefix
$env:PERF_OUT_FILE = Join-Path $proj "allusers.csv"


# ---- stages: every step is recorded so a dashboard exists even when the run fails ----
$stages = New-Object System.Collections.Generic.List[object]
function Invoke-Stage($name, [scriptblock]$body) {
  Write-Host "== $name"
  $s = [ordered]@{ name = $name; status = "running"; startedAt = (Get-Date).ToString("o"); seconds = 0; message = "" }
  $stages.Add($s); $sw = [Diagnostics.Stopwatch]::StartNew()
  try { & $body; $s.status = "passed" }
  catch { $s.status = "failed"; $s.message = Hide-Secrets "$($_.Exception.Message)"; throw }
  finally { $s.seconds = [int]$sw.Elapsed.TotalSeconds }
}
function Hide-Secrets($t) { foreach ($x in $AdminPassword, $UserPassword) { if ($x) { $t = $t.Replace($x, "***") } }; $t }
$failure = $null
$common = @("-Jserver=$hostPort", "-JbasePath=$basePath", "-Jprotocol=$($u.Scheme)", "-JfolderPath=$WorkDir")
function Invoke-JMeter($jmx, $extra, $log) {
  & $jm -n -t $jmx @common @extra -j "$log.log" | Out-File "$log.console.txt"
  if ($LASTEXITCODE -ne 0) { throw "JMeter failed ($jmx), see $log.console.txt" }
  $jtl = $extra[[array]::IndexOf($extra, "-l") + 1]
  if ($extra -contains "-l" -and -not (Test-Path $jtl)) {
    $tail = (Get-Content "$log.console.txt" -Tail 15 -ErrorAction SilentlyContinue) -join " | "
    throw "JMeter wrote no results ($jtl). JMeter said: $tail"
  }
}
try {
  Invoke-Stage "1 Pick the biggest reports and list their objects ($Mode)" {
    & "$here\scripts\Select-Reports.ps1" -OutDir $WorkDir -Mode $Mode -UserCount $UserCount -ReportId $ReportId -ObjectCount $ObjectCount -ReferenceDir $ReferenceDir
    $env:PERF_REPORT_IDS = (@(Import-Csv "$WorkDir\selected.csv").ReportId) -join ","
    $env:PERF_PER_USER_REPORT = $(if ($Mode -eq "DifferentReports") { "1" } else { "0" })
    Copy-Item "$WorkDir\selected.csv" "$run\selected.csv" -Force
  }
  Invoke-Stage "2-3 Create $UserCount users, give permissions on their report only, save tokens" {
    & powershell -NoProfile -ExecutionPolicy Bypass -File "$proj\CreateUsers.ps1"
    if ($LASTEXITCODE -ne 0) { throw "CreateUsers failed (exit $LASTEXITCODE) - see the log above for the server's answer" }
    Copy-Item "$proj\allusers.csv" "$WorkDir\allusers.csv" -Force
  }
  Invoke-Stage "3b Check the users can see their report objects" {
    & "$here\scripts\Verify-Users.ps1" -SummaryFile "$run\visibility.csv"
  }
  Invoke-Stage "4 Split objects between users ($Mode)" {
    & "$here\scripts\New-LoadData.ps1" -FolderPath $WorkDir -Mode $Mode -UserCount $UserCount -ReportId $ReportId -ObjectCount $ObjectCount
  }
  Invoke-Stage "5 Run the test: $UserCount users in parallel" {
    $timed = @()
    if ($HoldSec -gt 0) { $timed = @("-Jscheduler=true", "-JdurationSec=$($RampSec + $HoldSec)", "-Jrecycle=true", "-JstopThread=false") }
    Invoke-JMeter "$here\plans\load.jmx" (@("-Jthreads=$UserCount", "-JrampSec=$RampSec", "-JrunsPerObject=$RunsPerObject", "-JtestTitle=$Mode") + $timed + @("-l", "$run\results.jtl")) "$run\load"
  }
  Invoke-Stage "6 Build report" {
    python "$here\scripts\make_report.py" "$run\results.jtl" "$WorkDir\data" "$run" $Mode $RunsPerObject --ramp $RampSec --hold $HoldSec --label "$Mode"
    if ($LASTEXITCODE -ne 0) { throw "report generation failed" }
    Copy-Item "$WorkDir\data\mapping.csv" "$run\mapping.csv"
  }
}
catch { $failure = Hide-Secrets "$($_.Exception.Message)" }
finally {
  # always leave a status file and a dashboard, also when a step failed
  $status = [ordered]@{ mode = $Mode; server = "$($u.Scheme)://$hostPort$basePath"; users = $UserCount; objectCount = $ObjectCount
                        rampSec = $RampSec; holdSec = $HoldSec; finishedAt = (Get-Date).ToString("o"); success = (-not $failure); error = $failure; stages = $stages }
  $status | ConvertTo-Json -Depth 5 | Set-Content "$run\status.json" -Encoding UTF8
  $dash = @("$run\Dashboard.html", "--status", "$run\status.json")
  if (Test-Path "$run\results.json") { $dash += @("--results", "$run\results.json") }
  if (Test-Path "$run\visibility.csv") { $dash += @("--visibility", "$run\visibility.csv") }
  python "$here\scripts\make_dashboard.py" @dash
  if ($env:GITHUB_ENV) { "PERF_RUN_DIR_$Mode=$run" | Out-File $env:GITHUB_ENV -Append -Encoding utf8; "PERF_RUN_DIR=$run" | Out-File $env:GITHUB_ENV -Append -Encoding utf8 }
}
if ($failure) { throw $failure }
$bad = @(Import-Csv "$run\results.jtl" | Where-Object success -ne "true").Count
Write-Host "Finished. Failed requests: $bad. Output: $run"
