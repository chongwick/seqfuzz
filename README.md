# SeqFuzz

**A blackbox, IR-based fuzzer for scripting-language interpreters.**

SeqFuzz discovers interpreter bugs by mutating a shared intermediate
representation, **SeqIR**, rather than raw source code. Programs from
**PHP**, **JavaScript** and **Ruby** are translated into one SeqIR, mutated
together (including across languages), and lifted back out to any of the
three languages to stress the corresponding interpreter.

The design is documented in `seqir_and_seqfuzz_design_summary.md` and
`universal_seqir_cross_language_interpreter_fuzzing.md`. The SeqIR data
model and the contract every module builds on is `nodes/README.md`.

## SeqIR

SeqIR models a program as partially-ordered, hierarchical sequences of
dependency-annotated **control** and **data** nodes. Nodes are pure data:
they carry no source text and do not print themselves. A **Core + Dialect**
split keeps nodes language-neutral where possible; dialect nodes are tagged
with their origin language and, when lifted to a foreign language, either
degrade to core nodes or are substituted from that language's own material.

## Layout

The codebase is organised into five directories:

- `nodes/` — the SeqIR node definitions, program model, operator tables,
  registry and validator. `nodes/README.md` is the contract.
- `translation/` — per-language front-ends (source → SeqIR) and the parser
  helpers they drive (`PHP-Parser`, `acorn`, `Prism`).
- `mutation/` — the mutation engine: data-flow and control-flow splicing,
  operator/operand/condition/body mutation, loop guards.
- `lifting/` — per-language back-ends (SeqIR → source), the cross-language
  degradation resolver and the builtin-name map.
- `testing/` — seed collectors, corpus builder, runners and crash triage,
  the Stage 3 pilot, the Stage 4 campaign driver, the Docker images and the
  test suite.

## Running

Everything runs inside Docker. The wrapper mounts the repository and selects
the toolchain image.

```
# Build the development image (Python, Node, Ruby, PHP, Composer)
testing/docker/run.sh --build

# Run the test suite
testing/docker/run.sh python3 -m pytest testing/tests -q

# Stage 1: collect seed corpora
testing/docker/run.sh python3 -m testing.suites.php
testing/docker/run.sh python3 -m testing.suites.js
testing/docker/run.sh python3 -m testing.suites.ruby

# Stage 2: translate every seed to SeqIR
testing/docker/run.sh python3 -m testing.build_corpus

# Stage 3: pilot (all three languages mutating and lifting together)
SEQFUZZ_READONLY=1 testing/docker/run.sh python3 -m testing.pilot

# Build the sanitizer fuzz image (AddressSanitizer PHP, Ruby, QuickJS)
testing/docker/build-fuzz.sh

# Stage 4: a fuzzing campaign against the sanitizer interpreters
SEQFUZZ_IMAGE=seqfuzz-fuzz:latest SEQFUZZ_READONLY=1 \
  testing/docker/run.sh python3 -m testing.fuzz \
  --targets php,js,ruby --arms pooled,native --duration 3600
```

Generated data (seed corpora, the SeqIR corpus, campaign output) lives under
`testing/data/`, which is not tracked. See `testing/docker/README.md` for the
image layout and the read-only mount mode used by long campaigns.
