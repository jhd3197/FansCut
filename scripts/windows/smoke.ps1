<#
.SYNOPSIS
  Check a built portable bundle: it runs, imports its dependencies, finds ffmpeg and serves the UI.
#>
param([Parameter(Mandatory)][string]$Root, [int]$Port = 7471)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path $Root).Path
$py = Join-Path $Root "python\python.exe"
$module = if ($env:PYTHON_MODULE) { $env:PYTHON_MODULE } else { "fanscut" }
$health = if ($env:HEALTH_PATH) { $env:HEALTH_PATH } else { "/healthz" }
$env:PATH = "$Root\ffmpeg;$env:PATH"
$env:FANSCUT_CONFIG = Join-Path $env:TEMP "fanscut-smoke\config.yaml"
$env:FANSCUT_DATA_DIR = Join-Path $env:TEMP "fanscut-smoke\data"
Remove-Item -Recurse -Force (Split-Path $env:FANSCUT_CONFIG) -ErrorAction SilentlyContinue

& $py -I -m $module --version
if ($LASTEXITCODE) { throw "$module --version failed" }
& $py -I -c "import $module, $module.server, numpy, PIL, prompture; print('imports ok')"
if ($LASTEXITCODE) { throw "an import failed" }
& "$Root\ffmpeg\ffmpeg.exe" -version | Select-Object -First 1
if ($LASTEXITCODE) { throw "ffmpeg does not run" }
& "$Root\ffmpeg\ffprobe.exe" -version | Select-Object -First 1
if ($LASTEXITCODE) { throw "ffprobe does not run" }

$log = Join-Path $env:TEMP "fanscut-smoke.log"
$proc = Start-Process $py -ArgumentList "-I", "-m", $module, "serve", "--host", "127.0.0.1", "--port", $Port -PassThru `
    -RedirectStandardOutput $log -RedirectStandardError "$log.err"
try {
    $status = $null
    for ($i = 0; $i -lt 60 -and -not $status; $i++) {
        Start-Sleep -Seconds 1
        if ($proc.HasExited) { throw "fanscut exited early (code $($proc.ExitCode))" }
        try { $status = Invoke-RestMethod "http://127.0.0.1:$Port$health" -TimeoutSec 3 } catch { }
    }
    if (-not $status) { throw "the API did not come up" }
    Write-Host "health: $($status | ConvertTo-Json -Compress)"
    $page = Invoke-WebRequest "http://127.0.0.1:$Port/" -UseBasicParsing
    if ($page.Content -notmatch 'id="root"') { throw "the web UI is not served" }
    if (-not (Test-Path $env:FANSCUT_CONFIG)) { throw "config.yaml was not created" }
    Write-Host "smoke ok"
} finally {
    if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
    if (Test-Path "$log.err") { Get-Content "$log.err" -Tail 15 }
}
