import mmap
import os
import subprocess
from functools import lru_cache

from testing.runners.registry import SandboxedRunner, child_environment, succeeds

BASE_SETTINGS = ("memory_limit=512M", "display_errors=1", "error_reporting=E_ALL",
                 "max_execution_time=0")
JIT_SETTINGS = ("opcache.enable=1", "opcache.enable_cli=1", "opcache.jit=tracing",
                "opcache.jit_buffer_size=64M", "opcache.jit_hot_func=1",
                "opcache.jit_hot_loop=1")
JIT_PROBE = "exit((opcache_get_status()['jit']['on'] ?? false) ? 0 : 1);"
INSTRUMENTATION_SYMBOLS = (b"__asan_init", b"__msan_init")


@lru_cache(maxsize=None)
def has_opcache(binary):
    try:
        listing = subprocess.run([binary, "-m"], stdin=subprocess.DEVNULL, capture_output=True,
                                 env=child_environment(), timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return b"Zend OPcache" in listing.stdout


@lru_cache(maxsize=None)
def is_instrumented(binary):
    try:
        with open(binary, "rb") as handle, \
                mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as image:
            return any(image.find(symbol) >= 0 for symbol in INSTRUMENTATION_SYMBOLS)
    except (OSError, ValueError):
        return False


def settings(values):
    return [part for value in values for part in ("-d", value)]


def jit_settings(binary):
    loader = () if has_opcache(binary) else ("zend_extension=opcache",)
    return settings(loader + JIT_SETTINGS)


class PhpRunner(SandboxedRunner):
    language = "php"
    extension = "php"
    binary_env_var = "SEQFUZZ_PHP"
    default_binary = "php"
    flags_env_var = "SEQFUZZ_PHP_FLAGS"
    default_mode = "interp"
    mode_names = ("interp", "jit")
    benign_aborts = ("Allowed memory size of", "Maximum function nesting level",
                     "Maximum call stack size of", "Out of memory (allocated",
                     "AddressSanitizer failed to allocate",
                     "AddressSanitizer: hard rss limit exhausted")

    @classmethod
    def modes(cls):
        binary = cls.configured_binary()
        if succeeds((binary, *jit_settings(binary), "-r", JIT_PROBE)):
            return cls.mode_names
        return (cls.default_mode,)

    def mode_flags(self):
        if self.mode == "interp":
            return settings(("opcache.enable_cli=0",))
        return jit_settings(self.binary())

    def command(self, path):
        return [self.binary(), *settings(BASE_SETTINGS), *self.mode_flags(),
                *self.extra_flags(), os.path.abspath(path)]

    def environment(self):
        environment = super().environment()
        if is_instrumented(self.binary()):
            environment["USE_ZEND_ALLOC"] = "0"
        return environment

    def syntax_check(self, path):
        command = [self.binary(), *self.extra_flags(), "-l", os.path.abspath(path)]
        return self.execute(command, 30).status == "ok"
