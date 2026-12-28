#!/usr/bin/env bash
set -eu
base=$(cd -- "$(dirname -- "$0")" && pwd)
export LD_LIBRARY_PATH="$base/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
# Arch keeps the CPU backends in a plugin directory outside LD_LIBRARY_PATH.
plugins="$base/usr/lib/ggml"
if [[ -z "${GGML_BACKEND_PATH:-}" && -d "$plugins" ]]; then
    backend=x64
    flags=$(grep -m1 '^flags' /proc/cpuinfo || true)
    if [[ -f "$plugins/libggml-cpu-haswell.so" && " $flags " == *" avx2 "* &&
          " $flags " == *" fma "* && " $flags " == *" f16c "* &&
          " $flags " == *" bmi2 "* && " $flags " == *" bmi1 "* ]]; then
        backend=haswell
    fi
    export GGML_BACKEND_PATH="$plugins/libggml-cpu-$backend.so"
    if [[ ! -f "$GGML_BACKEND_PATH" ]]; then
        echo "Biblioteca de CPU do ggml ausente em $plugins" >&2
        exit 1
    fi
fi
exec "$base/usr/bin/llama-server" "$@"
