# Sanitizer fuzz-target image

`seqfuzz-fuzz:latest` is `seqfuzz-dev:latest` plus sanitizer builds of the three fuzzing targets.

```
testing/docker/build-fuzz.sh
SEQFUZZ_IMAGE=seqfuzz-fuzz:latest testing/docker/run.sh <command...>
SEQFUZZ_IMAGE=seqfuzz-fuzz:latest SEQFUZZ_READONLY=1 testing/docker/run.sh <command...>
```

`build-fuzz.sh` builds the dev image first if it is missing and passes its arguments to `docker build`, for example `--no-cache` or `--build-arg JOBS=4`. `run.sh` never builds the fuzz image itself. A clean build takes about 2.5 minutes on 12 arm64 cores; the image is about 1.4 GB (dev image: 1.07 GB). Only arm64 has been built.

## Targets

| Path | Build | Source |
| --- | --- | --- |
| `/opt/seqfuzz/bin/php-asan` | PHP 8.2.37 CLI, debug (`-O0`, assertions), ASan and UBSan, opcache with JIT | `https://www.php.net/distributions/php-8.2.37.tar.xz`, sha256 `aa378de49f461ec66f17e9f6ed6df755452744680fad67275df60e70b40c4263` |
| `/opt/seqfuzz/bin/ruby-asan` | Ruby 3.4.13, ASan, `-O1`, no YJIT | `https://cache.ruby-lang.org/pub/ruby/3.4/ruby-3.4.13.tar.xz`, sha256 `6474dff9c02ea685fc44877a4807a27366bf109b176dad182108bb8c96d09589` |
| `/opt/seqfuzz/bin/qjs-asan` | QuickJS 2026-06-04, ASan, `-O2` | `https://github.com/bellard/quickjs`, commit `6daaa0f12ac4614ffe81376f6f86cc962d4693e7` (2026-12-16; the repository has no tags) |
| `/opt/seqfuzz/bin/qjs` | Same QuickJS commit, no sanitizer, stripped | as above |

PHP extensions: core, ctype, date, hash, json, mbstring, pcre, phar, random, reflection, SPL, standard, tokenizer, opcache. `/opt/seqfuzz/php/etc/php.ini` loads opcache.

## Selecting the targets

The fuzz image sets these, so the runners use the sanitizer builds. A value set on the host overrides the image:

```
SEQFUZZ_PHP=/opt/seqfuzz/bin/php-asan
SEQFUZZ_RUBY=/opt/seqfuzz/bin/ruby-asan
SEQFUZZ_JS=/opt/seqfuzz/bin/qjs-asan
```

Tests that assume Node.js fail in this image unless `SEQFUZZ_JS` is unset: `testing/docker/run.sh env -u SEQFUZZ_JS ...`.

## Running a target by hand

The image sets no sanitizer options; the runners set them per run.

```
export ASAN_OPTIONS=detect_leaks=0:abort_on_error=1:allocator_may_return_null=1
USE_ZEND_ALLOC=0 php-asan script.php
```

`USE_ZEND_ALLOC=0` makes PHP allocate with `malloc`, without which ASan cannot see errors inside the Zend heap. The PHP runner sets it.

## Differences from the stock builds

- PHP is built with `-fno-sanitize=pointer-overflow,shift-base`. Without this, UBSan stops in the JIT assembler (`dynasm/dasm_arm64.h`) during startup whenever JIT is on. `--enable-undefined-sanitizer` is not used because it turns both checks back on.
- PHP uses its bundled PCRE2 (10.40), which is instrumented; the dev image's PHP uses Debian's 10.42.
- Ruby has no YJIT: `--yjit` prints a warning and runs interpreted.
- Ruby keeps its own SEGV handler, so a wild access to unmapped memory prints a Ruby `[BUG]` report, not an ASan report. Errors in `malloc` memory print ASan reports.
