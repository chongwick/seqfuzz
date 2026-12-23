# SeqFuzz development container

Every command of this project runs inside this container, never on the host.

```
testing/docker/run.sh python3 -m pytest testing/tests -q
testing/docker/run.sh --build
```

`run.sh` mounts the repository at `/work`, runs the command there, removes the container and returns the command's exit code. Stdin is passed through; a TTY is allocated only when stdin is a terminal. The image `seqfuzz-dev:latest` is built on first use, and concurrent callers share one build through the lock directory `/tmp/seqfuzz-dev-build.lock`.

## Settings

| Variable | Effect |
| --- | --- |
| `DOCKER` | Path to the docker CLI. Otherwise `docker` on `PATH`, then the Docker Desktop bundle. |
| `SEQFUZZ_*` | Forwarded into the container. |
| `SEQFUZZ_READONLY` | Set to `1`, makes everything except `testing/data` read-only. Use it for fuzzing campaigns, so generated programs cannot change source files. See below. |
| `SEQFUZZ_WORK_DIR` | Parent of the per-run working directories of generated programs. Default `/tmp/seqfuzz-work`, inside the container. |
| `SEQFUZZ_DOCKER_ARGS` | Extra `docker run` arguments, split on whitespace, for example `--cpus 4 --memory 8g`. |

Exit code 125 with `seqfuzz: docker engine not reachable` means Docker is not running.

## Read-only mode

With `SEQFUZZ_READONLY=1`, `/work` and `/work/testing` are directories of the container, and each of their entries is mounted separately: `testing/data` read-write, everything else read-only. Do not go back to mounting the repository as a whole with `testing/data` on top: Docker Desktop for Mac drops a mount nested inside another shared folder within seconds or minutes, and all later writes fail with "Read-only file system".

- Entries are listed at launch. A new top-level file, or a new file directly in `testing/`, appears only in the next container. Changes inside mounted directories are visible at once.
- `.git`, `__pycache__` and `.pytest_cache` at those two levels are not mounted, so git does not work.
- Python writes no bytecode, and the pytest cache goes to `/tmp`. Writes outside `testing/data` and `/tmp` fail.

## Contents

Debian bookworm with Python 3.11 and pytest, Node.js 22 and npm, Ruby 3.4 (Prism, YJIT), PHP 8.2 (opcache, JIT) and Composer, git, curl and a C toolchain.

The PHP JIT is off by default. Turn it on per run:

```
testing/docker/run.sh php -d opcache.enable_cli=1 -d opcache.jit=tracing -d opcache.jit_buffer_size=64M script.php
```

Commands run with the host user's UID and `HOME=/tmp/home`, which is discarded with the container. Project dependencies are not part of the image; install them into the repository (`node_modules/`, `vendor/`).

## Sanitizer fuzz targets

`SEQFUZZ_IMAGE` selects the image `run.sh` uses; the default is `seqfuzz-dev:latest`. `testing/docker/build-fuzz.sh` builds `seqfuzz-fuzz:latest` with sanitizer builds of PHP, Ruby and QuickJS. See `fuzz.md`.
