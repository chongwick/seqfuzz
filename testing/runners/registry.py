import argparse
import importlib
import json
import os
import resource
import shlex
import shutil
import stat
import subprocess
import tempfile
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

from testing.runners.base import Runner
from testing.runners.coredump import analyse

LANGUAGES = ("php", "js", "ruby")
EXTENSIONS = {"php": "php", "js": "js", "ruby": "rb"}
CLASSES = {"php": "PhpRunner", "js": "JsRunner", "ruby": "RubyRunner"}
WORK_ROOT = Path("/tmp/seqfuzz-work")
SEARCH_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
ASAN_OPTIONS = ("detect_leaks=0:abort_on_error=1:symbolize=1:allocator_may_return_null=1"
                ":hard_rss_limit_mb=2048")
UBSAN_OPTIONS = "print_stacktrace=1:halt_on_error=1"
REJECTED_FLAG = ("bad option", "unrecognized flag", "unknown flag", "invalid option",
                 "invalid switch")
DEFAULT_STACK = 8 * 1024 * 1024
BIG_STACK = 1024 * 1024 * 1024


class ConfigurationError(FileNotFoundError):
    pass


def soft_limit(kind, wanted):
    hard = resource.getrlimit(kind)[1]
    if hard == resource.RLIM_INFINITY:
        return "unlimited" if wanted is None else str(wanted)
    return str(hard if wanted is None else min(wanted, hard))


def child_environment():
    return {"PATH": SEARCH_PATH, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
            "ASAN_OPTIONS": ASAN_OPTIONS, "UBSAN_OPTIONS": UBSAN_OPTIONS}


@lru_cache(maxsize=None)
def accepts_flags(binary, flags):
    try:
        probe = subprocess.run([binary, *flags, "-e", "0"], stdin=subprocess.DEVNULL,
                               capture_output=True, env=child_environment(), timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    complaint = probe.stderr.decode("utf-8", "replace").lower()
    return probe.returncode == 0 and not any(p in complaint for p in REJECTED_FLAG)


@lru_cache(maxsize=None)
def succeeds(command):
    try:
        probe = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                               env=child_environment(), timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0


def remove_tree(directory):
    for parent, names, _ in os.walk(directory):
        for name in names:
            child = os.path.join(parent, name)
            if not os.path.islink(child):
                try:
                    os.chmod(child, stat.S_IRWXU)
                except OSError:
                    pass
    shutil.rmtree(directory, ignore_errors=True)


class SandboxedRunner(Runner):
    flags_env_var = None
    default_mode = None
    mode_names = ()
    diagnostic_asan_options = None
    tail_bytes = 262144

    def __init__(self, mode=None):
        self.check()
        mode = mode or self.default_mode
        if mode not in self.modes():
            raise ValueError(f"unknown {self.language} mode: {mode}")
        self.mode = mode

    def check(self):
        if shutil.which(self.binary()) is None:
            raise ConfigurationError(
                f"{self.language} interpreter not found: {self.binary()!r}; "
                f"set {self.binary_env_var} to an executable")

    @classmethod
    def configured_binary(cls):
        name = os.environ.get(cls.binary_env_var) or cls.default_binary
        found = shutil.which(name)
        return os.path.abspath(found) if found else name

    @classmethod
    def modes(cls):
        return cls.mode_names

    def binary(self):
        name = super().binary()
        found = shutil.which(name)
        return os.path.abspath(found) if found else name

    def extra_flags(self):
        return shlex.split(os.environ.get(self.flags_env_var, ""))

    def accepted(self, *flags):
        return list(flags) if accepts_flags(self.binary(), flags) else []

    def environment(self):
        return child_environment()

    def probe(self, path, timeout=10.0, stack=DEFAULT_STACK, core_limit=None, diagnostic=False):
        reports = []
        command = self.command(path)
        if diagnostic:
            options = f"ASAN_OPTIONS={ASAN_OPTIONS}:{self.diagnostic_asan_options}"
            command = ["env", options, *command]
        result = self.execute(command, timeout, stack=stack, core_limit=core_limit,
                              reports=reports)
        return result, reports[0] if reports else None

    def execute(self, command, timeout, cwd=None, stack=DEFAULT_STACK, core_limit=0,
                reports=None):
        root = Path(os.environ.get("SEQFUZZ_WORK_DIR") or WORK_ROOT).resolve()
        root.mkdir(parents=True, exist_ok=True)
        directory = tempfile.mkdtemp(prefix=f"{self.language}-", dir=root)
        try:
            wrapper = ["env", f"HOME={directory}", f"TMPDIR={directory}", "prlimit",
                       f"--stack={soft_limit(resource.RLIMIT_STACK, stack)}:",
                       f"--core={soft_limit(resource.RLIMIT_CORE, core_limit)}:"]
            result = super().execute(wrapper + command, timeout,
                                     cwd=os.fspath(cwd or directory))
            if reports is not None and result.signal is not None:
                reports.extend(filter(None, map(analyse, Path(directory).glob("core*"))))
            return result
        finally:
            remove_tree(directory)


def runner_class(language):
    if language not in CLASSES:
        raise ValueError(f"unknown language: {language}")
    module = importlib.import_module(f"testing.runners.{language}")
    return getattr(module, CLASSES[language])


def get_runner(language, mode=None):
    return runner_class(language)(mode)


def all_runners():
    for language in LANGUAGES:
        cls = runner_class(language)
        for mode in cls.modes():
            yield cls(mode)


def main(argv=None):
    from testing.triage import classify, confirm

    parser = argparse.ArgumentParser(prog="testing.runners.registry")
    parser.add_argument("language", choices=LANGUAGES)
    parser.add_argument("file")
    parser.add_argument("--mode")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--confirm", action="store_true")
    options = parser.parse_args(argv)
    try:
        runner = get_runner(options.language, options.mode)
    except (ValueError, ConfigurationError) as problem:
        parser.error(str(problem))
    if not os.path.isfile(options.file):
        parser.error(f"no such file: {options.file}")
    result = runner.run(options.file, options.timeout)
    finding = classify(result, options.language)
    if finding and options.confirm:
        finding = confirm(finding, runner, options.file, options.timeout)
    print(json.dumps({"result": asdict(result),
                      "finding": asdict(finding) if finding else None}, indent=2))


if __name__ == "__main__":
    main()
