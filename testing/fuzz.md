# Running a fuzzing campaign

```
SEQFUZZ_READONLY=1 testing/docker/run.sh python3 -m testing.fuzz \
    --targets php,js,ruby --duration 86400 --out testing/data/campaigns/night-1
```

Always set `SEQFUZZ_READONLY=1`. The programs being run are untrusted. To test another build, set `SEQFUZZ_PHP`, `SEQFUZZ_JS` or `SEQFUZZ_RUBY` to its path inside the container, and `SEQFUZZ_<LANG>_FLAGS` for extra flags. Add `SEQFUZZ_DOCKER_ARGS="--memory 6g --pids-limit 4096"` if other work shares the Docker VM.

A test is one mutated program, lifted to one language and run in every mode of that language.

## Options

| Option | Default | Meaning |
| --- | --- | --- |
| `--targets` | `php,js,ruby` | interpreters to test |
| `--arms` | `pooled=1,native=1` | `pooled` takes code from all three languages, `native` only from the target's own. Weights are shares of tests. |
| `--modes` | all | for example `php=interp+jit,js=default` |
| `--own-share` | `0` | see below |
| `--queue-share` | `0.5` | share of candidates that mutate an earlier mutant instead of a fresh seed |
| `--queue-size`, `--queue-nodes` | `500`, `800` | queue length, and the largest program it accepts, in nodes |
| `--slow-ms` | `1000` | a run longer than this makes a program interesting, unless it hit the timeout or a memory or recursion limit |
| `--duration`, `--max-tests` | none | totals for the campaign, including earlier sessions |
| `--timeout` | `5` | seconds per run |
| `--jobs` | CPUs - 1 | parallel workers |
| `--interval` | `30` | seconds between checkpoints |
| `--disk-limit-mb` | `2048` | above this, stage exceptions and syntax failures are no longer saved. Findings always are. |
| `--min-free-mb` | `1024` | below this much free memory, the number of active workers is halved |
| `--memory-limit-mb` | `1536` | memory of one test process. AddressSanitizer reserves more address space than any limit allows, so sanitizer builds need `0`. |

`--own-share P` decides which program is mutated in the pooled arm. With probability P the program comes from the language under test and is lifted only to that language; otherwise it comes from any language and is lifted to every target. A higher P keeps more programs running to the end, because a foreign program fails early more often (in the pilot, 56% of PHP programs ran to completion under PHP against 16% of Ruby programs), and it makes the pooled arm differ from the native arm only in its donors. A lower P gives more foreign structure, which is what the cross-language idea is about. Use 1 for the cleanest comparison of donors and 0 for the widest mix.

## Interrupting and resuming

Ctrl-C and SIGTERM stop the workers, write a checkpoint and exit with 130 or 143. To continue, run the same command with `--resume --out <dir>`; other options are remembered and can be overridden, except the seed. After a hard kill, the campaign continues from the last checkpoint and repeats up to one interval of tests.

A generated program can kill every process of its user, including the harness. For long campaigns, restart with `--resume` from a loop on the host.

| Exit code | Meaning |
| --- | --- |
| 0 | limit reached |
| 2 | wrong options, or an interpreter that cannot run a one-line program |
| 3 | the campaign directory could not be written. Any finding that was not saved is printed to stderr with its source. |
| 4 | 200 candidates in a row failed inside the harness: something is wrong with the environment |

## Campaign directory

| Path | Content |
| --- | --- |
| `summary.md` | final report |
| `stats.jsonl` | one row per interval |
| `events.jsonl` | every finding and divergence with arm, origin mix, mode and generation; lost workers |
| `crashes/<lang>/<signature>/` | smallest reproducer: `test.<ext>`, `program.json`, `lineage.json`, `stderr.txt`, `finding.json`; further ones under `reproducers/` |
| `divergences/<lang>/<signature>/` | the same, with `divergence.json` and the output of every mode |
| `bugs/` | exceptions in mutation, preparation or lifting, and syntactically invalid output, at most 5 per kind |
| `state.json`, `queue/`, `campaign.json` | needed by `--resume` |

## Reading the results

**Findings.** Each crash is rerun. Crashes that are only stack exhaustion are dropped and counted as `stack_exhaustion`. `reproduced` counts the findings that crashed again on a rerun. `in seed` is `yes` when an unmutated ancestor produces the same crash, which means the mutation did not find it: the seeds are regression tests, and old interpreters still have some of those bugs.

**Divergences.** One binary gave different output, exit status or error class in two modes. Every mode is compared with `interp`. A difference is reported only if the `interp` run gives the same result five times and the other mode differs from it five times. Work directories, addresses and object numbers are masked. Suppressed differences are counted by reason:

- `nondeterministic`: the interpreter disagreed with itself
- `unrepeatable`: the other mode agreed with it on a rerun
- `resource_limit`: a memory or recursion limit was involved, and modes use different amounts of both. Crashes without a report whose stderr names such a limit are counted here too
- `slow_mode`: one mode timed out and the other was not at least 20 times faster than the timeout
- `engine_introspection`: the program asks for memory use, JIT status or VM internals, or uses V8 natives (`%Name`), which only the `jit` mode enables

About one JavaScript seed in five calls V8 natives, which only the `jit` mode enables. By default those programs are only checked for crashes, and most crashes they produce are misuse of a native, not bugs. For long campaigns set `SEQFUZZ_JS_FLAGS="--allow-natives-syntax --fuzzing"`: natives then work in every mode, so these programs are compared too, and V8 ignores natives and arguments that are unsafe to fuzz.

A divergence is a lead, not a bug. Rerun it a few dozen times first: output that changes only now and then can pass the filter. Programs that read the JIT configuration, measure time or inspect the engine can differ legitimately. When both sides have the same shape, such as two different integers, the signature includes the root seed so that different miscompilations are not merged.

**Pooled against native.** The first table of `summary.md` gives rates per 1,000 tests. Unique signatures per test fall as a campaign gets longer, so compare arms at similar test counts, and look at the lists of signatures that only one arm found. Exclude those marked `in seed`.

## Feedback

There is no coverage. A program joins the queue when it ran to completion (one in four of these), produced an error class not seen before, ran long, or produced a divergence signature not seen before. Crashing programs do not join. Rarer reasons are picked more often, and each use lowers the chance of being picked again. The queue is separate for the pooled arm and for each native language, so foreign code never reaches the native arm. "Ran to completion" also covers programs that exit early, so a high survivor rate alone does not mean deep testing.

## One finding

```
testing/docker/run.sh python3 -m testing.fuzz --reproduce <finding-dir> [--mode jit] [--repeat 5]
testing/docker/run.sh python3 -m testing.fuzz --minimise <finding-dir> [--budget 120]
```

`--reproduce` exits with 0 if any run reproduced the finding. `--minimise` removes statements and blocks from the saved program, lifts it again after each step and keeps the step if the signature stays the same. It writes `minimised.<ext>` and `minimised.json`. It also prints how often the reduced program reproduced; a crash that depends on timing may not reduce well. The result still contains the helper functions that the lifter adds. Set the same `SEQFUZZ_*` variables as in the campaign; `campaign.json` records them.
