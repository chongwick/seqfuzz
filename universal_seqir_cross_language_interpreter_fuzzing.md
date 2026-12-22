# Universal SeqIR: Cross-Language Interpreter Fuzzing

Expanding SeqFuzz into a universal IR for three-way or four-way cross-language fuzzing works best when targeting **dynamically typed, imperative/object-oriented scripting runtimes written in C/C++**.

If the target languages are too dissimilar (e.g., C, Haskell, and PHP), a universal IR collapses into a lowest-common-denominator calculator. When they share a common semantic core—closures, exceptions, dynamic arrays/dicts, classes, and a bytecode/JIT pipeline—you unlock **asymmetric corpus cross-pollination**: adversarial edge cases from one runtime's regression suite get translated into valid, alien stress tests for the others.

## The Ideal 4-Way Lineup

| Language & Target Runtime | Why It's a Prime Target | What Its Corpus Contributes to the Others | AST Front-End |
| :--- | :--- | :--- | :--- |
| **JavaScript** (V8, QuickJS, or Hermes) | Deepest JIT/GC complexity; QuickJS/Hermes are smaller C/C++ targets with softer bug surfaces than V8. | **Adversarial JIT & GC stress tests.** V8’s `mjsunit` and SpiderMonkey’s `jit-test` contain thousands of hand-crafted OSR, deoptimization, and complex control-flow PoCs. | `acorn` or `oxc` |
| **PHP** (Zend Engine + JIT) | Proven in SeqFuzz; massive C codebase with complex hash tables and extensions. | **Data-flow & type-coercion chaos.** Huge regression suite exercising weird array/map mutations, reference aliasing, and deep `try`/`catch` nesting. | `PHP-Parser` |
| **Python** (CPython 3.13+ w/ JIT) | CPython’s copy-and-patch JIT and free-threaded (no-GIL) C runtime are relatively young and bug-rich. | **Generator, iterator, and exception torture tests.** `Lib/test` has deep nested control flow, comprehensions, and heavy object-lifecycle edge cases. | Built-in `ast` |
| **Ruby** (CRuby + YJIT) | Written in C/Rust; YJIT/RJIT and the GC have complex interactions with dynamic dispatch. | **Block/closure & metaprogramming patterns.** Heavy use of higher-order control flow (`yield`, lambdas, nested scopes) that rarely appear in PHP or Python tests. | `Prism` |

*(For a tighter **3-way** engineering scope, **JavaScript + PHP + Python** is the strongest trio: V8's battle-hardened JIT corpus feeds directly into PHP's Zend JIT and CPython's JIT.)*

## Why This Works as a Research Thesis

1. **Breaking "Corpus Echo Chambers":** Today, PHP fuzzers only mutate PHP tests, and Python fuzzers only mutate Python tests. Lifting V8’s `mjsunit` (written by security researchers specifically to break JIT compilers) into a universal SeqIR and emitting PHP or Python injects *adversarial control-flow topologies* into runtimes whose own test suites are mostly benign functional tests.
2. **Shared Lifting Semantics:** All four languages support the core constructs that make SeqIR effective—lexical/nested scoping, first-class functions, loops, conditionals, `try`/`catch`/`finally`, arrays/maps, and basic OOP. The core `ControlNode` and `DataNode` definitions remain intact across all four.
3. **Clean Evaluation Story:** This enables a direct ablation study: *"Does fuzzing Python with Python-only SeqIR seeds perform worse than fuzzing Python with SeqIR seeds pooled from JS + PHP + Ruby?"* Showing that cross-pollinated seeds hit new coverage or uncover bugs missed by native seeds provides a clear empirical result.

## Designing Around the "Lowest Common Denominator" Trap

In SeqFuzz, preserving language-specific syntax (such as PHP's `$$var` or reference operators) is a major reason it outperforms generic fuzzers like PolyGlot. A universal SeqIR must handle **untranslatable nodes** (e.g., JS `Proxy`, PHP `$$var`, Python `yield from`) without stripping them out completely.

The cleanest architectural solution is a **Core + Dialect IR**:

* **Core Nodes (Universal):** Control flow (`If`, `For`, `While`, `TryCatch`, `Func`), arithmetic/logic, arrays/maps, closures, and method calls. Every front-end lowers to these, and every back-end lifts them.
* **Dialect Nodes (Target-Specific):** Tagged with their origin language. During cross-language lifting, a dialect node either degrades gracefully to a semantically similar core node (e.g., a Ruby block lowers to an anonymous closure in JS/PHP) or gets substituted with a compatible local data node from the target's own seed pool.