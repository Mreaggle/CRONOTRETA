#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON_BIN:-python3}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Erro: Python 3.11 ou superior nao foi encontrado (tentativa: $PYTHON_BIN)." >&2
  exit 1
fi

if ! "$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "Erro: esta aplicacao exige Python 3.11 ou superior." >&2
  "$PYTHON_BIN" --version >&2 || true
  exit 1
fi

if [[ ! -d .venv ]]; then
  echo "Criando ambiente virtual em .venv..."
  "$PYTHON_BIN" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

mkdir -p runtime/sessions runtime/audio runtime/logs

echo
echo "Verificando integracoes locais (nenhum programa ou modelo sera instalado)..."
if command -v ollama >/dev/null 2>&1; then
  echo "[ok] Executavel Ollama encontrado."
  if command -v curl >/dev/null 2>&1 && curl --silent --fail --max-time 3 \
    "${OLLAMA_BASE_URL:-http://127.0.0.1:11434}/api/tags" >/dev/null; then
    echo "[ok] Servidor Ollama respondeu."
  else
    echo "[aviso] Ollama esta instalado, mas o servidor local nao respondeu. Execute: ollama serve"
  fi
else
  echo "[aviso] Ollama nao encontrado. Instale-o e baixe manualmente um modelo."
fi

ESPEAK_CANDIDATE="${ESPEAK_PATH:-}"
if [[ -z "$ESPEAK_CANDIDATE" ]]; then
  ESPEAK_CANDIDATE="$(command -v espeak-ng 2>/dev/null || true)"
fi
if [[ -n "$ESPEAK_CANDIDATE" && -x "$ESPEAK_CANDIDATE" ]]; then
  echo "[ok] eSpeak NG encontrado em: $ESPEAK_CANDIDATE"
else
  echo "[aviso] eSpeak NG nao encontrado. Instale-o ou defina ESPEAK_PATH."
fi

echo
echo "Configuracao concluida. Inicie com: scripts/run.sh"
