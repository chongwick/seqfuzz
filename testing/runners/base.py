import os
import re
import signal
import subprocess
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass

STATUSES = ("ok", "error", "timeout", "crash", "sanitizer")
CRASH_SIGNALS = frozenset((signal.SIGSEGV, signal.SIGABRT, signal.SIGBUS, signal.SIGILL,
                           signal.SIGFPE, signal.SIGTRAP, signal.SIGSYS))
ABORT_SIGNALS = frozenset(("SIGABRT", "SIGTRAP", "SIGILL"))
SANITIZER = re.compile(
    r"ERROR: (Address|HWAddress|Leak)Sanitizer|WARNING: (Memory|Thread)Sanitizer"
    r"|:\d+:\d+: runtime error: ")


@dataclass(frozen=True)
class RunResult:
    status: str
    exit_code: int | None
    signal: str | None
    stdout_tail: str
    stderr_tail: str
    duration: float


class Tail(threading.Thread):
    def __init__(self, stream, limit):
        super().__init__(daemon=True)
        self.stream = stream
        self.limit = limit
        self.data = b""
        self.report = None

    def run(self):
        try:
            while chunk := self.stream.read1(65536):
                window = self.data + chunk
                if self.report is None:
                    found = SANITIZER.search(window.decode("utf-8", "replace"))
                    if found:
                        self.report = found.group(0)
                self.data = window[-self.limit:]
        except (OSError, ValueError):
            return

    def text(self):
        return self.data.decode("utf-8", "replace")


class Runner(ABC):
    language = None
    extension = None
    binary_env_var = None
    default_binary = None
    tail_bytes = 16384
    signal_exit_codes = False
    benign_aborts = ()

    def binary(self):
        return os.environ.get(self.binary_env_var) or self.default_binary

    @abstractmethod
    def command(self, path):
        ...

    @abstractmethod
    def syntax_check(self, path):
        ...

    def environment(self):
        return dict(os.environ)

    def run(self, path, timeout=10.0, cwd=None):
        if cwd is None:
            return self.execute(self.command(path), timeout)
        return self.execute(self.command(path), timeout, cwd=cwd)

    def is_benign(self, name, stderr):
        return name in ABORT_SIGNALS and any(p in stderr for p in self.benign_aborts)

    def execute(self, command, timeout, cwd=None):
        started = time.monotonic()
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, start_new_session=True,
                                 env=self.environment(), cwd=cwd)
        out = Tail(child.stdout, self.tail_bytes)
        err = Tail(child.stderr, self.tail_bytes)
        out.start()
        err.start()
        expired = False
        try:
            child.wait(timeout)
        except subprocess.TimeoutExpired:
            expired = True
        finally:
            self._kill_group(child)
        duration = time.monotonic() - started
        out.join(2)
        err.join(2)
        for reader in (out, err):
            if not reader.is_alive():
                reader.stream.close()
        code, name = self._decode(child.returncode)
        status = self._classify(expired, code, name, err)
        return RunResult(status, code, name, out.text(), err.text(), duration)

    def _kill_group(self, child):
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        child.wait()

    def _decode(self, returncode):
        number = None
        if returncode < 0:
            number = -returncode
        elif self.signal_exit_codes and returncode > 128 \
                and returncode - 128 in {int(s) for s in CRASH_SIGNALS}:
            number = returncode - 128
        if number is None:
            return returncode, None
        try:
            return None, signal.Signals(number).name
        except ValueError:
            return None, f"SIG{number}"

    def _classify(self, expired, code, name, err):
        if err.report is not None:
            return "sanitizer"
        if expired:
            return "timeout"
        if name is not None:
            crashed = name in {s.name for s in CRASH_SIGNALS}
            if crashed and not self.is_benign(name, err.text()):
                return "crash"
            return "error"
        return "ok" if code == 0 else "error"
