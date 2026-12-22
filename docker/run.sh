#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo=$(dirname -- "$here")
image=${SEQIR_IMAGE:-seqir-arm64:1.1}
if [ "$#" -eq 0 ]; then
    set -- bash
fi
tty=
if [ -t 0 ] && [ -t 1 ]; then
    tty=-t
fi
exec docker run --rm -i $tty --init \
    --platform linux/arm64 \
    --network none \
    --cap-drop ALL \
    --security-opt no-new-privileges \
    --security-opt seccomp=unconfined \
    --ulimit core=0 \
    --user "$(id -u):$(id -g)" \
    -v "$repo:/work" \
    -w /work \
    "$image" "$@"
