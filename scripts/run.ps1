$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root
$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Error "Ambiente .venv ausente. Execute scripts\setup.ps1 primeiro."
}

$HostAddress = if ($env:COUNCIL_HOST) { $env:COUNCIL_HOST } else { "127.0.0.1" }
$Port = if ($env:COUNCIL_PORT) { $env:COUNCIL_PORT } else { "8765" }
$HealthHost = if ($HostAddress -in @("0.0.0.0", "::")) { "127.0.0.1" } else { $HostAddress }
$Url = "http://${HealthHost}:${Port}"
$env:COUNCIL_OPEN_BROWSER = "0"
$env:BROWSER_AUTO_OPEN = "0"

$BrowserJob = Start-Job -ArgumentList $Url -ScriptBlock {
    param($ServerUrl)
    for ($Attempt = 0; $Attempt -lt 80; $Attempt++) {
        try {
            Invoke-RestMethod -Uri "$ServerUrl/api/health" -TimeoutSec 1 | Out-Null
            Start-Process $ServerUrl
            return
        } catch {
            Start-Sleep -Milliseconds 250
        }
    }
    Write-Warning "O servidor nao respondeu em $ServerUrl/api/health."
}

$ServerExitCode = 0
try {
    & $VenvPython -m app
    $ServerExitCode = $LASTEXITCODE
} finally {
    Stop-Job $BrowserJob -ErrorAction SilentlyContinue
    Remove-Job $BrowserJob -Force -ErrorAction SilentlyContinue
}
if ($ServerExitCode -ne 0) {
    exit $ServerExitCode
}
