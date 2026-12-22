from __future__ import annotations

import os
import shutil
import subprocess
from typing import Optional

from .errors import AssembleError


def _tool(preferred, fallback) -> str:
    found = shutil.which(preferred) or shutil.which(fallback)
    if found is None:
        raise AssembleError("toolchain", preferred + " / " + fallback + " not found on PATH")
    return found


def assemble_link(asm: str, workdir: str, name: str = "unit") -> str:
    os.makedirs(workdir, exist_ok=True)
    src = os.path.join(workdir, name + ".s")
    obj = os.path.join(workdir, name + ".o")
    elf = os.path.join(workdir, name)
    with open(src, "w") as handle:
        handle.write(asm)
    asm_tool = _tool("aarch64-linux-gnu-as", "as")
    ld_tool = _tool("aarch64-linux-gnu-ld", "ld")
    assembled = subprocess.run(
        [asm_tool, "--fatal-warnings", "-o", obj, src], capture_output=True, text=True, env={"PATH": os.environ.get("PATH", "")}
    )
    if assembled.returncode != 0:
        raise AssembleError("as", assembled.stderr.strip())
    linked = subprocess.run(
        [ld_tool, "-static", "-o", elf, obj], capture_output=True, text=True, env={"PATH": os.environ.get("PATH", "")}
    )
    if linked.returncode != 0:
        raise AssembleError("ld", linked.stderr.strip())
    return elf
