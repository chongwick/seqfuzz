import os
import shutil
import subprocess
from abc import ABC, abstractmethod
from typing import Optional, Tuple

from . import sandbox
from .runresult import RunResult

DEFAULT_QEMU_CPU = "cortex-a72"
QEMU_RESERVED_VA = "0x1000000000"


class Engine(ABC):
    name: str
    default_timeout_s: float = sandbox.DEFAULT_TIMEOUT_S
    seccomp: Optional[sandbox.SeccompHook] = None

    def __init__(self, timeout_s: Optional[float] = None) -> None:
        self.timeout_s = self.default_timeout_s if timeout_s is None else timeout_s

    @abstractmethod
    def wrapper(self) -> Tuple[str, ...]:
        raise NotImplementedError

    def run(self, elf_path) -> RunResult:
        return sandbox.run(elf_path, wrapper=self.wrapper(), timeout_s=self.timeout_s, seccomp=self.seccomp)


class NativeEngine(Engine):
    name = "native"
    default_timeout_s = 2.0
    seccomp = staticmethod(sandbox.strict_allowlist)

    def wrapper(self) -> Tuple[str, ...]:
        return ()


class QemuEngine(Engine):
    name = "qemu"
    default_timeout_s = 10.0

    def __init__(
        self,
        timeout_s: Optional[float] = None,
        cpu: Optional[str] = None,
        binary: Optional[str] = None,
    ) -> None:
        super().__init__(timeout_s)
        found = binary or shutil.which("qemu-aarch64") or shutil.which("qemu-aarch64-static")
        if found is None:
            raise sandbox.SandboxError("qemu-aarch64 not found on PATH")
        self.binary = os.path.abspath(found)
        self.cpu = cpu or os.environ.get("QEMU_CPU") or DEFAULT_QEMU_CPU
        listing = subprocess.run([self.binary, "-cpu", "help"], capture_output=True, text=True, env={})
        if self.cpu.split(",")[0] not in {line.strip() for line in listing.stdout.splitlines()}:
            raise sandbox.SandboxError(f"qemu does not support cpu model {self.cpu!r}")

    def wrapper(self) -> Tuple[str, ...]:
        return (self.binary, "-cpu", self.cpu, "-R", QEMU_RESERVED_VA)


ENGINES = {engine.name: engine for engine in (NativeEngine, QemuEngine)}


def get_engine(name: str, **options) -> Engine:
    return ENGINES[name](**options)
