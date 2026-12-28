#!/usr/bin/env bash
# Linux with the system Ollama application.
set -euo pipefail
cd -- "$(dirname -- "$0")"
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
if [[ "${VICTORIQUE_VOICE:-0}" == 1 ]]; then
    .venv/bin/python -m pip install -r requirements-voice.txt
    .venv/bin/python scripts/voice_models.py
fi
if command -v ollama >/dev/null && ollama list >/dev/null 2>&1; then
    ollama pull "${ASSISTANT_MODEL:-qwen2.5:3b}"
    ollama pull nomic-embed-text
else
    echo 'Para o chat local, instale e inicie o Ollama e execute este instalador novamente.'
fi
echo 'Use ./run.sh para abrir a Victorique.'
