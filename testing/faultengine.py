from __future__ import annotations

from dataclasses import replace
from typing import Tuple

from .engines import Engine
from .runresult import RunResult

CORRUPT_MASK = 0xFF
CORRUPT_OFFSET = -1


class FaultEngine(Engine):
    def __init__(
        self,
        inner: Engine,
        name: str = "fault",
        offset: int = CORRUPT_OFFSET,
        mask: int = CORRUPT_MASK,
    ) -> None:
        super().__init__(inner.timeout_s)
        self.inner = inner
        self.name = name
        self.offset = offset
        self.mask = mask

    def wrapper(self) -> Tuple[str, ...]:
        return self.inner.wrapper()

    def run(self, elf_path) -> RunResult:
        result = self.inner.run(elf_path)
        if not result.stdout:
            return result
        data = bytearray(result.stdout)
        index = self.offset % len(data)
        data[index] ^= self.mask
        return replace(result, stdout=bytes(data))
