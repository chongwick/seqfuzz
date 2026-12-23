#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"

if [ -n "${DOCKER:-}" ]; then
    docker_bin="$DOCKER"
elif command -v docker >/dev/null 2>&1; then
    docker_bin="$(command -v docker)"
else
    docker_bin="/Applications/Docker.app/Contents/Resources/bin/docker"
    export PATH="$PATH:$(dirname "$docker_bin")"
fi

if ! "$docker_bin" image inspect seqfuzz-dev:latest </dev/null >/dev/null 2>&1; then
    env -u SEQFUZZ_IMAGE "$script_dir/run.sh" --build
fi

exec "$docker_bin" build \
    --tag seqfuzz-fuzz:latest \
    --file "$script_dir/Dockerfile.fuzz" \
    "$@" \
    "$script_dir" </dev/null
