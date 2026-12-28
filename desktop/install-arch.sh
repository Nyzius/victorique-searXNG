#!/usr/bin/env bash
# Install locally from Arch's pacman database. No system packages are modified.
set -euo pipefail
cd -- "$(dirname -- "$0")"
python -m venv .venv
export PATH="$PWD/.venv/bin:$PATH"
.venv/bin/python -m pip install -r requirements-linux.txt
if [[ "${VICTORIQUE_VOICE:-1}" == 1 ]]; then
    .venv/bin/python -m pip install -r requirements-voice.txt
    .venv/bin/python scripts/voice_models.py
fi
tmp=$(mktemp -d)
cleanup() {
    if [[ -n "${pid:-}" ]]; then kill "$pid" 2>/dev/null || true; fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
mkdir -p .local-ollama
chmod 700 .local-ollama
extract_arch_package() {
    local pkg=$1 dest=$2 url hash
    shift 2
    read -r url hash < <(pacman -Sddp --print-format '%l %h' "extra/$pkg" | grep "/$pkg-[0-9]") || return 1
    curl -fsSL --retry 2 "$url" -o "$tmp/pkg.zst" ||
        curl -fsSL --retry 2 "https://geo.mirror.pkgbuild.com/extra/os/x86_64/${url##*/}" -o "$tmp/pkg.zst" || return 1
    echo "$hash  $tmp/pkg.zst" | sha256sum -c - || return 1
    bsdtar -C "$dest" -xf "$tmp/pkg.zst" "$@"
}
if [[ ! -x .local-ollama/usr/bin/ollama ]]; then
    extract_arch_package ollama .local-ollama usr/bin/ollama usr/lib/ollama
fi
if [[ ! -f .local-ollama/usr/lib/ollama/vulkan/libggml-vulkan.so ]]; then
    local_version=$(./ollama-local.sh --version 2>&1 | grep -Eo '[0-9]+\.[0-9]+\.[0-9]+' | tail -1 || true)
    vk_version=$(pacman -Sddp --print-format '%v' extra/ollama-vulkan || true)
    if [[ "$local_version" == "${vk_version%-*}" && -n "$local_version" ]]; then
        extract_arch_package ollama-vulkan .local-ollama usr/lib/ollama/vulkan || echo "Vulkan indisponível. A CPU continua habilitada."
    else
        echo "Sem pacote Vulkan da mesma versão do Ollama. A CPU continua habilitada."
    fi
fi
url=http://127.0.0.1:11439/api/version
if ! curl -fsS "$url" >/dev/null 2>&1; then
    ./ollama-local.sh serve >.local-ollama/server.log 2>&1 &
    pid=$!
    for i in {1..60}; do
        curl -fsS "$url" >/dev/null 2>&1 && break
        sleep 0.5
    done
fi
curl -fsS "$url" >/dev/null
./ollama-local.sh pull qwen2.5:0.5b
./ollama-local.sh pull qwen2.5:3b
./ollama-local.sh pull nomic-embed-text
if [[ "${VICTORIQUE_HEAVY:-0}" == 1 ]]; then
    ./ollama-local.sh pull qwen2.5-coder:7b
    ./ollama-local.sh pull qwen3:8b
fi
if [[ "${VICTORIQUE_VISION:-0}" == 1 ]]; then
    ./ollama-local.sh pull qwen3.5:4b
fi
if [[ "${VICTORIQUE_LLAMA_VISION:-0}" == 1 ]]; then
    target="${ASSISTANT_DATA_DIR:-$PWD/data}/llama.cpp"
    if ! command -v llama-server >/dev/null && [[ ! -e "$target/llama-server" ]]; then
        mkdir -p "$target"
        extract_arch_package llama-cpp "$target" usr/bin/llama-server usr/lib
        extract_arch_package ggml "$target" usr/lib
        # Keep the CPU backend available and let ggml discover Vulkan next to llama-server.
        if [[ "${VICTORIQUE_LLAMA_VULKAN:-1}" == 1 ]] &&
            [[ "$(pacman -Sddp --print-format '%v' extra/ggml)" == "$(pacman -Sddp --print-format '%v' extra/ggml-vulkan)" ]]; then
            if extract_arch_package ggml-vulkan "$target" usr/lib/ggml/libggml-vulkan.so; then
                ln -sfn ../lib/ggml/libggml-vulkan.so "$target/usr/bin/libggml-vulkan.so"
            else
                echo "Vulkan do llama.cpp indisponível. A CPU continua habilitada."
            fi
        fi
        install -m755 scripts/llama-arch.sh "$target/llama-server"
    fi
    if [[ -x "$target/llama-server" ]]; then "$target/llama-server" --version; fi
    .venv/bin/python scripts/setup_llama_vision.py
fi
if [[ "${VICTORIQUE_ADVANCED_VOICE:-0}" == 1 ]]; then
    .venv/bin/python scripts/setup_voice.py
    if [[ "${VICTORIQUE_VULKAN_VOICE:-0}" == 1 ]]; then
        .venv/bin/python scripts/build_omnivoice_server.py --runtime "${ASSISTANT_DATA_DIR:-$PWD/data}/audio/omnivoice/bin" --vulkan
    fi
fi
echo 'Pronto. Execute ./run.sh'
