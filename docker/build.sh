#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
image=${SEQIR_IMAGE:-seqir-arm64:1.1}
exec docker build --platform linux/arm64 -t "$image" "$here"
