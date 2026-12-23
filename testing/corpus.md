# SeqIR corpus

## php

- seeds: 9951
- kept: 9714 (97.62%)
- skipped: 237
  - translation_error: 14
  - exception: 0
  - crash: 0
  - timeout: 0
  - invalid: 0
  - too_small: 191
  - too_opaque: 29
  - too_large: 3
- nodes per program: mean 31.1, median 19, max 1265
- total nodes: 302315; Opaque: 1501 (0.50%)
- recorded build: translated 9951 seeds in 35.3 s (281.7 programs/s), jobs 12

### Top TranslationError messages

| count | example seed | message |
| --- | --- | --- |
| 14 | 086fcc113ba736fa | the program is empty |

### KIND histogram (top 30)

| KIND | count |
| --- | --- |
| Literal | 108188 |
| Call | 49605 |
| Print | 18081 |
| Param | 12547 |
| BinaryOp | 12235 |
| MethodCall | 11172 |
| New | 9540 |
| VarRef | 8479 |
| ArrayLit | 7896 |
| Method | 5767 |
| Class | 5466 |
| PropGet | 4529 |
| Return | 3815 |
| Try | 3445 |
| Index | 3374 |
| Catch | 3286 |
| Func | 3129 |
| PropSet | 2980 |
| MapLit | 2306 |
| ForEach | 2132 |
| StrInterp | 2083 |
| IndexStore | 1987 |
| Closure | 1843 |
| UpdateOp | 1798 |
| StaticCall | 1652 |
| If | 1620 |
| Assign | 1605 |
| Opaque | 1501 |
| Unset | 969 |
| MagicConst | 962 |

### Dialect KINDs (total 3586, Opaque excluded)

| KIND | count |
| --- | --- |
| MagicConst | 962 |
| RefAssign | 673 |
| GenYield | 519 |
| Superglobal | 471 |
| Isset | 466 |
| ErrorSuppress | 221 |
| Empty | 137 |
| VarVar | 137 |

## js

- seeds: 27369
- kept: 26981 (98.58%)
- skipped: 388
  - translation_error: 50
  - exception: 0
  - crash: 0
  - timeout: 0
  - invalid: 0
  - too_small: 303
  - too_opaque: 6
  - too_large: 29
- nodes per program: mean 69.9, median 32, max 1498
- total nodes: 1885017; Opaque: 3404 (0.18%)
- recorded build: translated 27369 seeds in 84.4 s (324.2 programs/s), jobs 12
- recorded build: translated 27369 seeds in 208.1 s (131.5 programs/s), jobs 12
- recorded build: translated 27369 seeds in 216.3 s (126.5 programs/s), jobs 12

### Top TranslationError messages

| count | example seed | message |
| --- | --- | --- |
| 34 | 0e666cda038b5f15 | empty program |
| 14 | 1410c3bbd85a2245 | parse error: Assigning to rvalue (N:N) |
| 1 | 70d9b962383d5157 | parse error: Identifier 'B' has already been declared (N:N) |
| 1 | f36dfa4dfe95c661 | parse error: Invalid regular expression: /\p{WSpace}/: Invalid property name (N:N) |

### KIND histogram (top 30)

| KIND | count |
| --- | --- |
| Literal | 632713 |
| Call | 247028 |
| BinaryOp | 126507 |
| MethodCall | 89331 |
| PropGet | 77115 |
| VarRef | 76034 |
| Param | 73474 |
| Return | 52947 |
| Closure | 47065 |
| New | 43087 |
| ArrayLit | 37274 |
| MapLit | 36964 |
| Func | 36810 |
| If | 35403 |
| Throw | 23995 |
| Assign | 21953 |
| Index | 21592 |
| NativeHint | 19914 |
| UpdateOp | 18152 |
| UnaryOp | 16746 |
| PropSet | 16570 |
| Method | 15937 |
| Try | 15384 |
| For | 15097 |
| Catch | 15027 |
| Class | 10220 |
| IndexStore | 8955 |
| Destructure | 8677 |
| RegexLit | 6215 |
| ForEach | 4752 |

### Dialect KINDs (total 33263, Opaque excluded)

| KIND | count |
| --- | --- |
| NativeHint | 19914 |
| RegexLit | 6215 |
| TypeOf | 2720 |
| GenYield | 2669 |
| Await | 1554 |
| LabeledJump | 191 |

## ruby

- seeds: 11188
- kept: 11131 (99.49%)
- skipped: 57
  - translation_error: 9
  - exception: 0
  - crash: 0
  - timeout: 0
  - invalid: 0
  - too_small: 46
  - too_opaque: 1
  - too_large: 1
- nodes per program: mean 28.1, median 15, max 1187
- total nodes: 312830; Opaque: 3410 (1.09%)
- this run: translated 11188 seeds in 171.1 s (65.4 programs/s)
- recorded build: translated 11188 seeds in 120.3 s (93.0 programs/s), jobs 12
- recorded build: translated 11188 seeds in 50.6 s (221.1 programs/s), jobs 12
- recorded build: translated 11188 seeds in 171.1 s (65.4 programs/s), jobs 12

### Top TranslationError messages

| count | example seed | message |
| --- | --- | --- |
| 9 | 0b69fc0c8ca5071f | every statement is opaque |

### KIND histogram (top 30)

| KIND | count |
| --- | --- |
| Literal | 102110 |
| MethodCall | 45981 |
| Call | 33639 |
| Param | 14194 |
| ArrayLit | 13453 |
| Symbol | 10228 |
| BinaryOp | 9355 |
| New | 8588 |
| Block | 8215 |
| Continue | 6450 |
| StaticCall | 6303 |
| Range | 5932 |
| VarRef | 5782 |
| Try | 5569 |
| Catch | 5300 |
| Index | 4370 |
| Opaque | 3410 |
| Return | 2637 |
| RegexLit | 2197 |
| Assign | 2132 |
| MapLit | 1660 |
| Spread | 1603 |
| UnaryOp | 1590 |
| Func | 1482 |
| If | 1253 |
| IndexStore | 1201 |
| PropSet | 1024 |
| Class | 897 |
| Closure | 886 |
| Method | 777 |

### Dialect KINDs (total 26784, Opaque excluded)

| KIND | count |
| --- | --- |
| Symbol | 10228 |
| Block | 8215 |
| Range | 5932 |
| RegexLit | 2197 |
| BlockYield | 173 |
| Redo | 32 |
| Retry | 7 |
