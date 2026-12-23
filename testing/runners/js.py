import os
import re
import shutil
import tempfile
from pathlib import Path

from testing.runners.registry import WORK_ROOT, SandboxedRunner, accepts_flags

HEAP_LIMIT = "--max-old-space-size=512"
JIT_FLAGS = ("--allow-natives-syntax", "--always-turbofan")
QUICKJS_NAMES = ("qjs", "quickjs")
QUICKJS_MEMORY = ("--memory-limit", "512M")
QUICKJS_MODES = {"default": (), "lowmem": ("--memory-limit", "64M"),
                 "smallstack": ("--stack-size", "256k")}
NODE_MODES = ("default", "jit", "interp")
COMPILED = "__seqfuzz_compiled__"
LEADING_DIRECTIVE = re.compile(
    r"^(?:\s|//[^\n]*\n|/\*.*?\*/)*(?:'use strict'|\"use strict\")[ \t]*;?", re.DOTALL)
MODULE_SOURCE = re.compile(
    r"^(?:\s|//[^\n]*\n|/\*.*?\*/)*(?:import|export)\b(?!\s*[(.])", re.DOTALL)


def is_quickjs(binary):
    name = os.path.basename(binary).lower()
    return any(part in name for part in QUICKJS_NAMES)


def compile_only(source):
    stop = f"throw '{COMPILED}';"
    directive = LEADING_DIRECTIVE.match(source)
    if directive:
        return f'"use strict";{stop}{source[directive.end():]}'
    return stop + source


class JsRunner(SandboxedRunner):
    language = "js"
    extension = "js"
    binary_env_var = "SEQFUZZ_JS"
    default_binary = "node"
    flags_env_var = "SEQFUZZ_JS_FLAGS"
    default_mode = "default"
    mode_names = NODE_MODES
    benign_aborts = ("JavaScript heap out of memory", "Reached heap limit",
                     "Ineffective mark-compacts near heap limit",
                     "Allocation failed - process out of memory",
                     "Fatal process out of memory", "Fatal JavaScript out of memory",
                     "Fatal JavaScript invalid size error", "Maximum call stack size exceeded",
                     "AddressSanitizer failed to allocate",
                     "AddressSanitizer: hard rss limit exhausted")

    @classmethod
    def modes(cls):
        binary = cls.configured_binary()
        if not is_quickjs(binary):
            return NODE_MODES
        return tuple(mode for mode, flags in QUICKJS_MODES.items()
                     if not flags or accepts_flags(binary, flags))

    @property
    def engine(self):
        return "quickjs" if is_quickjs(self.binary()) else "node"

    def mode_flags(self):
        if self.engine == "quickjs":
            if self.mode == "lowmem":
                return self.accepted(*QUICKJS_MODES[self.mode])
            return [*self.accepted(*QUICKJS_MEMORY), *self.accepted(*QUICKJS_MODES[self.mode])]
        heap = self.accepted(HEAP_LIMIT)
        if self.mode == "jit":
            return heap + [flag for name in JIT_FLAGS for flag in self.accepted(name)]
        if self.mode == "interp":
            return heap + self.accepted("--jitless")
        return heap

    def command(self, path):
        return [self.binary(), *self.mode_flags(), *self.extra_flags(), os.path.abspath(path)]

    def syntax_check(self, path):
        if self.engine == "quickjs":
            return self.quickjs_syntax_check(path)
        command = [self.binary(), *self.extra_flags(), "--check", os.path.abspath(path)]
        return self.execute(command, 30).status == "ok"

    def parser_binary(self):
        binary = self.binary()
        plain = binary.removesuffix("-asan")
        return plain if shutil.which(plain) else binary

    def quickjs_syntax_check(self, path):
        source = Path(path).read_text(encoding="utf-8", errors="surrogateescape")
        module = str(path).endswith(".mjs") or MODULE_SOURCE.match(source)
        root = Path(os.environ.get("SEQFUZZ_WORK_DIR") or WORK_ROOT).resolve()
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="js-parse-", dir=root) as directory:
            candidate = Path(directory) / "candidate.js"
            candidate.write_text(compile_only(source), encoding="utf-8",
                                 errors="surrogateescape")
            command = [self.parser_binary(), "-m" if module else "--script", str(candidate)]
            result = self.execute(command, 30)
        return result.signal is None and COMPILED in result.stderr_tail + result.stdout_tail
