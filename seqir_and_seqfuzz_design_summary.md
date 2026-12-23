# SeqIR and SeqFuzz: Design Summary

This document summarizes the design and architectural features of **SeqIR** (a sequence-based intermediate representation for PHP) and **SeqFuzz** (a semantically-aware PHP interpreter fuzzer built on SeqIR).

---

## 1. SeqIR: Sequence-Based Intermediate Representation

**SeqIR** is a fuzzing-oriented intermediate representation designed to explicitly encode both **control flow** and **data flow** as first-class, uncoupled properties. Rather than representing programs as trees or coupled graphs, SeqIR models PHP programs as **partially-ordered, hierarchical sequences of dependency-annotated nodes**.

### Core Design Properties (Invariants by Construction)
* **Partial-Ordering:** SeqIR imposes only a single structural constraint—every nested subsequence must begin with a control node. All other nodes can be freely reordered, inserted, deleted, or spliced without violating structural validity or requiring post-mutation repair.
* **Annotated Nodes:** Both control and data nodes are explicitly annotated with their dependencies (stored as references to node objects). This makes every node independently liftable to a semantically valid PHP statement.
* **Hierarchical Sequences:** Organizing nodes into nested sequences avoids the overhead of maintaining tree or graph integrity while directly encoding lexical scoping.
* **Syntax Preservation:** Instead of lowering code into a purely symbolic form, SeqIR retains specialized, high-level PHP syntactic constructs, enabling the fuzzer to stress PHP's rich language features.
* **Inter-Procedural & Global Context:** Unlike intra-procedural IRs, SeqIR models global program state (visible variables, functions, classes) and supports inter-procedural transformations.

### Formal Structure
A SeqIR sequence $S$ is defined as:
$$S = [S_{\text{sub}_0} \text{ or } D_0,\; S_{\text{sub}_1} \text{ or } D_1,\; \dots,\; S_{\text{sub}_n} \text{ or } D_n]$$

Each nested subsequence $S_{\text{sub}}$ takes the form:
$$S_{\text{sub}} = [C,\; S_{\text{sub}_0} \text{ or } D_0,\; S_{\text{sub}_1} \text{ or } D_1,\; \dots,\; S_{\text{sub}_n} \text{ or } D_n]$$
* $C$ is a **control node** (e.g., `If`, `For`, `Try`, `Function`) that governs the execution of the subsequence.
* $D_i$ is an unordered collection of **data nodes** accessible within the current lexical scope.

### Node Types
1. **Data Nodes:**
   * Represent single computational units, such as constants or the results of applying operators (arithmetic, array indexing, object operations, function calls).
   * **Unique Identifiers & Versioning:** Abstract user-defined variable names into unique node identifiers so each definition is unambiguous. Reassignments are tracked as versions (e.g., Node `5` and Node `5.2`) and resolved back to source-level variables during lifting.
   * **Dual Dependency Tracking:** Record both **data dependencies** (operand values consumed by the node) and **structural dependencies** (pre-existing structures required for validity, such as function definitions).
   * **PHP-Specific Features:** Explicitly label dynamic PHP features that are difficult to analyze statically, such as variable variables (`$$var`) and reference operators (`&var`).
2. **Control Nodes:**
   * Represent constructs that alter execution flow (conditionals, loops, function/method entry points, `try-catch` blocks).
   * Do not compute values; instead, they establish the hierarchical sequence structure and delineate which subsequences execute.
   * Annotated with dependencies on controlling data nodes (e.g., an `If` node depends on its Boolean condition node) or other control nodes (e.g., an `Else` node depends on its paired `If` node).

### Scoping Model
* The **main sequence** represents top-level execution and has no restriction on its first node.
* **Nested subsequences** correspond directly to nested lexical scopes and automatically inherit all variables visible in their parent sequence (except for isolated procedures like functions and classes), mirroring PHP's lexical scoping rules without needing a separate scope graph.

---

## 2. SeqFuzz: Semantically-Aware Fuzzing Framework

**SeqFuzz** is a black-box PHP interpreter fuzzer built on SeqIR. It operates through a three-stage pipeline: **Translation**, **Mutation**, and **Lifting**.

### Stage 1: Translation (PHP $\rightarrow$ SeqIR)
* **Seed Ingestion:** Leverages existing PHP programs (such as the official PHP regression test suite) as an initial corpus.
* **AST Lowering:** Parses PHP scripts into an Abstract Syntax Tree (using `PHP-Parser`) and performs a recursive **post-order traversal** to convert AST nodes into SeqIR:
  * Expression nodes become **data nodes** encoding operators and operands.
  * Control flow constructs initiate **subsequences** rooted at **control nodes**.
* **Dependency Recording:** Links node references during traversal to capture all data and structural dependencies.
* **Serialization:** Stores translated SeqIR programs (e.g., as serialized pickle files) so they can be mutated directly across fuzzing iterations without repeated re-parsing.

### Stage 2: Mutation (SeqIR $\rightarrow$ Mutated SeqIR)
SeqFuzz applies semantically-aware transformations across both data flow and control flow. Because SeqIR tracks dependencies explicitly, mutations preserve structural and semantic integrity without post-mutation analysis.

#### Data Flow Mutations
* **Data Flow Splicing:** Substitutes a data node in one seed with a data node from another seed (e.g., replacing a constant with a function call result). All data and structural dependencies of the spliced node are automatically carried over, preventing dangling references.
* **Operator Replacement:** Swaps a data node's operator with another operator of the same arity (e.g., `+` $\rightarrow$ `/`, `==` $\rightarrow$ `<`).
* **Operand Replacement:** Diversifies values with minimal structural disruption (e.g., replacing `1` with `PHP_INT_MAX`).
* **Type-Agnostic Flexibility:** Intentionally avoids strict type constraints during mutation to test PHP's dynamic type coercions and handling of unexpected runtime types.

#### Control Flow Mutations
* **Control Flow Splicing:** Transplants a subsequence headed by a control node from one seed into virtually any position in another seed's sequence (e.g., embedding an `if` block inside a `foreach` loop), automatically resolving its dependencies.
* **Condition Replacement:** Replaces a control node's condition expression with another data node, altering branch behavior while keeping the control structure intact.
* **Condition Body Replacement:** Replaces the body subsequence of a control construct with a subsequence from another construct or seed (e.g., swapping an `if`-branch body with a `while`-loop body).

### Stage 3: Lifting (Mutated SeqIR $\rightarrow$ Executable PHP)
* **Traversal Strategy:** Lifts SeqIR back into executable PHP source code via a **left-to-right, top-down traversal**.
* **Control & Data Flow Reconstruction:**
  * Control nodes emit their condition dependencies first, followed by the control header, the recursively lifted subsequence body, and the control footer.
  * Data nodes recursively emit their dependencies before emitting themselves, guaranteeing valid evaluation order. A `Visited` set tracks emitted nodes to prevent duplicate emission when a node is referenced multiple times.
* **High-Level Syntax Preservation:** Uses specialized node types (e.g., `FuncCallNode`, `InterpolatedStringNode`, `TryCatchNode`) to regenerate syntactically rich, human-like PHP code.
* **Scope Preservation:** Maps unique SeqIR node identifiers to PHP variable names (`VarMap`). Because each node recursively emits its dependencies within its enclosing sequence, all referenced variables are guaranteed to be defined in scope.