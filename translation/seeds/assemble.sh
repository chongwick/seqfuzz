#!/usr/bin/env bash
set -u
dir="$(cd "$(dirname "$0")" && pwd)"
if command -v aarch64-linux-gnu-as >/dev/null 2>&1; then
    AS=aarch64-linux-gnu-as
    LD=aarch64-linux-gnu-ld
elif [ "$(uname -m)" = "aarch64" ]; then
    AS=as
    LD=ld
else
    echo "no aarch64 assembler found" >&2
    exit 2
fi
if [ "$(uname -m)" = "aarch64" ]; then
    RUN=()
elif command -v qemu-aarch64 >/dev/null 2>&1; then
    RUN=(qemu-aarch64)
else
    echo "no way to execute aarch64 binaries" >&2
    exit 2
fi
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
pass=0
fail=0
for src in "$dir"/*.s; do
    name="$(basename "$src")"
    bin="$out/${name%.s}"
    if ! want="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]]["expected_exit"])' "$dir/manifest.json" "$name")"; then
        echo "FAIL $name manifest"
        fail=$((fail + 1))
        continue
    fi
    if ! "$AS" --fatal-warnings -o "$bin.o" "$src" || ! "$LD" -static -nostdlib -o "$bin" "$bin.o"; then
        echo "FAIL $name build"
        fail=$((fail + 1))
        continue
    fi
    timeout 10 ${RUN[@]+"${RUN[@]}"} "$bin"
    got=$?
    if [ "$got" -eq "$want" ]; then
        echo "PASS $name exit=$got"
        pass=$((pass + 1))
    else
        echo "FAIL $name exit=$got expected=$want"
        fail=$((fail + 1))
    fi
done
echo "passed=$pass failed=$fail"
[ "$fail" -eq 0 ] && [ "$pass" -gt 0 ]
