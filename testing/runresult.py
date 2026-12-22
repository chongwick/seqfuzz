from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class RunResult:
    stdout: bytes
    exit_code: int
    term_signal: Optional[int]
    timed_out: bool
    wall_ns: int
