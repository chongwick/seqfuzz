#!/usr/bin/env bash
set -euo pipefail

image="seqfuzz-dev:latest"
lock="/tmp/seqfuzz-dev-build.lock"
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
repo_root="$(cd "$script_dir/../.." && pwd -P)"

fail() {
    echo "seqfuzz: $1" >&2
    exit 125
}

[ "$#" -gt 0 ] || fail "usage: run.sh --build | <command> [args...]"

if [ -n "${DOCKER:-}" ]; then
    docker_bin="$DOCKER"
elif command -v docker >/dev/null 2>&1; then
    docker_bin="$(command -v docker)"
else
    docker_bin="/Applications/Docker.app/Contents/Resources/bin/docker"
fi
command -v "$docker_bin" >/dev/null 2>&1 || fail "docker engine not reachable"
case "$docker_bin" in
    */*) export PATH="$PATH:$(dirname "$docker_bin")" ;;
esac

engine_reachable() {
    "$docker_bin" version --format '{{.Server.Version}}' </dev/null >/dev/null 2>&1 &
    local pid=$!
    local ticks=0
    while kill -0 "$pid" 2>/dev/null; do
        if [ "$ticks" -ge 100 ]; then
            kill -9 "$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
            return 1
        fi
        sleep 0.1
        ticks=$((ticks + 1))
    done
    wait "$pid"
}

image_exists() {
    "$docker_bin" image inspect "$image" </dev/null >/dev/null 2>&1
}

older_than_a_minute() {
    [ -n "$(find "$1" -maxdepth 0 -mmin +1 2>/dev/null)" ]
}

reap_stale_lock() {
    if ! mkdir "$lock.reap" 2>/dev/null; then
        if older_than_a_minute "$lock.reap"; then
            rmdir "$lock.reap" 2>/dev/null || true
        fi
        return 0
    fi
    local owner
    owner="$(cat "$lock/pid" 2>/dev/null || true)"
    if [ -n "$owner" ]; then
        if ! ps -p "$owner" >/dev/null 2>&1; then
            rm -rf "$lock"
        fi
    elif older_than_a_minute "$lock"; then
        rm -rf "$lock"
    fi
    rmdir "$lock.reap" 2>/dev/null || true
}

release_lock() {
    rm -rf "$lock"
    trap - EXIT INT TERM HUP
}

acquire_lock() {
    until mkdir "$lock" 2>/dev/null; do
        reap_stale_lock
        sleep 1
    done
    trap release_lock EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    trap 'exit 129' HUP
    echo "$$" >"$lock/pid"
}

build_image() {
    "$docker_bin" build \
        --build-arg "HOST_UID=$(id -u)" \
        --tag "$image" \
        --file "$script_dir/Dockerfile" \
        "$script_dir" </dev/null >&2
}

mount_read_only() {
    local entry
    local name
    for entry in "$1"/* "$1"/.[!.]*; do
        [ -e "$entry" ] || continue
        name="${entry##*/}"
        case "$2/$name" in
            /work/testing | /work/testing/data | */.git | */.pytest_cache | */__pycache__ | */.DS_Store) continue ;;
        esac
        run_args+=(--volume "$entry:$2/$name:ro")
    done
}

engine_reachable || fail "docker engine not reachable"

if [ -n "${SEQFUZZ_IMAGE:-}" ] && [ "$SEQFUZZ_IMAGE" != "$image" ]; then
    [ "$1" != "--build" ] || fail "--build builds $image only; unset SEQFUZZ_IMAGE"
    image="$SEQFUZZ_IMAGE"
    image_exists || fail "image $image not found; build it with testing/docker/build-fuzz.sh"
fi

if [ "$1" = "--build" ]; then
    acquire_lock
    build_image
    release_lock
    exit 0
fi

if ! image_exists; then
    acquire_lock
    if ! image_exists; then
        build_image
    fi
    release_lock
fi

run_args=(run --rm --init --interactive
    --user "$(id -u):$(id -g)"
    --workdir /work)

if [ "${SEQFUZZ_READONLY:-}" = "1" ]; then
    mkdir -p "$repo_root/testing/data"
    mount_read_only "$repo_root" /work
    mount_read_only "$repo_root/testing" /work/testing
    run_args+=(--volume "$repo_root/testing/data:/work/testing/data"
        --env PYTHONDONTWRITEBYTECODE=1
        --env "PYTEST_ADDOPTS=-o cache_dir=/tmp/pytest-cache")
else
    run_args+=(--volume "$repo_root:/work")
fi

if [ -t 0 ]; then
    run_args+=(--tty)
fi

for name in $(compgen -e); do
    case "$name" in
        SEQFUZZ_*) run_args+=(--env "$name") ;;
    esac
done

extra_args=()
if [ -n "${SEQFUZZ_DOCKER_ARGS:-}" ]; then
    read -r -a extra_args <<<"$SEQFUZZ_DOCKER_ARGS"
fi

exec "$docker_bin" "${run_args[@]}" ${extra_args[@]+"${extra_args[@]}"} "$image" "$@"
