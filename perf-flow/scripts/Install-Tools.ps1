# Makes Java, Python and JMeter available to the rest of the job, without installers or admin rights.
# Uses what the runner already has (java/python on PATH, JMETER_HOME); anything missing is unpacked once from the zips in
# PERF_TOOL_ZIPS (downloaded by the workflow's 'tools' job) or, failing that, downloaded, into the runner's tool cache and reused by later runs. Python is the official embeddable zip.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$cache = if ($env:RUNNER_TOOL_CACHE) { Join-Path $env:RUNNER_TOOL_CACHE 'perf-flow' } else { Join-Path $env:RUNNER_TEMP 'perf-flow-tools' }
New-Item -ItemType Directory -Force $cache | Out-Null

function Get-Zip([string[]]$urls, $name) {
  $dir = Join-Path $cache $name
  if (-not (Test-Path (Join-Path $dir '.done'))) {
    Remove-Item $dir -Recurse -Force -ErrorAction SilentlyContinue
    $zip = Join-Path $cache "$name.zip"
    $ok = $false
    $given = if ($env:PERF_TOOL_ZIPS) { Join-Path $env:PERF_TOOL_ZIPS "$name.zip" } else { '' }
    if ($given -and (Test-Path $given)) { Write-Host "Using $given"; Copy-Item $given $zip -Force; $ok = $true }
    foreach ($try in 1..3) { foreach ($url in $urls) {
      if ($ok) { break }
      try { Write-Host "Downloading $name from $url"; Invoke-WebRequest $url -OutFile $zip -UseBasicParsing -TimeoutSec 600; $ok = $true }
      catch { Write-Host "  failed: $($_.Exception.Message)"; Start-Sleep -Seconds (5 * $try) }
    } }
    if (-not $ok) { throw "Could not download $name from: $($urls -join ', ')" }
    Expand-Archive $zip $dir -Force
    Remove-Item $zip -Force
    New-Item -ItemType File (Join-Path $dir '.done') | Out-Null
  }
  $dir
}

# Java (JMeter needs it)
if (Get-Command java -ErrorAction SilentlyContinue) { Write-Host "Java: already on PATH" }
else {
  $dir = Get-Zip 'https://api.adoptium.net/v3/binary/latest/17/ga/windows/x64/jre/hotspot/normal/eclipse' 'jre17'
  $bin = Split-Path (Get-ChildItem $dir -Recurse -Filter java.exe | Select-Object -First 1).FullName
  $bin >> $env:GITHUB_PATH
  "JAVA_HOME=$(Split-Path $bin)" >> $env:GITHUB_ENV
  Write-Host "Java: $bin"
}

# Python (reports). The embeddable build ignores the script folder and PYTHONPATH, so the scripts folder is put in its ._pth file.
if (Get-Command python -ErrorAction SilentlyContinue) { Write-Host "Python: already on PATH" }
else {
  $dir = Get-Zip 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip' 'python312'
  $pth = Get-ChildItem $dir -Filter 'python*._pth' | Select-Object -First 1
  $scripts = Join-Path $env:GITHUB_WORKSPACE 'perf-flow\scripts'
  Set-Content $pth.FullName -Encoding ascii -Value @('python312.zip', '.', $scripts)
  & (Join-Path $dir 'python.exe') --version
  if ($LASTEXITCODE -ne 0) { throw "The embeddable Python in $dir doesn't run" }
  $dir >> $env:GITHUB_PATH
  Write-Host "Python: $dir"
}

# JMeter
if ($env:JMETER_HOME -and (Test-Path (Join-Path $env:JMETER_HOME 'bin\jmeter.bat'))) { $home_ = $env:JMETER_HOME; Write-Host "JMeter: JMETER_HOME" }
else {
  $dir = Get-Zip @('https://dlcdn.apache.org/jmeter/binaries/apache-jmeter-5.6.3.zip', 'https://archive.apache.org/dist/jmeter/binaries/apache-jmeter-5.6.3.zip') 'jmeter563'
  $home_ = Join-Path $dir 'apache-jmeter-5.6.3'
  Write-Host "JMeter: $home_ (JMETER_HOME '$env:JMETER_HOME' not found on this runner)"
}
"PERF_JMETER_HOME=$home_" >> $env:GITHUB_ENV
