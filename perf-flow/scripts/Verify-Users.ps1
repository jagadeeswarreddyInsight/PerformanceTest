# Checks that the first created user sees the same Word/Excel objects as the Administrator, in every report.
# Permission/visibility caches can lag behind the permission changes, so it retries before failing.
# Inputs: PERF_SERVER, PERF_ADMIN_USER, PERF_ADMIN_PASSWORD, PERF_USER_PASSWORD, PERF_USER_PREFIX (same as CreateUsers.ps1)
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
function Count-Objects($h, $ids) {
  $res = @{}
  foreach ($id in $ids) {
    $body = '{"$type":"Ibm.CognosDM.Services.Contracts.Reports.DataTransferObjects.LoadReportRequest, Ibm.CognosDM.Services.Contracts","ReportId":' + $id + ',"ClearRefreshCache":false,"FilterCustomGroupIds":{"$type":"System.Collections.Generic.List`1[[System.Int32, mscorlib]], mscorlib","$values":[]}}'
    try {
      $o = (Invoke-WebRequest -Method Post -Uri "$Base/api/CdmReport/LoadReport" -Headers $h -ContentType "application/json" -Body $body -UseBasicParsing -TimeoutSec 120).Content | ConvertFrom-Json
      $t = @{}; Walk $o.ReportObjectExplorerItems $t; $res[$id] = [int]$t["Word"] + [int]$t["Excel"]
    } catch { $res[$id] = -1 }
  }
  $res
}
$admin = Get-Hdr $env:PERF_ADMIN_USER $env:PERF_ADMIN_PASSWORD
$ids = @((Invoke-RestMethod -Uri "$Base/api/CdmReport/GetReports" -Headers $admin).Id)
$want = Count-Objects $admin $ids
$wantTotal = ($want.Values | Where-Object { $_ -gt 0 } | Measure-Object -Sum).Sum
Write-Host "Administrator sees $wantTotal Word/Excel objects in $(@($want.Values | Where-Object { $_ -gt 0 }).Count) of $($ids.Count) reports"
$user = "$($env:PERF_USER_PREFIX)1"
$waited = 0
while ($true) {
  $h = Get-Hdr $user $env:PERF_USER_PASSWORD
  $got = Count-Objects $h $ids
  $gotTotal = ($got.Values | Where-Object { $_ -gt 0 } | Measure-Object -Sum).Sum
  $missing = @($ids | Where-Object { $want[$_] -gt 0 -and $got[$_] -ne $want[$_] })
  Write-Host "$user sees $gotTotal objects; $($missing.Count) report(s) differ from the Administrator's view (waited ${waited}s)"
  if ($missing.Count -eq 0) { break }
  if ($waited -ge $MaxWaitSec) {
    if ($SummaryFile) { $ids | ForEach-Object { [pscustomobject]@{ ReportId = $_; Admin = $want[$_]; User = $got[$_] } } | Export-Csv $SummaryFile -NoTypeInformation }
    throw "$user still cannot see all objects after ${MaxWaitSec}s (first differing reports: $((($missing | Select-Object -First 8) -join ', ')))"
  }
  Start-Sleep -Seconds $RetrySec; $waited += $RetrySec
}
if ($SummaryFile) { $ids | ForEach-Object { [pscustomobject]@{ ReportId = $_; Admin = $want[$_]; User = $got[$_] } } | Export-Csv $SummaryFile -NoTypeInformation }
Write-Host "Users can see everything the Administrator sees - safe to continue"
