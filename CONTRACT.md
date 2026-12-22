# SeqIR-ARM64 — Frozen Contract v1.1

Single source of truth for all modules. Stage 1 proof-of-concept: integer + flags + bounded control, deterministic by construction, differential-tested across native vs qemu-aarch64 inside one Docker image. All code: NO CODE COMMENTS.

## 1. Values (first-class SSA entities)
Data flow is tracked at value granularity.

    Value = { vid:int, type: INT64 | NZCV, def_node:int, version:int }

- `data_deps` reference vids. `struct_deps` reference node ids (FUNC / MEMREGION existence).
- Versioning: redefinitions of one source register are distinct vids sharing a lineage (5, 5.2).

## 2. Node

    Node = { nid:int, kind: data|control, op, data_deps:[vid], struct_deps:[nid], defines:[vid], attrs:{} }

Every vid in `defines` is unique and resolvable; every vid in `data_deps` is in the node's visible scope (§4).

## 3. Op-semantics table (Stage 1) — keystone, single source of truth

| op | kind | data_deps | defines | attrs | emit |
|----|------|-----------|---------|-------|------|
| CONST | data | - | [INT64] | imm:i64 | MOVZ/MOVK seq |
| ADD/SUB/AND/ORR/EOR/MUL | data | [INT64,INT64] | [INT64] | - | OP Xd,Xa,Xb |
| LSL/LSR | data | [INT64,INT64] | [INT64] | - | LSLV/LSRV Xd,Xa,Xb |
| MOV/NEG/MVN | data | [INT64] | [INT64] | - | OP Xd,Xa |
| CMP | data | [INT64,INT64] | [NZCV] | - | CMP Xa,Xb |
| SUBS/ADDS | data | [INT64,INT64] | [INT64,NZCV] | - | OP Xd,Xa,Xb |
| LOAD | data | [INT64 index] | [INT64] | - | LDR Xd,[base, elem] |
| STORE | data | [INT64 index, INT64 val] | - | - | STR Xv,[base, elem] |
| MEMREGION | struct | - | - | size: pow2 multiple of 8, init:zero | reserved buffer |
| IF | control | [NZCV] | - | cond_code: EQ/NE/LT/GT/GE/LE | B.cond skeleton |
| ELSE | control | - | - | struct_dep -> IF | paired branch |
| COUNTED_LOOP | control | - | - | trips: clamp[0,MAX_TRIPS] | counter-reg loop |
| FUNC | control | - | - | params:[INT64 <=8], returns:[INT64 <=1] | isolated proc |
| CALL | control | [args] | [returns] | struct_dep -> FUNC | BL + ABI |
| RETURN | control | [returns] | - | - | epilogue + RET |

Memory (fold #2): MEMREGION `size` is a power-of-two multiple of 8. LOAD/STORE address 8-byte elements: `addr = base + ((idx & ((size>>3)-1)) << 3)`. In-bounds by construction.

Same-arity swap sets (mutation): {ADD,SUB,AND,ORR,EOR}, {LSL,LSR}, {CMP,SUBS,ADDS}, {MOV,NEG,MVN}.

## 4. Sequences and scoping (fold #1: dominance-based, one-way)

    Item        = DataNodeRef(nid) | Subsequence
    Subsequence = { head: control_nid, body: Sequence }
    Sequence    = [Item, ...]

- A nested Subsequence's first element is its `head` control node.
- Visibility is one-way and dominance-based:
  `visible_scope(X) = {values defined by textual predecessors in X's own sequence} UNION visible_scope(head of X's enclosing subsequence)`
- A value defined inside any nested subsequence (IF/ELSE/LOOP/FUNC body) does NOT escape to its parent or siblings. This is def-before-use on every runtime path, no phi nodes.
- FUNC bodies are isolated: only params in, returns out.

## 5. Program

    Program = { main: Sequence, memregions:[nid], funcs:[Subsequence], budget: INSTR_BUDGET, entry_meta }

The FUNC/CALL graph is a DAG (fold #3).

## 6. Invariants (validator's whole job) — pass/fail only, no repair
1. Structural asserts: every nested head is a control node; every edge type-compatible (INT64<->INT64; NZCV only into IF); all vids/nids unique; every data_dep resolvable in `visible_scope`.
2. Acyclicity (data): every data_dep vid is defined by a dominating predecessor in visible_scope.
3. Call-graph DAG (fold #3): no direct or mutual recursion.
4. Budget: `sum(nested trip-count products * body size) <= INSTR_BUDGET`.
5. Remat precondition (fold #4): for every IF, the INT64 operands of its NZCV producer are in the IF's `visible_scope`.

Halting = bounded loops AND acyclic call graph. Bounds-safety, halting, and def-before-use are by construction; the validator only asserts them.

## 7. Serialization
Pickle (primary) + JSON (debug), lossless round-trip. Provenance `{seed_id, origin_node_id}` per node.

## 8. Lifting rules
- SSA values -> GPRs X0-X28. Reserved: X29/FP, X30/LR (dump temps), SP. A reserved dump-scratch MEMREGION.
- Liveness CAP (fold #5): <=24 simultaneously-live INT64 values. Stage 1: no spilling. Overflow -> `BUILD_FAIL`, discarded by the loop, never a divergence.
- ABI: params X0-X7, return X0, callee-saved X19-X28 preserved across CALL.
- Flag rematerialization (fold #4): lifting recomputes an IF's condition (re-emit its flag op from the operands in visible_scope) immediately before the branch. No reliance on clobber-avoidance scheduling.
- Determinism: zero all MEMREGIONs at entry; no uninitialized reads; no syscalls except the final dump; static -nostdlib; raw svc #0.
- Epilogue (fold #9 nit): store the StateManifest GPRs to dump-scratch using only the reserved dump temps (FP/LR), then one write(fd=1, snapshot), then exit(0). Snapshot-before-clobber.
- Emits an ELF plus a StateManifest = `{gpr_indices, regions:[{id,len}], snapshot_version}`.

## 9. Snapshot byte layout (little-endian, length known at lift time)

    "SEQDUMP\0"(8) · u32 version · u32 n_gpr ·
      n_gpr x { u8 reg_idx; u8 pad[3]; u64 value } ·
    u32 n_region ·
      n_region x { u16 region_id; u16 pad; u64 offset; u64 len; u8 data[len] }

SP/PC excluded. NZCV excluded from default diff (opt-in, version-gated, Stage-2 flag studies). L1 and the oracle must agree byte-for-byte.

## 10. Runner / oracle interface

    RunResult = { stdout:bytes, exit_code:int, term_signal:int|None, timed_out:bool, wall_ns:int }
    classify -> AGREE | STATE_DIVERGE | SIGNAL_DIVERGE | HANG_DIVERGE | MALFORMED   (native-primary)

Sandbox: setarch -R (ASLR off), empty argv/env, seccomp allowlist {write(fd=1), exit, exit_group}, per-engine wall + instr-count timeout, re-run N times -> promote only stable divergences.

## 11. Mutation interface

    mutate(program, rng) -> (program', lineage)   s.t.   validate(program') == OK

Every splice routes through the `cone` primitive: deep-copy the transitive data_dep UNION struct_dep cone; mint fresh vids for ALL entries in each copied node's `defines`; remap all data_deps; reset version lineage on copy (tracked via provenance). Mutation-time hazards reduce to acyclicity + budget + call-DAG.

## 12. Docker contract (everything in-container)
Single pinned arm64 Linux image (native on Apple Silicon): arm64v8/debian-class base + binutils (as, ld) + gcc + qemu-user-static (qemu-aarch64) + python3 + capstone + deps. Native baseline = direct exec in-container; DUT = qemu-aarch64. Pin the qemu version and a fixed `QEMU_CPU` model (reproducibility). Stage-2 layers add valgrind, then dynamorio. All development, the fuzz loop, and CI run only inside this image.

## 13. Stage-1 PoC acceptance (fold #6)
H-loop demonstrates end-to-end seed -> translate -> mutate -> lift -> build -> run native vs qemu -> oracle, proven by BOTH:
(a) a deliberately planted divergence (injected wrong engine) is detected, AND
(b) >= N agreeing mutants (native == qemu) produce zero divergences.
Sensitivity and specificity.

## 14. Realization clarifications (v1.2, canonical — from N1)
- Node kinds: THREE. `NodeKind = DATA | CONTROL | STRUCT`. MEMREGION is kind=STRUCT (`StructOp.MEMREGION`). `AnyOp = DataOp | StructOp | ControlOp`.
- Storage is an embedded object tree, not a flat table. Sequence items are `Node | Subsequence`; `Subsequence{head:Node, body:[Item]}`; `Program{main:[Item], memregions:[Node], funcs:[Subsequence], budget, entry_meta}`. Cross-references stay as ints: `data_deps:[vid]`, `struct_deps:[nid]`, resolved by indexing the tree. `defines:[Value]` holds Value objects; use `out(node)`/`outs(node)` for vids when wiring. A bare Node in a sequence is the DataNodeRef; bodyless control ops CALL/RETURN appear as bare Nodes.
- FUNC: params are `FUNC.defines` (INT64 Values, count == attrs['params']); attrs carries integer `params`, `returns`. FUNC bodies are isolated: their visible_scope is seeded with ONLY the param vids, never outer scope.
- CALL/RETURN signature invariant (validate enforces): a CALL's data_deps count/types match its target FUNC's params; a CALL's defines count matches the FUNC's returns; a RETURN's operands match the enclosing FUNC's returns.
- Provenance is stored in `Node.prov`, not attrs.
- §6.5 remat precondition is redundant at IR level under monotone dominance scoping and is retained only for diagnostic precision. Its REAL enforcement is at LIFT time: under §8 no-spill + liveness cap, L1 must keep an IF's flag-producer operands available in registers at the branch so the condition can be rematerialized. L1 owns this guarantee.
- Public API: dependent modules `from nodes import ...` — model types/enums, `OPTABLE` + helpers, `serialize`/`deserialize`(`_json`), `validate`/`visible_scope`, `Builder`/`builder`/`out`/`outs`.
