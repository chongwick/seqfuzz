import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from testing import triage
from testing.runners.base import RunResult
from testing.runners.js import is_quickjs
from testing.runners.registry import (EXTENSIONS, LANGUAGES, WORK_ROOT, ConfigurationError,
                                      all_runners, get_runner)
from testing.triage import classify, confirm, save_finding, source_shape

ROOT = Path(__file__).resolve().parents[2]
NATIVE_BINARIES = {"SEQFUZZ_PHP": "php", "SEQFUZZ_JS": "node", "SEQFUZZ_RUBY": "ruby"}
CONFIGURED_JS = os.environ.get("SEQFUZZ_JS")
CASES = [("php", "interp"), ("php", "jit"), ("js", "default"), ("js", "jit"), ("js", "interp"),
         ("ruby", "interp"), ("ruby", "jit")]
IDS = [f"{language}-{mode}" for language, mode in CASES]


@pytest.fixture(autouse=True)
def native_interpreters(monkeypatch):
    for variable, binary in NATIVE_BINARIES.items():
        monkeypatch.setenv(variable, binary)

HELLO = {
    "php": "<?php echo 'hello', PHP_EOL;",
    "js": "console.log('hello')",
    "ruby": "puts 'hello'",
}
UNCAUGHT = {
    "php": "<?php throw new RuntimeException('Assertion failed: segmentation');",
    "js": "throw new Error('Assertion failed: segmentation')",
    "ruby": "raise 'Assertion failed: segmentation'",
}
LOOP = {
    "php": "<?php while (true) {}",
    "js": "for (;;) {}",
    "ruby": "loop {}",
}
SEGFAULT = {
    "php": "<?php posix_kill(posix_getpid(), 11); sleep(1);",
    "js": "process.kill(process.pid, 'SIGSEGV'); setTimeout(() => {}, 1000)",
    "ruby": "def f\n  Process.kill('SEGV', Process.pid)\n  sleep 1\nend\nf",
}
SPAWN = {
    "php": "<?php $p = proc_open(['sleep', '60'], [], $pipes);"
           " echo proc_get_status($p)['pid'], PHP_EOL;",
    "js": "const c = require('child_process').spawn('sleep', ['60'], {stdio: 'ignore'});"
          " console.log(c.pid); c.unref()",
    "ruby": "puts Process.spawn('sleep', '60'); STDOUT.flush",
}
RECURSION = {
    "php": "<?php function f($n) { return f($n + 1) + 1; } f(0);",
    "js": "function f(n) { return f(n + 1) + 1 } f(0)",
    "ruby": "def f(n) = f(n + 1) + 1\nf(0)",
}
MEMORY = {
    "php": "<?php $a = []; while (true) { $a[] = str_repeat('x', 1 << 20); }",
    "js": "const a = []; for (;;) a.push(new Array(1e5).fill(1.5))",
    "ruby": "a = 'x' * (1 << 50)",
}
VALID = {
    "php": "<?php function f($a) { return $a + 1; }",
    "js": "function f(a) { return a + 1 }",
    "ruby": "def f(a)\n  a + 1\nend",
}
INVALID = {
    "php": "<?php function f( { ",
    "js": "function f( { ",
    "ruby": "def f(\n end end",
}
WRITER = {
    "php": "<?php file_put_contents('seqfuzz_litter.txt', 'x'); mkdir('d'); chmod('d', 0);"
           " echo getcwd();",
    "js": "const fs = require('fs'); fs.writeFileSync('seqfuzz_litter.txt', 'x');"
          " fs.mkdirSync('d'); "
          "fs.chmodSync('d', 0); console.log(process.cwd())",
    "ruby": "File.write('seqfuzz_litter.txt', 'x'); Dir.mkdir('d'); File.chmod(0, 'd'); print Dir.pwd",
}

ASAN = """=================================================================
==4211==ERROR: AddressSanitizer: heap-use-after-free on address 0x60300000eff0 at pc 0x55d5a1b2c3d4 bp 0x7ffc11112222 sp 0x7ffc11112210
READ of size 8 at 0x60300000eff0 thread T0
    #0 0x55d5a1b2c3d3 in __asan_memcpy (/opt/php/bin/php+0x1a2b3c)
    #1 0x55d5a1b2c4aa in zend_gc_collect_cycles /src/php/Zend/zend_gc.c:1523:12
    #2 0x55d5a1b2c5bb in zend_objects_store_del /src/php/Zend/zend_objects_API.c:193:5
    #3 0x55d5a1b2c6cc in zend_array_destroy (/opt/php/bin/php+0x2b3c4d)
    #4 0x55d5a1b2c7dd in execute_ex /src/php/Zend/zend_vm_execute.h:57000

0x60300000eff0 is located 0 bytes inside of 32-byte region [0x60300000eff0,0x60300000f010)
freed by thread T0 here:
    #0 0x55d5a1b2c8ee in free (/opt/php/bin/php+0x3c4d5e)
    #1 0x55d5a1b2c9ff in _efree /src/php/Zend/zend_alloc.c:2556

SUMMARY: AddressSanitizer: heap-use-after-free
==4211==ABORTING
"""
UBSAN = """/src/php/Zend/zend_operators.c:1204:16: runtime error: signed integer overflow: 9223372036854775807 + 1 cannot be represented in type 'long'
    #0 0x55aa11 in add_function /src/php/Zend/zend_operators.c:1204:16
    #1 0x55aa22 in ZEND_ADD_SPEC_HANDLER /src/php/Zend/zend_vm_execute.h:9001:3
    #2 0x55aa33 in execute_ex /src/php/Zend/zend_vm_execute.h:57000:7
    #3 0x55aa44 in zend_execute /src/php/Zend/zend_vm_execute.h:61000:2
"""
RUBY_BUG = """/work/testing/data/work/ruby-a1b2c3/test.rb:2: [BUG] Segmentation fault at 0x000003e800000009
ruby 3.4.13 (2026-11-19 revision 48857d6f2e) +PRISM [aarch64-linux]

-- Control frame information -----------------------------------------------
c:0001 p:0000 s:0003 E:001990 DUMMY  [FINISH]

-- C level backtrace information -------------------------------------------
/usr/local/lib/libruby.so.3.4(rb_vm_bugreport) /usr/src/ruby/vm_dump.c:1162
/usr/local/lib/libruby.so.3.4(sigsegv+0x58) [0xffff8ab5b828] /usr/src/ruby/signal.c:935
linux-vdso.so.1(__kernel_rt_sigreturn+0x0) [0xffff8afbf7e8]
[0xffff8a58ab0c]
/usr/local/lib/libruby.so.3.4(rb_ary_push+0x218) [0xffff8ab5cb08] /usr/src/ruby/array.c:1400
/usr/local/lib/libruby.so.3.4(vm_exec_core) /usr/src/ruby/insns.def:901
/usr/local/lib/libruby.so.3.4(rb_vm_exec+0x154) [0xffff8ac00c24] /usr/src/ruby/vm.c:2620
"""
V8 = """

#
# Fatal error in ../../deps/v8/src/objects/objects.cc, line 1843
# Check failed: IsJSObject(*receiver) (0x1234abcd00 vs. 42).
#
#
#
#FailureMessage Object: 0x7ffd1234abcd
----- Native stack trace -----

 1: 0xb7a940 node::DumpNativeBacktrace(_IO_FILE*) [node]
 2: 0x1d2e3f4 V8_Fatal(char const*, ...) [node]
 3: 0x13ddfec  [node]
 4: 0x14aa111 v8::internal::Object::SetProperty(v8::internal::LookupIterator*, int) [node]
 5: 0x15bb222 v8::internal::Runtime_SetKeyedProperty(int, unsigned long*, v8::internal::Isolate*) [node]
"""
HEAP = """zend_mm_heap corrupted
"""
CANNED = {
    "asan": ("php", "sanitizer", ASAN, "sanitizer"),
    "ubsan": ("php", "sanitizer", UBSAN, "sanitizer"),
    "ruby": ("ruby", "crash", RUBY_BUG, "crash"),
    "v8": ("js", "crash", V8, "assertion"),
    "heap": ("php", "crash", HEAP, "internal_error"),
}
SHIFTS = (
    ("4211", "977"), ("0x55d5", "0x7f01"), ("0x55aa", "0x66bb"), ("eff0", "aab0"),
    ("0xffff8", "0xfffe1"), ("0x000003e800000009", "0x0000000000000010"),
    ("a1b2c3/test.rb:2", "zz9911/other.rb:418"), (":1523:12", ":1609:3"), (":193:5", ":201:9"),
    (":1204:16", ":1311:2"), (":1400", ":1477"), ("line 1843", "line 1901"), ("0x1a2b3c", "0x9f"),
    ("0x7ffd1234abcd", "0x7ffe00001111"), ("0x1234abcd00 vs. 42", "0x99887766 vs. 7"),
    ("0xb7a940", "0xc00000"), ("0x14aa111", "0x24aa999"),
)


def write(tmp_path, language, source, name="case"):
    path = tmp_path / f"{name}.{EXTENSIONS[language]}"
    path.write_text(source)
    return str(path)


def result(status, stderr, name="SIGABRT"):
    return RunResult(status, None, name, "", stderr, 0.1)


def alive(pid):
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return False
    return state not in ("Z", "X")


def processes_mentioning(text):
    found = []
    for entry in Path("/proc").glob("[0-9]*"):
        try:
            command = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if text.encode() in command and alive(entry.name):
            found.append(int(entry.name))
    return found


def settle(predicate):
    deadline = time.monotonic() + 2
    while not predicate() and time.monotonic() < deadline:
        time.sleep(0.05)
    return predicate()


@pytest.mark.parametrize("language,mode", CASES, ids=IDS)
def test_hello(tmp_path, language, mode):
    outcome = get_runner(language, mode).run(write(tmp_path, language, HELLO[language]))
    assert outcome.status == "ok", outcome
    assert outcome.stdout_tail.strip() == "hello"
    assert classify(outcome, language) is None


@pytest.mark.parametrize("language,mode", CASES, ids=IDS)
def test_uncaught_exception_is_ordinary(tmp_path, language, mode):
    outcome = get_runner(language, mode).run(write(tmp_path, language, UNCAUGHT[language]))
    assert outcome.status == "error", outcome
    assert classify(outcome, language) is None


@pytest.mark.parametrize("language,mode", CASES, ids=IDS)
def test_timeout_leaves_no_process(tmp_path, language, mode):
    path = write(tmp_path, language, LOOP[language])
    started = time.monotonic()
    outcome = get_runner(language, mode).run(path, timeout=2)
    assert time.monotonic() - started < 4
    assert outcome.status == "timeout", outcome
    assert classify(outcome, language) is None
    assert settle(lambda: not processes_mentioning(path))


@pytest.mark.parametrize("language,mode", CASES, ids=IDS)
def test_segfault_is_a_stable_finding(tmp_path, language, mode):
    runner = get_runner(language, mode)
    if language == "php":
        probe = write(tmp_path, language, "<?php exit(function_exists('posix_kill') ? 0 : 1);",
                      "probe")
        if runner.run(probe).status != "ok":
            pytest.skip("posix extension not available in this PHP")
    first = runner.run(write(tmp_path, language, SEGFAULT[language], "first"))
    second = runner.run(write(tmp_path, language, SEGFAULT[language], "second"))
    findings = [classify(first, language), classify(second, language)]
    assert first.status == "crash", first
    assert all(findings), first.stderr_tail[:2000]
    assert findings[0].kind == "crash"
    assert findings[0].signature == findings[1].signature


@pytest.mark.parametrize("language,mode", CASES, ids=IDS)
def test_grandchild_is_killed(tmp_path, language, mode):
    outcome = get_runner(language, mode).run(write(tmp_path, language, SPAWN[language]), 10)
    assert outcome.status == "ok", outcome
    pid = int(outcome.stdout_tail.split()[0])
    assert settle(lambda: not alive(pid))


@pytest.mark.parametrize("source", [RECURSION, MEMORY], ids=["recursion", "memory"])
@pytest.mark.parametrize("language,mode", CASES, ids=IDS)
def test_resource_exhaustion_is_not_a_finding(tmp_path, language, mode, source):
    outcome = get_runner(language, mode).run(write(tmp_path, language, source[language]), 60)
    assert outcome.status == "error", (outcome.status, outcome.stderr_tail[-2000:])
    assert classify(outcome, language) is None


@pytest.mark.parametrize("language", LANGUAGES)
def test_syntax_check(tmp_path, language):
    runner = get_runner(language)
    assert runner.syntax_check(write(tmp_path, language, VALID[language], "valid"))
    assert not runner.syntax_check(write(tmp_path, language, INVALID[language], "invalid"))


@pytest.mark.parametrize("language,mode", CASES, ids=IDS)
def test_work_directory_is_fresh_and_removed(tmp_path, language, mode):
    outcome = get_runner(language, mode).run(write(tmp_path, language, WRITER[language]))
    assert outcome.status == "ok", outcome
    used = Path(outcome.stdout_tail.strip())
    assert used.parent == WORK_ROOT
    assert not used.exists()
    assert not (ROOT / "seqfuzz_litter.txt").exists()


def test_environment_is_minimal(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET_TOKEN", "hunter2")
    source = "console.log(JSON.stringify(process.env))"
    outcome = get_runner("js").run(write(tmp_path, "js", source))
    environment = json.loads(outcome.stdout_tail)
    assert "SECRET_TOKEN" not in environment
    assert "detect_leaks=0" in environment["ASAN_OPTIONS"]
    assert "halt_on_error=1" in environment["UBSAN_OPTIONS"]


def test_extra_flags_and_relative_binary(tmp_path, monkeypatch):
    monkeypatch.setenv("SEQFUZZ_PHP_FLAGS", "-d precision=3")
    monkeypatch.setenv("SEQFUZZ_PHP", os.path.relpath("/usr/bin/php"))
    outcome = get_runner("php").run(write(tmp_path, "php", "<?php echo ini_get('precision');"))
    assert (outcome.status, outcome.stdout_tail) == ("ok", "3")


def test_php_jit_mode_is_active(tmp_path):
    source = "<?php echo opcache_get_status()['jit']['on'] ? 'on' : 'off';"
    outcome = get_runner("php", "jit").run(write(tmp_path, "php", source))
    assert outcome.stdout_tail == "on", outcome


def test_registry_rejects_unknown_names():
    with pytest.raises(ValueError):
        get_runner("perl")
    with pytest.raises(ValueError):
        get_runner("php", "turbo")
    assert [r.mode for r in all_runners() if r.language == "js"] == ["default", "jit", "interp"]


@pytest.mark.parametrize("case", CANNED)
def test_canned_reports(case):
    language, status, text, kind = CANNED[case]
    shifted = text
    for before, after in SHIFTS:
        shifted = shifted.replace(before, after)
    first = classify(result(status, text), language)
    second = classify(result(status, shifted), language)
    assert first.kind == kind
    assert first.signature == second.signature
    assert "\n" not in first.summary


def test_canned_signature_frames():
    asan = classify(result("sanitizer", ASAN), "php").signature
    assert asan == ("php:asan:heap-use-after-free:"
                    "zend_gc_collect_cycles|zend_objects_store_del|zend_array_destroy")
    ruby = classify(result("crash", RUBY_BUG), "ruby").signature
    assert ruby.endswith(":rb_ary_push|vm_exec_core|rb_vm_exec")
    v8 = classify(result("crash", V8), "js").signature
    assert "v8::internal::Object::SetProperty|v8::internal::Runtime_SetKeyedProperty" in v8


@pytest.mark.parametrize("language,stderr,kind", [
    ("php", "php: /src/Zend/zend.c:12: foo: Assertion `x > 0' failed.\n", "assertion"),
    ("ruby", "thread '<unnamed>' panicked at yjit/src/core.rs:10:5:\nbad block\n",
     "internal_error"),
    ("ruby", "t.rb:1: [BUG] object allocation during garbage collection phase\n",
     "internal_error"),
    ("js", "FATAL ERROR: v8::ToLocalChecked Empty MaybeLocal\n", "internal_error"),
    ("js", "#\n# Fatal error in , line 0\n# unreachable code\n#\n", "internal_error"),
])
def test_other_fatal_patterns(language, stderr, kind):
    assert classify(result("crash", stderr), language).kind == kind


@pytest.mark.parametrize("language,status,stderr", [
    ("js", "crash", "#\n# Fatal error in , line 0\n# Fatal JavaScript invalid size error 1\n#\n"),
    ("js", "crash", "FATAL ERROR: Reached heap limit Allocation failed\n"),
    ("php", "sanitizer", "==1==ERROR: AddressSanitizer: stack-overflow on address 0x1\n"),
    ("php", "sanitizer", "==1==ERROR: LeakSanitizer: detected memory leaks\n"),
    ("php", "error", "PHP Fatal error:  Uncaught Error: Assertion failed in x.php:1\n"),
    ("js", "timeout", ""),
])
def test_uninteresting_outcomes(language, status, stderr):
    assert classify(result(status, stderr), language) is None


def test_bare_signal_signature():
    first = classify(result("crash", "pid 12 at 0xdeadbeef\n", "SIGSEGV"), "php")
    second = classify(result("crash", "pid 99 at 0xfeedface\n", "SIGSEGV"), "php")
    assert first.signature.startswith("php:SIGSEGV:")
    assert first.signature == second.signature


def test_save_finding_layout_dedup_and_smallest(tmp_path):
    outcome = result("sanitizer", ASAN)
    found = classify(outcome, "php")
    root = tmp_path / "crashes"

    def save(source, name, tree):
        return Path(save_finding(found, outcome, "php", "jit", write(tmp_path, "php", source, name),
                                 tree, [name], root=str(root)))

    directory = save("<?php echo 'medium';", "medium", {"id": 1})
    assert directory.parent == root / "php"
    assert sorted(p.name for p in directory.iterdir()) == [
        "finding.json", "lineage.json", "program.json", "reproducers", "stderr.txt", "test.php"]
    assert (directory / "stderr.txt").read_text() == ASAN
    assert save("<?php echo 'much much longer';", "long", {"id": 2}) == directory
    assert (directory / "test.php").read_text() == "<?php echo 'medium';"
    assert json.loads((directory / "program.json").read_text()) == {"id": 1}
    assert save("<?php 1;", "small", {"id": 3}) == directory
    assert (directory / "test.php").read_text() == "<?php 1;"
    assert json.loads((directory / "lineage.json").read_text()) == ["small"]
    record = json.loads((directory / "finding.json").read_text())
    assert (record["count"], record["kind"], record["mode"]) == (3, "sanitizer", "jit")
    assert len(list((root / "php").glob("*/finding.json"))) == 1


def test_command_line(tmp_path):
    path = write(tmp_path, "js", SEGFAULT["js"])
    done = subprocess.run([sys.executable, "-m", "testing.runners.registry", "js", path,
                           "--mode", "interp", "--timeout", "10"],
                          cwd=ROOT, capture_output=True, text=True, check=True)
    report = json.loads(done.stdout)
    assert report["result"]["status"] == "crash"
    assert report["finding"]["signature"].startswith("js:SIGSEGV:")


RECURSIVE_SEGFAULT = {
    "destructor": "<?php class A { public function __destruct() { new A; } } new A;",
    "callback": "<?php function f($n) { return array_map('f', [$n + 1]); } f(0);",
}
KILL_IN = "<?php function {name}() {{ posix_kill(posix_getpid(), 11); sleep(1); }} {name}();"


def confirmed(tmp_path, language, source, name="case", attempts=2):
    runner = get_runner(language)
    path = write(tmp_path, language, source, name)
    outcome = runner.run(path, 20)
    found = classify(outcome, language)
    assert found is not None, outcome
    return outcome, found, confirm(found, runner, path, 20, attempts)


@pytest.mark.parametrize("name", RECURSIVE_SEGFAULT)
def test_stack_exhaustion_is_not_reported(tmp_path, name):
    outcome, found, result_ = confirmed(tmp_path, "php", RECURSIVE_SEGFAULT[name])
    assert (outcome.status, outcome.signal, outcome.stderr_tail) == ("crash", "SIGSEGV", "")
    assert found.bare
    assert result_ is None


def test_exhaustion_of_the_big_stack_is_not_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(triage, "BIG_STACK", 16 * 1024 * 1024)
    assert confirmed(tmp_path, "php", RECURSIVE_SEGFAULT["destructor"])[2] is None


@pytest.mark.parametrize("language", LANGUAGES)
def test_real_segfault_survives_confirmation(tmp_path, language):
    _, found, result_ = confirmed(tmp_path, language, SEGFAULT[language])
    assert result_.reproduced == "2 of 2"
    assert result_.survived_big_stack is True
    assert result_.kind == "crash"
    if found.bare:
        assert result_.signature.startswith(f"{language}:SIGSEGV:native:")
        assert result_.backtrace
    else:
        assert result_.signature == found.signature


def test_native_backtraces_separate_silent_crashes(tmp_path):
    kill = confirmed(tmp_path, "php", KILL_IN.format(name="one"), "one")[2]
    again = confirmed(tmp_path, "php", KILL_IN.format(name="two"), "two")[2]
    assert kill.signature == again.signature
    assert "execute_ex" in kill.signature
    in_destructor = ("<?php class A { function __destruct() {"
                     " posix_kill(posix_getpid(), 11); sleep(1); } } new A;")
    other = confirmed(tmp_path, "php", in_destructor, "three")[2]
    assert other.signature != kill.signature


def test_source_shape_fallback_without_core(tmp_path, monkeypatch):
    monkeypatch.setattr(triage, "native_frames", lambda report: ())
    first = confirmed(tmp_path, "php", KILL_IN.format(name="one"), "one")[2]
    renamed = KILL_IN.format(name="one").replace("sleep(1)", "sleep(2)")
    second = confirmed(tmp_path, "php", renamed, "two")[2]
    other = confirmed(tmp_path, "php", "<?php $a = strlen('x'); posix_kill(posix_getpid(), 11);"
                                       " sleep(1);", "three")[2]
    assert ":shape:" in first.signature
    assert first.signature == second.signature != other.signature


def test_source_shape_ignores_names_and_literals():
    assert source_shape("$a = foo($b, 'x', 1);") == source_shape("$c = foo($d, \"yy\", 22);")
    assert source_shape("$a = foo($b);") != source_shape("$a = bar($b);")


def test_flaky_crash_is_kept_and_counted(tmp_path):
    marker = tmp_path / "once"
    source = (f"<?php if (!file_exists('{marker}')) {{ touch('{marker}');"
              " posix_kill(posix_getpid(), 11); sleep(1); }")
    _, _, result_ = confirmed(tmp_path, "php", source)
    assert result_ is not None
    assert result_.reproduced == "0 of 2"


def test_confirmation_records_reach_finding_json(tmp_path):
    path = write(tmp_path, "js", SEGFAULT["js"])
    runner = get_runner("js")
    outcome = runner.run(path)
    found = confirm(classify(outcome, "js"), runner, path)
    directory = Path(save_finding(found, outcome, "js", "default", path, {}, [],
                                  root=str(tmp_path / "crashes")))
    record = json.loads((directory / "finding.json").read_text())
    assert record["reproduced"] == "3 of 3"
    assert record["survived_big_stack"] is True
    assert record["backtrace"]


def test_up_to_five_distinct_reproducers_are_kept(tmp_path):
    outcome = result("sanitizer", ASAN)
    found = classify(outcome, "php")
    for index in (9, 8, 7, 6, 5, 4, 3, 3):
        path = write(tmp_path, "php", "<?php " + "1;" * index, f"v{index}")
        directory = Path(save_finding(found, outcome, "php", "interp", path, {}, [],
                                      root=str(tmp_path / "crashes")))
    kept = sorted(directory.glob("reproducers/*/test.php"))
    assert len(kept) == 5
    assert len({p.read_text() for p in kept}) == 5
    assert (directory / "test.php").read_text() == "<?php " + "1;" * 3
    record = json.loads((directory / "finding.json").read_text())
    assert (record["count"], record["distinct"]) == (8, 5)


def test_default_stack_is_pinned(tmp_path):
    source = "<?php echo trim(shell_exec('ulimit -s'));"
    outcome = get_runner("php").run(write(tmp_path, "php", source))
    assert outcome.stdout_tail == "8192"


@pytest.mark.parametrize("language", LANGUAGES)
def test_missing_interpreter_fails_at_construction(monkeypatch, language):
    variable = f"SEQFUZZ_{'JS' if language == 'js' else language.upper()}"
    monkeypatch.setenv(variable, "/nonexistent/interpreter")
    with pytest.raises(ConfigurationError, match=variable):
        get_runner(language)


def test_command_line_confirm_drops_stack_exhaustion(tmp_path):
    path = write(tmp_path, "php", RECURSIVE_SEGFAULT["destructor"])
    done = subprocess.run([sys.executable, "-m", "testing.runners.registry", "php", path,
                           "--confirm"], cwd=ROOT, capture_output=True, text=True, check=True)
    report = json.loads(done.stdout)
    assert (report["result"]["status"], report["finding"]) == ("crash", None)


def installed(name):
    return shutil.which(f"/opt/seqfuzz/bin/{name}") or shutil.which(name)


CONFIGURED_QJS = shutil.which(CONFIGURED_JS) \
    if CONFIGURED_JS and is_quickjs(CONFIGURED_JS) else None
QJS_ASAN = installed("qjs-asan")
QJS_BINARIES = [b for b in dict.fromkeys((CONFIGURED_QJS, installed("qjs"), QJS_ASAN))
                if b] or [None]


@pytest.fixture(params=QJS_BINARIES, ids=lambda b: os.path.basename(b) if b else "absent")
def quickjs(request, monkeypatch):
    if request.param is None:
        pytest.skip("no QuickJS binary (/opt/seqfuzz/bin/qjs, qjs on PATH or SEQFUZZ_JS)")
    monkeypatch.setenv("SEQFUZZ_JS", request.param)
    return request.param


def quickjs_modes():
    return [r.mode for r in all_runners() if r.language == "js"]


def test_quickjs_modes_are_enumerated(quickjs, tmp_path):
    modes = quickjs_modes()
    assert modes == ["default", "lowmem", "smallstack"]
    for mode in modes:
        runner = get_runner("js", mode)
        command = runner.command("x.js")
        assert runner.engine == "quickjs"
        assert "--std" not in command and "--max-old-space-size=512" not in command
        outcome = runner.run(write(tmp_path, "js", HELLO["js"]))
        assert (outcome.status, outcome.stdout_tail) == ("ok", "hello\n"), outcome
    with pytest.raises(ValueError):
        get_runner("js", "jit")


@pytest.mark.parametrize("source", [UNCAUGHT["js"], RECURSION["js"], MEMORY["js"]],
                         ids=["throw", "recursion", "memory"])
def test_quickjs_ordinary_errors(quickjs, tmp_path, source):
    for mode in quickjs_modes():
        outcome = get_runner("js", mode).run(write(tmp_path, "js", source), 60)
        assert outcome.status == "error", (mode, outcome.status, outcome.stderr_tail[-2000:])
        assert classify(outcome, "js") is None


def test_quickjs_timeout(quickjs, tmp_path):
    started = time.monotonic()
    outcome = get_runner("js").run(write(tmp_path, "js", LOOP["js"]), 2)
    assert outcome.status == "timeout" and time.monotonic() - started < 4


@pytest.mark.parametrize("source,valid", [
    ("function f(a) { return a + 1 }", True),
    ("'use strict';\nlet a = 1", True),
    ("import * as os from 'os';\nos.sleep(100000)", True),
    ("for (;;) {}", True),
    ("function f( { ", False),
    ("return 1", False),
    ("'use strict';\nwith ({}) {}", False),
    ("import * as os from 'os';\nfunction (", False),
])
def test_quickjs_syntax_check(quickjs, tmp_path, source, valid):
    assert get_runner("js").syntax_check(write(tmp_path, "js", source)) is valid


def test_quickjs_asan_report_is_a_sanitizer_finding(tmp_path, monkeypatch):
    if QJS_ASAN is None:
        pytest.skip("no qjs-asan binary")
    monkeypatch.setenv("SEQFUZZ_JS", QJS_ASAN)
    source = ("import * as os from 'os';\n"
              "os.exec(['/bin/sh', '-c', 'sleep 0.3; kill -SEGV $PPID']);\nos.sleep(1000);\n")
    runner = get_runner("js")
    outcome = runner.run(write(tmp_path, "js", source), 30)
    found = classify(outcome, "js")
    assert outcome.status == "sanitizer", outcome
    assert found.kind == "sanitizer"
    assert found.signature.startswith("js:asan:SEGV:") and "js_os_exec" in found.signature
    assert confirm(found, runner, write(tmp_path, "js", source), 30, 2).reproduced == "2 of 2"


def test_engine_follows_binary_name(tmp_path, monkeypatch):
    fake = tmp_path / "qjs-asan"
    fake.write_text("#!/bin/sh\nexit 0\n")
    fake.chmod(0o755)
    monkeypatch.setenv("SEQFUZZ_JS", str(fake))
    runner = get_runner("js")
    assert runner.engine == "quickjs"
    assert runner.command("x.js")[0] == str(fake)
    assert "--std" not in runner.command("x.js")
    monkeypatch.setenv("SEQFUZZ_JS", "node")
    assert get_runner("js").engine == "node"


def test_rss_limit_abort_is_not_a_finding():
    text = "==9==AddressSanitizer: hard rss limit exhausted (2048Mb vs 2100Mb)\n"
    for language in LANGUAGES:
        assert get_runner(language).is_benign("SIGABRT", text)


PHP_ASAN = installed("php-asan")
RUBY_ASAN = installed("ruby-asan")
ASAN_BUILDS = {"php": ("SEQFUZZ_PHP", PHP_ASAN), "ruby": ("SEQFUZZ_RUBY", RUBY_ASAN),
               "js": ("SEQFUZZ_JS", QJS_ASAN)}


def use_asan_build(monkeypatch, language):
    variable, binary = ASAN_BUILDS[language]
    if binary is None:
        pytest.skip(f"no AddressSanitizer build of {language} in this image")
    monkeypatch.setenv(variable, binary)


@pytest.mark.parametrize("language", LANGUAGES)
def test_asan_build_runs_every_listed_mode(tmp_path, monkeypatch, language):
    use_asan_build(monkeypatch, language)
    runners = [r for r in all_runners() if r.language == language]
    assert runners
    for runner in runners:
        for source, status in ((HELLO, "ok"), (UNCAUGHT, "error"), (RECURSION, "error")):
            outcome = runner.run(write(tmp_path, language, source[language]), 60)
            assert outcome.status == status, (runner.mode, outcome.stderr_tail[-3000:])
            assert classify(outcome, language) is None
    assert runners[0].syntax_check(write(tmp_path, language, VALID[language], "valid"))
    assert not runners[0].syntax_check(write(tmp_path, language, INVALID[language], "invalid"))


@pytest.mark.parametrize("language", LANGUAGES)
def test_asan_build_memory_hog_is_not_a_finding(tmp_path, monkeypatch, language):
    use_asan_build(monkeypatch, language)
    hog = {**MEMORY, "ruby": "a = []; loop { a << 'x' * (1 << 20) }"}
    outcome = get_runner(language).run(write(tmp_path, language, hog[language]), 60)
    assert outcome.status == "error", (outcome.status, outcome.stderr_tail[-3000:])
    assert classify(outcome, language) is None


def test_ruby_asan_segfault_gets_frames_from_a_diagnostic_rerun(tmp_path, monkeypatch):
    use_asan_build(monkeypatch, "ruby")
    _, found, result_ = confirmed(tmp_path, "ruby", SEGFAULT["ruby"])
    assert found.signature == "ruby:bug:Segmentation fault at ADDR"
    assert result_.signature.startswith(found.signature + ":")
    assert "rb_f_kill" in result_.signature
    assert result_.reproduced == "2 of 2"


@pytest.mark.parametrize("language,variable,listed", [
    ("php", "SEQFUZZ_PHP", ("interp",)), ("ruby", "SEQFUZZ_RUBY", ("interp",))])
def test_jit_mode_is_listed_only_when_the_jit_starts(tmp_path, monkeypatch, language, variable,
                                                     listed):
    fake = tmp_path / f"{language}-without-jit"
    fake.write_text("#!/bin/sh\nexit 1\n")
    fake.chmod(0o755)
    monkeypatch.setenv(variable, str(fake))
    assert tuple(r.mode for r in all_runners() if r.language == language) == listed
    with pytest.raises(ValueError):
        get_runner(language, "jit")


def test_ruby_death_callback_after_the_rss_limit_is_not_a_finding():
    text = ("==59==AddressSanitizer: hard rss limit exhausted (2048Mb vs 2410Mb)\n"
            "t.rb:1: [BUG] ASAN error\n")
    assert classify(result("error", text), "ruby") is None
