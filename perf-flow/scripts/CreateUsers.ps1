# Creates N users, grants every permission, and writes allusers.csv (user,token,bearer).
# Inputs (env var first, then parameter, then configs.json if present):
#   PERF_SERVER, PERF_ADMIN_USER, PERF_ADMIN_PASSWORD, PERF_USER_PASSWORD, PERF_USER_COUNT, PERF_USER_PREFIX
# -TokensOnly: skip admin work, only log the existing users in again (used for token renewal).
param(
  [string]$Config = (Join-Path $PSScriptRoot "configs.json"),
  [string]$OutFile = (Join-Path $PSScriptRoot "allusers.csv"),
  [switch]$TokensOnly
)
$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
if ($env:PERF_OUT_FILE) { $OutFile = $env:PERF_OUT_FILE }
$cfg = if (Test-Path $Config) { Get-Content $Config -Raw | ConvertFrom-Json } else { [pscustomobject]@{} }
function Pick($envName, $prop, $default) { $v = [Environment]::GetEnvironmentVariable($envName); if ($v) { return $v }; if ($cfg.$prop) { return $cfg.$prop }; return $default }
$Base = (Pick PERF_SERVER server "") -replace '/+$', '' -replace '/api$', ''
if ($Base -notmatch '^https?://') { $Base = "https://$Base" }
$Count = [int](Pick PERF_USER_COUNT userCount 0)
$Prefix = Pick PERF_USER_PREFIX userPrefix "user"
$UserPass = Pick PERF_USER_PASSWORD userPassword ""
$AdminUser = Pick PERF_ADMIN_USER adminUser ""
$AdminPass = Pick PERF_ADMIN_PASSWORD adminPassword ""
if (-not $UserPass -or $Count -lt 1 -or ($Base -eq "https://")) { throw "Need server, userPassword and userCount >= 1" }
if (-not $TokensOnly -and (-not $AdminUser -or -not $AdminPass)) { throw "Need adminUser and adminPassword" }
function Get-Tokens($user, $pass) {
  $form = "grant_type=password&client_id=ApiAutomationClient&client_secret=secret&scope=cirrusApi&username=$([uri]::EscapeDataString($user))&password=$([uri]::EscapeDataString($pass))"
  $r = Invoke-WebRequest -Method Post -Uri "$Base/IdentityServer/connect/token" -ContentType "application/x-www-form-urlencoded" -Body $form -UseBasicParsing
  $j = $r.Content | ConvertFrom-Json
  return @{ Authorization = "Bearer $($j.access_token)"; Token = $j.CdmToken }
}

function Invoke-Cdm($h, $method, $path, $body) {
  $p = @{ Method = $method; Uri = "$Base$path"; Headers = $h; ContentType = "application/json"; UseBasicParsing = $true }
  if ($null -ne $body) {
    $json = ConvertTo-Json $body -Depth 10 -Compress
    if ($body -is [array] -and $json[0] -ne '[') { $json = "[$json]" }
    $p.Body = [Text.Encoding]::UTF8.GetBytes($json)
  }
  try { $r = Invoke-WebRequest @p }
  catch {
    $resp = $_.Exception.Response
    $text = if ($_.ErrorDetails.Message) { $_.ErrorDetails.Message } elseif ($resp) { (New-Object IO.StreamReader($resp.GetResponseStream())).ReadToEnd() } else { $_.Exception.Message }
    throw "$method $path failed: $text"
  }
  if ($r.Content) { return $r.Content | ConvertFrom-Json }
}

if ($TokensOnly) {
  $rows = New-Object System.Collections.Generic.List[string]; $rows.Add("user,token,bearer")
  foreach ($i in 1..$Count) { $t = Get-Tokens "$Prefix$i" $UserPass; $rows.Add("$Prefix$i,$($t.Token),$($t.Authorization)") }
  [IO.File]::WriteAllLines($OutFile, $rows, (New-Object Text.UTF8Encoding($false)))
  Write-Host "Renewed tokens for $Count users"; return
}
$admin = Get-Tokens $AdminUser $AdminPass
$codes = (Invoke-Cdm $admin POST "/api/SecurityManagement/GetApplicationPermissionsFiltered" @{}) | ForEach-Object PermissionCode | Sort-Object -Unique
$existing = Invoke-Cdm $admin GET "/api/SecurityManagement/GetAllUsers" $null
# PERF_REPORT_IDS (from Select-Reports.ps1, comma separated) limits permissions + workflow to the reports under test.
# PERF_PER_USER_REPORT=1: user k only gets the k-th report (N users x 1 report); otherwise every user gets all of them.
$reportIds = if ($env:PERF_REPORT_IDS) { @($env:PERF_REPORT_IDS -split ',' | Where-Object { $_ } | ForEach-Object { [int]$_ }) } else { @((Invoke-Cdm $admin GET "/api/CdmReport/GetReports" $null) | ForEach-Object Id) }
if ($reportIds.Count -eq 0) { throw "Server has no reports (GetReports returned none) - nothing to test" }
$perUser = ($env:PERF_PER_USER_REPORT -eq "1")
if ($perUser -and $reportIds.Count -lt $Count) { throw "PERF_PER_USER_REPORT needs $Count reports, got $($reportIds.Count)" }
Write-Host "Granting report permissions on $($reportIds.Count) report(s): $($reportIds -join ',') ($(if ($perUser) { 'each user gets one' } else { 'every user gets all' }))"
$reportCodes = (Invoke-Cdm $admin POST "/api/SecurityManagement/GetReportPermissionsFiltered" @{}) | ForEach-Object PermissionCode | Sort-Object -Unique
$workflowFilterCodes = "ViewObjectsByWorkflowState", "ViewObjectsByWorkflow"

$userIds = New-Object System.Collections.Generic.List[int]
$rows = New-Object System.Collections.Generic.List[string]
$rows.Add("user,token,bearer")
foreach ($i in 1..$Count) {
  $login = "$Prefix$i"
  $u = $existing | Where-Object { $_.LoginId -eq $login } | Select-Object -First 1
  if ($u) {
    $id = $u.Id; $state = "existing"
    # the user keeps the password of the run that created it: set this run's password so the login below works
    if (-not $TokensOnly) {
      Invoke-Cdm $admin POST "/api/SecurityManagement/ResetUserPassword" ([ordered]@{ UserId = [int]$id; NewPassword = $UserPass }) | Out-Null
    }
  }
  else {
    $u = Invoke-Cdm $admin POST "/api/SecurityManagement/AddUser" ([ordered]@{
      LoginId = $login; FirstName = "User"; LastName = "$i"; DisplayName = $login
      EmailAddress = "$login@example.com"; IsActive = $true; Password = $UserPass })
    $id = $u.Id; $state = "created"
  }
  $userIds.Add([int]$id)
  Invoke-Cdm $admin POST "/api/SecurityManagement/SetUserMustChangePassword?userId=$id&mustChangePassword=false" $null | Out-Null
  $perms = @($codes | ForEach-Object { [ordered]@{ UserId = $id; GroupId = $null; PermissionCode = $_; AssignmentType = "Allowed" } })
  Invoke-Cdm $admin POST "/api/SecurityManagement/SaveApplicationPermissions" $perms | Out-Null
  $mine = if ($perUser) { @($reportIds[$i - 1]) } else { $reportIds }
  $rp = @(foreach ($rid in $mine) { foreach ($c in $reportCodes) { [ordered]@{ ReportId = $rid; UserId = $id; GroupId = $null; PermissionCode = $c; AssignmentType = $(if ($c -in $workflowFilterCodes) { "Unassigned" } else { "Allowed" }) } } })
  Invoke-Cdm $admin POST "/api/SecurityManagement/SaveReportPermissions" $rp | Out-Null
  $t = Get-Tokens $login $UserPass
  $rows.Add("$login,$($t.Token),$($t.Authorization)")
  Write-Host "$login ($state, id $id): token ok"
}
$ns = "Ibm.CognosDM.Services.Contracts.Workflows.DataTransferObjects.TemplateWorkflows.Request"
function New-IntList($ids) { [ordered]@{ '$type' = "System.Collections.Generic.List`1[[System.Int32, mscorlib]], mscorlib"; '$values' = @($ids) } }
foreach ($wf in (Invoke-Cdm $admin GET "/api/TemplateWorkflow/GetAllTemplateWorkflowLiteObjects" $null)) {
  $d = Invoke-Cdm $admin GET "/api/TemplateWorkflow/GetTemplateWorkflowById?id=$($wf.Id)" $null
  $states = @(foreach ($s in $d.TemplateWorkflowStates) {
    $current = @((Invoke-Cdm $admin GET "/api/TemplateWorkflow/GetUsersAndGroupsForTemplateWorkflowState?templateWorkflowStateId=$($s.Id)" $null).Users | ForEach-Object Id)
    [ordered]@{ '$type' = "$ns.TemplateWorkflowStateSaveRequest, Ibm.CognosDM.Services.Contracts"
      Id = $s.Id; WorkflowStateToolboxItemId = $s.WorkflowStateToolboxItemId; X = $s.X; Y = $s.Y; DueDays = $s.DueDays
      IsEditable = $s.IsEditable; IsLocked = $s.IsLocked; SaveUsers = $true
      UserIds = (New-IntList (@($current) + @($userIds) | Sort-Object -Unique)); SaveGroups = $false; GroupIds = (New-IntList @()) }
  })
  $transitions = @(foreach ($t in $d.TemplateWorkflowTransitions) {
    [ordered]@{ '$type' = "$ns.TemplateWorkflowTransitionSaveRequest, Ibm.CognosDM.Services.Contracts"
      Id = $t.Id; DestinationPortName = $t.DestinationPortName; SourcePortName = $t.SourcePortName; TransitionRule = $t.TransitionRule
      Email = $t.Email; IsDefault = $t.IsDefault; SourceWorkflowStateToolboxItemId = $t.SourceWorkflowStateToolboxItemId
      DestinationWorkflowStateToolboxItemId = $t.DestinationWorkflowStateToolboxItemId }
  })
  $req = [ordered]@{ '$type' = "$ns.TemplateWorkflowSaveRequest, Ibm.CognosDM.Services.Contracts"
    Id = $d.Id; Name = $d.Name; Description = $d.Description; DefaultWorkflowStateToolboxItemId = $d.DefaultWorkflowStateToolboxItemId
    TemplateWorkflowStateSaveRequests = [ordered]@{ '$type' = "System.Collections.Generic.List`1[[$ns.TemplateWorkflowStateSaveRequest, Ibm.CognosDM.Services.Contracts]], mscorlib"; '$values' = $states }
    TemplateWorkflowTransitionSaveRequests = [ordered]@{ '$type' = "System.Collections.Generic.List`1[[$ns.TemplateWorkflowTransitionSaveRequest, Ibm.CognosDM.Services.Contracts]], mscorlib"; '$values' = $transitions } }
  $res = Invoke-Cdm $admin POST "/api/TemplateWorkflow/UpdateTemplateWorkflow" $req
  Write-Host "workflow $($wf.Name): users assigned to $($states.Count) states, refresh errors: $(@($res.RefreshErrors).Count)"
  if ($wf.IsDefault) {
    $applied = 0
    foreach ($rid in $reportIds) {
      # the Administrator may not be allowed to change the workflow of some reports: warn, do not stop (Verify-Users checks what the users can see)
      try { Invoke-Cdm $admin POST "/api/CdmReport/AssignTemplateWorkflowToReport?workflowTemplateId=$($wf.Id)&reportId=$rid" $null | Out-Null; $applied++ }
      catch { Write-Warning "workflow $($wf.Name) not applied to report ${rid}: $(($_.Exception.Message -replace '\s+', ' ').Substring(0, [Math]::Min(160, $_.Exception.Message.Length)))" }
    }
    Write-Host "workflow $($wf.Name) applied to $applied of $($reportIds.Count) reports"
  }
}
[IO.File]::WriteAllLines($OutFile, $rows, (New-Object Text.UTF8Encoding($false)))
Write-Host "Wrote $Count users to $OutFile"
