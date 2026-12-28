#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "$0")"
export PATH="$PWD/.venv/bin:$PATH"
export ASSISTANT_DEFAULT_BACKEND="${ASSISTANT_DEFAULT_BACKEND:-llama-cpp-server}"
export ASSISTANT_DATA_DIR="${ASSISTANT_DATA_DIR:-$PWD/data}"
export ASSISTANT_TTS="${ASSISTANT_TTS:-1}"
export ASSISTANT_STT="${ASSISTANT_STT:-1}"
export ASSISTANT_TTS_SPEAK="${ASSISTANT_TTS_SPEAK:-0}"
export ASSISTANT_LIBRARY_DEFAULTS="${ASSISTANT_LIBRARY_DEFAULTS:-0}"
export ASSISTANT_AUTHORIZED_DIRS="${ASSISTANT_AUTHORIZED_DIRS:-$ASSISTANT_DATA_DIR/documents}"
export VICTORIQUE_RESTART_LOCAL_SERVERS=0
export QT_QUICK_BACKEND="${QT_QUICK_BACKEND:-software}"
export QTWEBENGINE_CHROMIUM_FLAGS="${QTWEBENGINE_CHROMIUM_FLAGS:---disable-gpu}"
if [[ -x .local-ollama/usr/bin/ollama && -z "${OLLAMA_BASE_URL:-}" ]]; then
    export OLLAMA_BASE_URL=http://127.0.0.1:11439
    if ! curl -fsS "$OLLAMA_BASE_URL/api/version" >/dev/null 2>&1; then
        ./ollama-local.sh serve > .local-ollama/server.log 2>&1 &
        pid=$!
        trap 'kill "$pid" 2>/dev/null || true' EXIT
        for i in {1..60}; do
            curl -fsS "$OLLAMA_BASE_URL/api/version" >/dev/null 2>&1 && break
            sleep 0.25
        done
        curl -fsS "$OLLAMA_BASE_URL/api/version" >/dev/null
    fi
    # Pick the initial model only. A model saved in the UI takes precedence.
    models=.local-ollama/.ollama/models/manifests/registry.ollama.ai/library/qwen2.5
    default_model=qwen2.5:3b
    if [[ -f "$models/0.5b" ]]; then
        if [[ ! -f "$models/3b" ]] || [[ "${OLLAMA_VULKAN:-1}" == 0 ]] ||
           { ! compgen -G '/dev/dri/renderD*' >/dev/null && [[ ! -c /dev/nvidia0 ]]; }; then
            default_model=qwen2.5:0.5b
        fi
    fi
    export ASSISTANT_MODEL="${ASSISTANT_MODEL:-$default_model}"
fi
.venv/bin/python run.py "$@"
