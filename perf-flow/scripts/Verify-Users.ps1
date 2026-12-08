# Checks that each test user sees the same Word/Excel objects as the Administrator in the report(s) they were given.
# Permission/visibility caches can lag behind the permission changes, so it retries before failing.
# Inputs: PERF_SERVER, PERF_ADMIN_USER, PERF_ADMIN_PASSWORD, PERF_USER_PASSWORD, PERF_USER_PREFIX, PERF_USER_COUNT,
#         PERF_REPORT_IDS (comma list), PERF_PER_USER_REPORT (1 = user k only has the k-th report)
param([int]$MaxWaitSec = 600, [int]$RetrySec = 30, [string]$SummaryFile = "")
$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Base = ($env:PERF_SERVER -replace '/+$', '' -replace '/api$', '')
function Get-Hdr($user, $pass) {
  $form = "grant_type=password&client_id=ApiAutomationClient&client_secret=secret&scope=cirrusApi&username=$([uri]::EscapeDataString($user))&password=$([uri]::EscapeDataString($pass))"
  $j = (Invoke-WebRequest -Method Post -Uri "$Base/IdentityServer/connect/token" -ContentType "application/x-www-form-urlencoded" -Body $form -UseBasicParsing).Content | ConvertFrom-Json
  @{ Authorization = "Bearer $($j.access_token)"; Token = $j.CdmToken }
}
function Walk($items, $t) { foreach ($x in $items) { $t[[string]$x.ReportObjectType]++; if ($x.Children) { Walk $x.Children $t } } }
function Count-Objects($h, $id) {
  $body = '{"$type":"Ibm.CognosDM.Services.Contracts.Reports.DataTransferObjects.LoadReportRequest, Ibm.CognosDM.Services.Contracts","ReportId":' + $id + ',"ClearRefreshCache":false,"FilterCustomGroupIds":{"$type":"System.Collections.Generic.List`1[[System.Int32, mscorlib]], mscorlib","$values":[]}}'
  try {
    $o = (Invoke-WebRequest -Method Post -Uri "$Base/api/CdmReport/LoadReport" -Headers $h -ContentType "application/json" -Body $body -UseBasicParsing -TimeoutSec 120).Content | ConvertFrom-Json
    $t = @{}; Walk $o.ReportObjectExplorerItems $t; [int]$t["Word"] + [int]$t["Excel"]
  } catch { -1 }
}
$ids = @($env:PERF_REPORT_IDS -split ',' | Where-Object { $_ } | ForEach-Object { [int]$_ })
$count = [int]$env:PERF_USER_COUNT
$perUser = ($env:PERF_PER_USER_REPORT -eq "1")
# which (user, report) pairs to check: one pair per user, or user 1 against every report
$pairs = if ($perUser) { foreach ($k in 1..$count) { [pscustomobject]@{ User = "$($env:PERF_USER_PREFIX)$k"; ReportId = $ids[$k - 1] } } }
         else { foreach ($r in $ids) { [pscustomobject]@{ User = "$($env:PERF_USER_PREFIX)1"; ReportId = $r } } }
$admin = Get-Hdr $env:PERF_ADMIN_USER $env:PERF_ADMIN_PASSWORD
$want = @{}; foreach ($r in $ids) { $want[$r] = Count-Objects $admin $r }
Write-Host "Administrator sees $((($want.Values | Where-Object { $_ -gt 0 }) | Measure-Object -Sum).Sum) Word/Excel objects in the $($ids.Count) selected report(s)"
$waited = 0
while ($true) {
  $got = @{}; $hdr = @{}
  foreach ($p in $pairs) {
    if (-not $hdr.ContainsKey($p.User)) { $hdr[$p.User] = Get-Hdr $p.User $env:PERF_USER_PASSWORD }
    $got["$($p.User)|$($p.ReportId)"] = Count-Objects $hdr[$p.User] $p.ReportId
  }
  $missing = @($pairs | Where-Object { $got["$($_.User)|$($_.ReportId)"] -ne $want[$_.ReportId] })
  Write-Host "$($pairs.Count - $missing.Count) of $($pairs.Count) user/report pair(s) match the Administrator's view (waited ${waited}s)"
  if ($missing.Count -eq 0) { break }
  if ($waited -ge $MaxWaitSec) {
    if ($SummaryFile) { $pairs | ForEach-Object { [pscustomobject]@{ ReportId = $_.ReportId; Admin = $want[$_.ReportId]; User = $got["$($_.User)|$($_.ReportId)"] } } | Export-Csv $SummaryFile -NoTypeInformation }
    throw "Some users still cannot see their report's objects after ${MaxWaitSec}s: $((($missing | Select-Object -First 6 | ForEach-Object { "$($_.User) on report $($_.ReportId): sees $($got["$($_.User)|$($_.ReportId)"]) of $($want[$_.ReportId])" }) -join '; '))"
  }
  Start-Sleep -Seconds $RetrySec; $waited += $RetrySec
}
if ($SummaryFile) { $pairs | ForEach-Object { [pscustomobject]@{ ReportId = $_.ReportId; Admin = $want[$_.ReportId]; User = $got["$($_.User)|$($_.ReportId)"] } } | Export-Csv $SummaryFile -NoTypeInformation }
Write-Host "Users can see everything the Administrator sees in their reports - safe to continue"
