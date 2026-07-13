$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

$PythonArgs = @()
if ($env:PYTHON_BIN) {
    $Python = $env:PYTHON_BIN
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $Python = "py"
    $PythonArgs = @("-3.11")
} else {
    $Python = "python"
}
try {
    & $Python @PythonArgs -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
    if ($LASTEXITCODE -ne 0) { throw "versao antiga" }
} catch {
    Write-Error "Python 3.11 ou superior nao foi encontrado (tentativa: $Python)."
}

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Criando ambiente virtual em .venv..."
    & $Python @PythonArgs -m venv .venv
}

$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar as dependencias." }

@("runtime\sessions", "runtime\audio", "runtime\logs") | ForEach-Object {
    New-Item -ItemType Directory -Force -Path $_ | Out-Null
}

Write-Host ""
Write-Host "Verificando integracoes locais (nenhum programa ou modelo sera instalado)..."
if (Get-Command ollama -ErrorAction SilentlyContinue) {
    Write-Host "[ok] Executavel Ollama encontrado."
    $OllamaUrl = if ($env:OLLAMA_BASE_URL) { $env:OLLAMA_BASE_URL } else { "http://127.0.0.1:11434" }
    try {
        Invoke-RestMethod -Uri "$OllamaUrl/api/tags" -TimeoutSec 3 | Out-Null
        Write-Host "[ok] Servidor Ollama respondeu."
    } catch {
        Write-Warning "Ollama esta instalado, mas o servidor local nao respondeu. Execute: ollama serve"
    }
} else {
    Write-Warning "Ollama nao encontrado. Instale-o e baixe manualmente um modelo."
}

$Espeak = $env:ESPEAK_PATH
if (-not $Espeak) {
    $Command = Get-Command espeak-ng.exe -ErrorAction SilentlyContinue
    if ($Command) { $Espeak = $Command.Source }
}
if (-not $Espeak) {
    @(
        "$env:ProgramFiles\eSpeak NG\espeak-ng.exe",
        "${env:ProgramFiles(x86)}\eSpeak NG\espeak-ng.exe"
    ) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1 | ForEach-Object { $Espeak = $_ }
}
if ($Espeak -and (Test-Path $Espeak)) {
    Write-Host "[ok] eSpeak NG encontrado em: $Espeak"
} else {
    Write-Warning "eSpeak NG nao encontrado. Instale-o ou defina ESPEAK_PATH."
}

Write-Host ""
Write-Host "Configuracao concluida. Inicie com: scripts\run.ps1"
