# Splits the objects found by the prep run into one data file per user (data\user_<n>.csv).
#  Mode DifferentReports : user k gets its own report (the biggest reports, one per user), up to ObjectCount objects each.
#  Mode SameReport       : all users share ONE report; its first ObjectCount objects are split with no overlap.
param(
  [Parameter(Mandatory)][string]$FolderPath,
  [Parameter(Mandatory)][ValidateSet("DifferentReports","SameReport")][string]$Mode,
  [Parameter(Mandatory)][int]$UserCount,
  [int]$ReportId = 0,      # SameReport only; 0 = the report with most objects
  [int]$ObjectCount = 100  # objects per report (DifferentReports) or in total (SameReport); 0 = all
)
$ErrorActionPreference = "Stop"
$users = @(Import-Csv (Join-Path $FolderPath "allusers.csv"))
if ($users.Count -lt $UserCount) { throw "allusers.csv has $($users.Count) users, need $UserCount" }

$reports = @{}
foreach ($f in Get-ChildItem $FolderPath -Filter "report_*.csv") {
  if ($f.Name -notmatch '^report_(\d+)\.csv$') { continue }
  $id = [int]$Matches[1]   # matched here, per file (a -match inside the pipeline filter would leave only the last file's id)
  $ids = @(Get-Content $f.FullName | Select-Object -Skip 1 | Where-Object { $_ } | ForEach-Object { ($_ -split ',', 4)[3].Trim() } | Select-Object -Unique)
  if ($ids.Count -gt 0) { $reports[$id] = $ids }
}
if ($reports.Count -eq 0) { throw "Prep found no Word/Excel report objects - nothing to test" }
$ranked = @($reports.GetEnumerator() | Sort-Object { $_.Value.Count } -Descending)
Write-Host "Prep found Word/Excel objects in $($reports.Count) reports; biggest: $((($ranked | Select-Object -First 5) | ForEach-Object { "report $($_.Key)=$($_.Value.Count)" }) -join ', ')"

$plan = @{}   # thread -> @{ReportId; Objects}
if ($Mode -eq "DifferentReports") {
  $pool = if ($ObjectCount -gt 0) { @($ranked | Where-Object { $_.Value.Count -ge $ObjectCount }) } else { $ranked }
  if ($pool.Count -lt $UserCount) {
    Write-Warning "Only $($pool.Count) reports have >= $ObjectCount objects; using the $UserCount biggest reports instead"
    $pool = $ranked
  }
  if ($pool.Count -lt $UserCount) { throw "Need $UserCount different reports with objects, server has $($pool.Count)" }
  foreach ($k in 1..$UserCount) {
    $r = $pool[$k - 1]; $objs = if ($ObjectCount -gt 0) { @($r.Value | Select-Object -First $ObjectCount) } else { @($r.Value) }
    $plan[$k] = @{ ReportId = $r.Key; Objects = $objs }
  }
} else {
  $rid = if ($ReportId -gt 0) { $ReportId } else { $ranked[0].Key }
  if (-not $reports.ContainsKey($rid)) { throw "Report $rid has no Word/Excel objects" }
  $all = @($reports[$rid]); if ($ObjectCount -gt 0) { $all = @($all | Select-Object -First $ObjectCount) }
  if ($all.Count -lt $UserCount) { throw "Report $rid has only $($all.Count) objects for $UserCount users" }
  foreach ($k in 1..$UserCount) { $plan[$k] = @{ ReportId = $rid; Objects = @() } }
  for ($i = 0; $i -lt $all.Count; $i++) { $k = ($i % $UserCount) + 1; $plan[$k].Objects += $all[$i] }
}

$data = Join-Path $FolderPath "data"
Remove-Item $data -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory $data | Out-Null
$map = foreach ($k in 1..$UserCount) {
  $u = $users[$k - 1]
  $lines = @("user,token,bearer,currentObjectId") + @($plan[$k].Objects | ForEach-Object { "$($u.user),$($u.token),$($u.bearer),$_" })
  [IO.File]::WriteAllLines((Join-Path $data "user_$k.csv"), $lines, (New-Object Text.UTF8Encoding($false)))
  [pscustomobject]@{ Thread = $k; User = $u.user; ReportId = $plan[$k].ReportId; Objects = $plan[$k].Objects.Count; Mode = $Mode }
}
$map | Export-Csv (Join-Path $data "mapping.csv") -NoTypeInformation
$map | Format-Table -AutoSize | Out-String | Write-Host
$dups = @($plan.Values | ForEach-Object { $_.Objects } | Group-Object | Where-Object Count -gt 1).Count
Write-Host "Mode $Mode : $UserCount users, $(($map | Measure-Object Objects -Sum).Sum) objects, overlapping objects: $dups"
if ($dups -gt 0 -and $Mode -eq "SameReport") { throw "Internal error: objects assigned to more than one user" }
