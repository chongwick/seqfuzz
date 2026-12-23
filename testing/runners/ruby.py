import os

from testing.runners.registry import SandboxedRunner, succeeds

JIT_FLAGS = ("--yjit", "--yjit-call-threshold=1")
JIT_PROBE = "exit(defined?(RubyVM::YJIT.enabled?) && RubyVM::YJIT.enabled? ? 0 : 1)"


class RubyRunner(SandboxedRunner):
    language = "ruby"
    extension = "rb"
    binary_env_var = "SEQFUZZ_RUBY"
    default_binary = "ruby"
    flags_env_var = "SEQFUZZ_RUBY_FLAGS"
    default_mode = "interp"
    mode_names = ("interp", "jit")
    diagnostic_asan_options = "allow_user_segv_handler=0"
    benign_aborts = ("stack level too deep", "failed to allocate memory", "NoMemoryError",
                     "AddressSanitizer failed to allocate",
                     "AddressSanitizer: hard rss limit exhausted")

    @classmethod
    def modes(cls):
        if succeeds((cls.configured_binary(), *JIT_FLAGS, "-e", JIT_PROBE)):
            return cls.mode_names
        return (cls.default_mode,)

    def mode_flags(self):
        if self.mode == "jit":
            return self.accepted(*JIT_FLAGS)
        return self.accepted("--disable-yjit")

    def command(self, path):
        return [self.binary(), *self.mode_flags(), *self.extra_flags(), os.path.abspath(path)]

    def syntax_check(self, path):
        command = [self.binary(), *self.extra_flags(), "-c", os.path.abspath(path)]
        return self.execute(command, 30).status == "ok"
