# Step 1 of the flow: as Administrator, find the biggest reports and their Word/Excel objects BEFORE any user exists.
# Only these reports then get permissions, workflow and test traffic.
#  Mode DifferentReports : the UserCount biggest reports (user k works on the k-th biggest)
#  Mode SameReport       : ONE report (ReportId, or the biggest) - its objects are split between the users
# Writes  <OutDir>\selected.csv (ReportId,Objects - biggest first)  and  <OutDir>\objects.csv (ReportId,ObjectId)
# Inputs: PERF_SERVER, PERF_ADMIN_USER, PERF_ADMIN_PASSWORD (environment)
param(
  [Parameter(Mandatory)][string]$OutDir,
  [Parameter(Mandatory)][ValidateSet("DifferentReports","SameReport")][string]$Mode,
  [Parameter(Mandatory)][int]$UserCount,
  [int]$ReportId = 0,       # SameReport only; 0 = the biggest report
  [int]$ObjectCount = 100,  # objects per report (DifferentReports) / in total (SameReport); 0 = all
  [string]$ReferenceDir = ""  # folder with selected.csv + objects.csv from the baseline server: reuse those reports, fail if this server lacks them
)
$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Base = ($env:PERF_SERVER -replace '/+$', '' -replace '/api$', '')
$form = "grant_type=password&client_id=ApiAutomationClient&client_secret=secret&scope=cirrusApi&username=$([uri]::EscapeDataString($env:PERF_ADMIN_USER))&password=$([uri]::EscapeDataString($env:PERF_ADMIN_PASSWORD))"
$j = (Invoke-WebRequest -Method Post -Uri "$Base/IdentityServer/connect/token" -ContentType "application/x-www-form-urlencoded" -Body $form -UseBasicParsing).Content | ConvertFrom-Json
$h = @{ Authorization = "Bearer $($j.access_token)"; Token = $j.CdmToken }

# Word/Excel objects that are not references (same rule the test uses), in tree order
function Get-Objects($items) { foreach ($x in $items) { if (([string]$x.ReportObjectType -in "Word", "Excel") -and -not $x.IsReference) { [string]$x.Id }; if ($x.Children) { Get-Objects $x.Children } } }
function Load-Objects($id) {
  $body = '{"$type":"Ibm.CognosDM.Services.Contracts.Reports.DataTransferObjects.LoadReportRequest, Ibm.CognosDM.Services.Contracts","ReportId":' + $id + ',"ClearRefreshCache":false,"FilterCustomGroupIds":{"$type":"System.Collections.Generic.List`1[[System.Int32, mscorlib]], mscorlib","$values":[]}}'
  $o = (Invoke-WebRequest -Method Post -Uri "$Base/api/CdmReport/LoadReport" -Headers $h -ContentType "application/json" -Body $body -UseBasicParsing -TimeoutSec 180).Content | ConvertFrom-Json
  @(Get-Objects $o.ReportObjectExplorerItems | Select-Object -Unique)
}

$reports = Invoke-RestMethod -Uri "$Base/api/CdmReport/GetReports" -Headers $h   # Windows PowerShell 5.1 returns the JSON array as ONE object: do not wrap in @()
$all = @($reports.Id)
if ($all.Count -eq 0) { throw "Server has no reports (GetReports returned none) - nothing to test" }
$names = @{}; foreach ($r in @($reports)) { $names[[int]$r.Id] = [string]$r.Name }

# Reference mode (comparing servers): the baseline's reports MUST exist here, same id, name and objects - otherwise fail.
if ($ReferenceDir) {
  $ref = @(Import-Csv -Encoding UTF8 (Join-Path $ReferenceDir "selected.csv"))
  $refObj = @(Import-Csv -Encoding UTF8 (Join-Path $ReferenceDir "objects.csv"))
  Write-Host "Checking that this server has the same $($ref.Count) report(s) as the baseline..."
  $problems = @()
  foreach ($r in $ref) {
    $id = [int]$r.ReportId
    if (-not $names.ContainsKey($id)) { $problems += "report $id ('$($r.Name)') does not exist on this server"; continue }
    if ($names[$id] -ne $r.Name) { $problems += "report $id has a different name (baseline '$($r.Name)', here '$($names[$id])')"; continue }
    try { $mine = Load-Objects $id } catch { $problems += "report ${id}: cannot be loaded ($($_.Exception.Message))"; continue }
    $want = @($refObj | Where-Object { [int]$_.ReportId -eq $id } | ForEach-Object { $_.ObjectId })
    $total = if ($r.TotalObjects) { [int]$r.TotalObjects } else { $want.Count }
    if ($mine.Count -ne $total) { $problems += "report $id ('$($r.Name)') has $($mine.Count) Word/Excel objects, baseline has $total"; continue }
    $diff = @(for ($k = 0; $k -lt $want.Count; $k++) { if ($mine[$k] -ne $want[$k]) { $k } })
    if ($diff.Count -gt 0) { $problems += "report $id ('$($r.Name)'): $($diff.Count) of the first $($want.Count) object ids differ from the baseline" }
  }
  if ($problems.Count -gt 0) { throw "This server does not have the same reports as the baseline: $($problems -join '; ')" }
  New-Item -ItemType Directory -Force $OutDir | Out-Null
  Copy-Item (Join-Path $ReferenceDir "selected.csv"), (Join-Path $ReferenceDir "objects.csv") $OutDir -Force
  Write-Host "Same reports as the baseline: $(($ref | ForEach-Object { "report $($_.ReportId)=$($_.Objects)" }) -join ', ')"
  return
}
$ids = if ($Mode -eq "SameReport" -and $ReportId -gt 0) { @($ReportId) } else { $all }
Write-Host "Surveying $($ids.Count) of $($all.Count) reports as $($env:PERF_ADMIN_USER)..."
$found = @{}
foreach ($id in $ids) {
  try { $o = Load-Objects $id; if ($o.Count -gt 0) { $found[[int]$id] = $o } }
  catch { Write-Warning "report ${id}: $($_.Exception.Message)" }
}
if ($found.Count -eq 0) { throw "No report has Word/Excel objects - nothing to test" }
$ranked = @($found.GetEnumerator() | Sort-Object { $_.Value.Count } -Descending)
Write-Host "Reports with Word/Excel objects: $($found.Count); biggest: $((($ranked | Select-Object -First 5) | ForEach-Object { "report $($_.Key)=$($_.Value.Count)" }) -join ', ')"

if ($Mode -eq "DifferentReports") {
  $pool = if ($ObjectCount -gt 0) { @($ranked | Where-Object { $_.Value.Count -ge $ObjectCount }) } else { $ranked }
  if ($pool.Count -lt $UserCount) {
    Write-Warning "Only $($pool.Count) reports have >= $ObjectCount objects; using the $UserCount biggest reports instead"
    $pool = $ranked
  }
  if ($pool.Count -lt $UserCount) { throw "Need $UserCount different reports with objects, server has $($pool.Count)" }
  $chosen = @($pool | Select-Object -First $UserCount)
} else {
  $chosen = @($ranked | Select-Object -First 1)
  if ($ReportId -gt 0) { $chosen = @($ranked | Where-Object { $_.Key -eq $ReportId }) }
  if ($chosen.Count -eq 0) { throw "Report $ReportId has no Word/Excel objects" }
  if ($chosen[0].Value.Count -lt $UserCount) { throw "Report $($chosen[0].Key) has only $($chosen[0].Value.Count) objects for $UserCount users" }
}

New-Item -ItemType Directory -Force $OutDir | Out-Null
$sel = @(); $obj = @()
foreach ($c in $chosen) {
  $objs = if ($ObjectCount -gt 0) { @($c.Value | Select-Object -First $ObjectCount) } else { @($c.Value) }
  $sel += [pscustomobject]@{ ReportId = $c.Key; Name = $names[[int]$c.Key]; Objects = $objs.Count; TotalObjects = $c.Value.Count }
  $obj += $objs | ForEach-Object { [pscustomobject]@{ ReportId = $c.Key; ObjectId = $_ } }
}
$sel | Export-Csv (Join-Path $OutDir "selected.csv") -NoTypeInformation -Encoding UTF8
$obj | Export-Csv (Join-Path $OutDir "objects.csv") -NoTypeInformation -Encoding UTF8
$sel | Format-Table -AutoSize | Out-String | Write-Host
Write-Host "Selected $($sel.Count) report(s), $(($sel | Measure-Object Objects -Sum).Sum) objects"
