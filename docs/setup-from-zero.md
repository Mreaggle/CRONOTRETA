# Setup do zero

Este guia é para quem clonou o projeto em uma máquina nova.

## Pré-requisitos

- Python 3.11+ com `venv` e `pip`;
- Ollama local;
- um modelo de texto instalado no Ollama;
- eSpeak NG;
- SQLite 3;
- navegador moderno.

## Linux/WSL Debian ou Ubuntu

```bash
sudo apt-get update && \
sudo apt-get install -y python3 python3-venv python3-pip curl ca-certificates espeak-ng sqlite3 && \
command -v ollama >/dev/null 2>&1 || curl -fsSL https://ollama.com/install.sh | sh && \
(pgrep -x ollama >/dev/null || (ollama serve >/tmp/cronotreta-ollama.log 2>&1 &)) && \
until curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1; do sleep 1; done && \
ollama pull qwen3.5:4b && \
chmod +x scripts/setup.sh scripts/run.sh && \
scripts/setup.sh && \
scripts/run.sh
```

Modelo mais leve:

```bash
ollama pull qwen3:1.7b
```

## Windows PowerShell

```powershell
Set-ExecutionPolicy -Scope Process Bypass
scripts\setup.ps1
scripts\run.ps1
```

Se o eSpeak NG não for detectado:

```powershell
$env:ESPEAK_PATH = "C:\Program Files\eSpeak NG\espeak-ng.exe"
scripts\run.ps1
```

## Execução manual

Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m app
```

Windows:

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m app
```

Abra:

```text
http://127.0.0.1:8765
```

## Validação

```bash
python -m pytest -q
python scripts/smoke_test.py
```

O smoke test não exige inferência real.

## Arquivos locais

Não versionados:

- `.env`;
- `runtime/`;
- banco SQLite;
- WAVs;
- logs;
- jobs de avatar;
- personagens personalizados locais.

