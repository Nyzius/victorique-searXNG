#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "$0")"
export HOME="$PWD/.local-ollama"
export OLLAMA_HOST=127.0.0.1:11439
export OLLAMA_NO_CLOUD=1
export OLLAMA_VULKAN="${OLLAMA_VULKAN:-1}"
export LD_LIBRARY_PATH="$HOME/usr/lib/ollama"
exec "$HOME/usr/bin/ollama" "$@"
