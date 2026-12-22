import os
import platform
import shutil
import signal
import subprocess

import pytest

from testing import engines, sandbox
from testing.runresult import RunResult

live = pytest.mark.skipif(
    platform.system() != "Linux" or platform.machine() != "aarch64" or not shutil.which("as"),
    reason="needs aarch64 Linux with binutils",
)


def exit_with(code):
    return f"mov x0, #{code}\nmov x8, #93\nsvc #0\n"


def write(fd, label, length):
    return f"mov x0, #{fd}\nadr x1, {label}\nmov x2, #{length}\nmov x8, #64\nsvc #0\n"


PROGRAMS = {
    "clean": write(1, "text", 6) + exit_with(0) + 'text: .ascii "hello\\n"\n',
    "nonzero": exit_with(7),
    "segv": "mov x1, #0\nldr x0, [x1]\n",
    "spin": "b _start\n",
    "spin_after_write": write(1, "text", 3) + 'hang: b hang\ntext: .ascii "abc"\n',
    "stack": "mov x1, sp\nstr x1, [sp, #-16]!\nmov x0, #1\nmov x1, sp\nmov x2, #8\nmov x8, #64\nsvc #0\n"
    + exit_with(0),
    "large": "mov x0, #1\nadrp x1, buf\nadd x1, x1, :lo12:buf\nmov x2, #0x100000\n"
    "mov x8, #64\nsvc #0\n" + exit_with(0) + ".bss\nbuf: .skip 0x100000\n",
    "forbidden_syscall": "mov x8, #172\nsvc #0\n" + exit_with(0),
    "forbidden_fd": write(2, "text", 1) + exit_with(0) + 'text: .ascii "x"\n',
    "forbidden_exec": "adr x0, path\nmov x1, #0\nmov x2, #0\nmov x8, #221\nsvc #0\n"
    + exit_with(0)
    + 'path: .asciz "/bin/true"\n',
}


@pytest.fixture(scope="session")
def elves(tmp_path_factory):
    directory = tmp_path_factory.mktemp("elves")
    built = {}
    for name, body in PROGRAMS.items():
        source = directory / f"{name}.s"
        source.write_text(f".text\n.global _start\n_start:\n{body}")
        obj = directory / f"{name}.o"
        elf = directory / name
        subprocess.run(["as", "-o", str(obj), str(source)], check=True)
        subprocess.run(["ld", "-static", "-o", str(elf), str(obj)], check=True)
        built[name] = elf
    return built


@pytest.fixture(params=["native", "qemu"])
def engine(request):
    if request.param == "qemu" and not (shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")):
        pytest.skip("qemu-aarch64 not installed")
    return engines.get_engine(request.param, timeout_s=1.0)


@pytest.mark.parametrize(
    "status,killed,expected",
    [
        (0, False, (0, None, False)),
        (7 << 8, False, (7, None, False)),
        (signal.SIGSEGV, False, (-11, 11, False)),
        (signal.SIGKILL, True, (-9, 9, True)),
        (signal.SIGKILL, False, (-9, 9, False)),
        (0, True, (0, None, False)),
    ],
)
def test_status_classification(status, killed, expected):
    result = sandbox.result_from_status(b"", status, killed, 1)
    assert (result.exit_code, result.term_signal, result.timed_out) == expected


@live
def test_clean_exit(engine, elves):
    result = engine.run(elves["clean"])
    assert isinstance(result, RunResult)
    assert (result.stdout, result.exit_code, result.term_signal, result.timed_out) == (b"hello\n", 0, None, False)
    assert result.wall_ns > 0


@live
def test_nonzero_exit(engine, elves):
    result = engine.run(elves["nonzero"])
    assert (result.exit_code, result.term_signal, result.timed_out) == (7, None, False)


@live
def test_fatal_signal(engine, elves):
    result = engine.run(elves["segv"])
    assert (result.term_signal, result.timed_out) == (signal.SIGSEGV, False)


@live
@pytest.mark.parametrize("name,stdout", [("spin", b""), ("spin_after_write", b"abc")])
def test_hang(engine, elves, name, stdout):
    result = engine.run(elves[name])
    assert (result.stdout, result.term_signal, result.timed_out) == (stdout, signal.SIGKILL, True)
    assert 1e9 <= result.wall_ns < 3e9


@live
def test_large_output(engine, elves):
    result = engine.run(elves["large"])
    assert result.exit_code == 0 and result.stdout == bytes(0x100000)


@live
def test_address_layout_is_stable(engine, elves):
    assert len({engine.run(elves["stack"]).stdout for _ in range(64)}) == 1


@live
@pytest.mark.parametrize("name", ["forbidden_syscall", "forbidden_fd", "forbidden_exec"])
def test_native_seccomp(elves, name):
    result = engines.NativeEngine().run(elves[name])
    assert (result.term_signal, result.timed_out) == (signal.SIGSYS, False)


@live
def test_repeated_native_runs_are_stable(elves):
    engine = engines.NativeEngine()
    before = len(os.listdir("/proc/self/fd"))
    for _ in range(1000):
        result = engine.run(elves["clean"])
        assert (result.stdout, result.exit_code, result.term_signal) == (b"hello\n", 0, None)
    assert len(os.listdir("/proc/self/fd")) == before


@live
def test_rejects_non_elf(tmp_path):
    bogus = tmp_path / "bogus"
    bogus.write_text("#!/bin/sh\n")
    bogus.chmod(0o755)
    with pytest.raises(sandbox.SandboxError):
        engines.NativeEngine().run(bogus)


@live
def test_hook_failure_is_not_a_result(elves):
    def broken(libc, address, error_fd):
        def install():
            raise sandbox.SandboxError("hook failed")

        return install

    with pytest.raises(sandbox.SandboxError, match="hook failed"):
        sandbox.run(elves["clean"], seccomp=broken)
