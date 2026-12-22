import ctypes
import gc
import os
import platform
import resource
import select
import signal
import struct
import time
from typing import Callable, Mapping, Optional, Sequence

from .runresult import RunResult

DEFAULT_TIMEOUT_S = 5.0
MAX_STDOUT_BYTES = 64 * 1024 * 1024

_ADDR_NO_RANDOMIZE = 0x0040000
_PERSONA_QUERY = 0xFFFFFFFF
_PR_SET_SECCOMP = 22
_PR_SET_NO_NEW_PRIVS = 38
_SECCOMP_MODE_FILTER = 2
_AUDIT_ARCH_AARCH64 = 0xC00000B7
_NR_WRITE = 64
_NR_EXIT = 93
_NR_EXIT_GROUP = 94
_NR_EXECVE = 221
_LD = 0x20
_JEQ = 0x15
_RET = 0x06
_ALLOW = 0x7FFF0000
_KILL = 0x80000000
_EM_AARCH64 = 183


class SandboxError(RuntimeError):
    pass


class _SockFilter(ctypes.Structure):
    _fields_ = [
        ("code", ctypes.c_uint16),
        ("jt", ctypes.c_uint8),
        ("jf", ctypes.c_uint8),
        ("k", ctypes.c_uint32),
    ]


class _SockFprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_uint16), ("filter", ctypes.POINTER(_SockFilter))]


SeccompHook = Callable[[ctypes.CDLL, int, int], Callable[[], None]]


def strict_allowlist(libc: ctypes.CDLL, exec_path_addr: int, error_fd: int) -> Callable[[], None]:
    if platform.machine() != "aarch64":
        raise SandboxError("seccomp allowlist requires an aarch64 host")
    low = exec_path_addr & 0xFFFFFFFF
    high = exec_path_addr >> 32
    rows = [
        (_LD, 0, 0, 4),
        (_JEQ, 1, 0, _AUDIT_ARCH_AARCH64),
        (_RET, 0, 0, _KILL),
        (_LD, 0, 0, 0),
        (_JEQ, 0, 1, _NR_EXIT),
        (_RET, 0, 0, _ALLOW),
        (_JEQ, 0, 1, _NR_EXIT_GROUP),
        (_RET, 0, 0, _ALLOW),
        (_JEQ, 0, 5, _NR_WRITE),
        (_LD, 0, 0, 16),
        (_JEQ, 1, 0, 1),
        (_JEQ, 0, 1, error_fd),
        (_RET, 0, 0, _ALLOW),
        (_RET, 0, 0, _KILL),
        (_JEQ, 0, 5, _NR_EXECVE),
        (_LD, 0, 0, 16),
        (_JEQ, 0, 3, low),
        (_LD, 0, 0, 20),
        (_JEQ, 0, 1, high),
        (_RET, 0, 0, _ALLOW),
        (_RET, 0, 0, _KILL),
    ]
    filters = (_SockFilter * len(rows))(*[_SockFilter(*row) for row in rows])
    program = _SockFprog(len(rows), filters)
    program_addr = ctypes.addressof(program)

    def install(_keep=(filters, program)) -> None:
        if libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
            raise SandboxError("PR_SET_NO_NEW_PRIVS failed")
        if libc.prctl(_PR_SET_SECCOMP, _SECCOMP_MODE_FILTER, program_addr, 0, 0) != 0:
            raise SandboxError("PR_SET_SECCOMP failed")

    return install


def _load_libc() -> ctypes.CDLL:
    libc = ctypes.CDLL(None, use_errno=True)
    libc.personality.argtypes = [ctypes.c_ulong]
    libc.prctl.argtypes = [ctypes.c_int] + [ctypes.c_ulong] * 4
    libc.execve.argtypes = [ctypes.c_void_p] * 3
    return libc


def _check_elf(path: str) -> None:
    try:
        with open(path, "rb") as handle:
            header = handle.read(20)
    except OSError as error:
        raise SandboxError(f"cannot read {path}: {error}") from error
    if len(header) < 20 or header[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<H", header, 18)[0] != _EM_AARCH64:
        raise SandboxError(f"not a little-endian aarch64 ELF: {path}")
    if not os.access(path, os.X_OK):
        raise SandboxError(f"not executable: {path}")


def _c_array(items: Sequence[bytes]):
    return (ctypes.c_char_p * (len(items) + 1))(*items, None)


def _exec_child(libc, exec_args, install, stdin_fd, stdout_fd, error_fd) -> None:
    try:
        gc.disable()
        os.setsid()
        os.dup2(stdin_fd, 0)
        os.dup2(stdout_fd, 1)
        os.dup2(stdin_fd, 2)
        os.closerange(3, error_fd)
        os.closerange(error_fd + 1, os.sysconf("SC_OPEN_MAX"))
        for number in signal.valid_signals():
            if number not in (signal.SIGKILL, signal.SIGSTOP):
                try:
                    signal.signal(number, signal.SIG_DFL)
                except (OSError, ValueError):
                    pass
        signal.pthread_sigmask(signal.SIG_SETMASK, [])
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        persona = libc.personality(_PERSONA_QUERY)
        if persona == -1 or libc.personality(persona | _ADDR_NO_RANDOMIZE) == -1:
            raise SandboxError(
                "cannot disable ASLR; run the container with --security-opt seccomp=unconfined "
                "or a profile allowing personality(ADDR_NO_RANDOMIZE)"
            )
        if install is not None:
            install()
        libc.execve(*exec_args)
        raise SandboxError(f"execve failed: {os.strerror(ctypes.get_errno())}")
    except BaseException as error:
        os.write(error_fd, str(error).encode() or b"child setup failed")
    finally:
        os._exit(127)


def _kill(pid: int) -> None:
    for send in (os.killpg, os.kill):
        try:
            send(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _supervise(pid: int, stdout_fd: int, deadline_ns: int):
    output = bytearray()
    killed = False
    status = None

    def drain() -> bool:
        try:
            chunk = os.read(stdout_fd, 65536)
        except BlockingIOError:
            return False
        output.extend(chunk[: MAX_STDOUT_BYTES - len(output)])
        return bool(chunk)

    pidfd = None
    try:
        os.set_blocking(stdout_fd, False)
        pidfd = os.pidfd_open(pid)
        poller = select.poll()
        poller.register(stdout_fd, select.POLLIN)
        poller.register(pidfd, select.POLLIN)
        while True:
            remaining_ns = deadline_ns - time.monotonic_ns()
            if remaining_ns <= 0:
                killed = True
                break
            ready = dict(poller.poll(remaining_ns / 1_000_000))
            if pidfd in ready:
                break
            if stdout_fd in ready and not drain():
                poller.unregister(stdout_fd)
        if killed:
            _kill(pid)
        status = os.waitpid(pid, 0)[1]
        ended_ns = time.monotonic_ns()
        while len(output) < MAX_STDOUT_BYTES and drain():
            pass
    finally:
        if status is None:
            _kill(pid)
            os.waitpid(pid, 0)
        if pidfd is not None:
            os.close(pidfd)
    return bytes(output), status, killed, ended_ns


def result_from_status(stdout: bytes, status: int, killed: bool, wall_ns: int) -> RunResult:
    if os.WIFSIGNALED(status):
        number = os.WTERMSIG(status)
        return RunResult(stdout, -number, number, killed and number == signal.SIGKILL, wall_ns)
    return RunResult(stdout, os.WEXITSTATUS(status), None, False, wall_ns)


def run(
    elf_path,
    *,
    wrapper: Sequence[str] = (),
    env: Optional[Mapping[str, str]] = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    seccomp: Optional[SeccompHook] = strict_allowlist,
) -> RunResult:
    path = os.path.abspath(os.fspath(elf_path))
    _check_elf(path)
    argv = [os.fsencode(part) for part in (*wrapper, path)]
    environment = [os.fsencode(f"{key}={value}") for key, value in (env or {}).items()]
    libc = _load_libc()
    program = ctypes.create_string_buffer(argv[0])
    argv_array = _c_array(argv)
    env_array = _c_array(environment)
    exec_args = (ctypes.addressof(program), ctypes.addressof(argv_array), ctypes.addressof(env_array))

    fds = []
    try:
        stdin_fd = os.open(os.devnull, os.O_RDWR)
        fds.append(stdin_fd)
        stdout_read, stdout_write = os.pipe()
        fds += [stdout_read, stdout_write]
        error_read, error_write = os.pipe()
        fds += [error_read, error_write]
        install = None if seccomp is None else seccomp(libc, exec_args[0], error_write)

        started_ns = time.monotonic_ns()
        pid = os.fork()
        if pid == 0:
            _exec_child(libc, exec_args, install, stdin_fd, stdout_write, error_write)
        for fd in (stdout_write, error_write):
            os.close(fd)
            fds.remove(fd)

        stdout, status, killed, ended_ns = _supervise(pid, stdout_read, started_ns + int(timeout_s * 1e9))
        os.set_blocking(error_read, False)
        try:
            failure = os.read(error_read, 4096)
        except BlockingIOError:
            failure = b""
        if failure:
            raise SandboxError(failure.decode(errors="replace"))
        return result_from_status(stdout, status, killed, ended_ns - started_ns)
    finally:
        for fd in fds:
            os.close(fd)
