#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
expected=42

if [ "$(uname -s)" != Linux ] || [ "$(uname -m)" != aarch64 ]; then
    echo "smoke: must run on linux/aarch64; use docker/run.sh docker/smoke/smoke.sh" >&2
    exit 2
fi
: "${QEMU_CPU:?QEMU_CPU is not set}"
qemu=$(command -v qemu-aarch64)

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

as -o "$work/exit42.o" "$here/exit42.s"
ld -static -nostdlib -o "$work/exit42" "$work/exit42.o"

readelf -h "$work/exit42" | grep -q 'Machine:.*AArch64'
readelf -h "$work/exit42" | grep -q 'Type:.*EXEC'
if readelf -l "$work/exit42" | grep -q INTERP; then
    echo "smoke: ELF is not static" >&2
    exit 1
fi

native=0
env -i setarch -R "$work/exit42" || native=$?

dut=0
env -i setarch -R "$qemu" -cpu "$QEMU_CPU" "$work/exit42" || dut=$?

echo "native exit=$native qemu($QEMU_CPU) exit=$dut expected=$expected"

if [ "$native" -ne "$expected" ] || [ "$dut" -ne "$expected" ]; then
    echo "smoke: FAIL" >&2
    exit 1
fi
echo "smoke: PASS"
