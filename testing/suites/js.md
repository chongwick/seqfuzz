# JavaScript seed corpus

```
testing/docker/run.sh python3 -m testing.suites.js [--limit N] [--sources v8,webkit,test262,quickjs] [--jobs N]
```

Output: `testing/data/seeds/js/<id>.js` and `testing/data/seeds/js/index.jsonl`.

## Sources

| name | repository | path | license | commit |
|---|---|---|---|---|
| webkit | https://github.com/WebKit/WebKit | `JSTests/stress` | BSD-2-Clause | `8cc0269ec32aa328207497276f808e6205b047cb` |
| v8 | https://github.com/v8/v8 | `test/mjsunit` | BSD-3-Clause | `66605689fa06408e59b348e1c41ff9ee52d8836a` |
| test262 | https://github.com/tc39/test262 | `test/language` | BSD-3-Clause | `3bdf15a6e251c469fea90cc613486b84272785a7` |
| quickjs | https://github.com/bellard/quickjs | `tests` | MIT | `6daaa0f12ac4614ffe81376f6f86cc962d4693e7` |

## Last full run

| rule | webkit | v8 | test262 | quickjs | total |
|---|---|---|---|---|---|
| seen | 6590 | 10353 | 24271 | 15 | 41229 |
| kept | 5943 | 8008 | 13415 | 3 | 27369 |
| native_rewritten | 0 | 4698 | 0 | 0 | 4698 |
| fixture | 0 | 0 | 284 | 0 | 284 |
| too_large | 87 | 113 | 50 | 4 | 254 |
| not_utf8 | 0 | 0 | 0 | 0 | 0 |
| t262_module | 0 | 0 | 579 | 0 | 579 |
| t262_async | 0 | 0 | 4786 | 0 | 4786 |
| t262_raw | 0 | 0 | 5 | 0 | 5 |
| t262_negative | 0 | 0 | 4669 | 0 | 4669 |
| require | 0 | 0 | 0 | 0 | 0 |
| dynamic_import | 43 | 63 | 117 | 0 | 223 |
| process | 0 | 0 | 0 | 0 | 0 |
| child_process | 0 | 0 | 0 | 0 | 0 |
| fs | 0 | 2 | 0 | 0 | 2 |
| worker | 13 | 215 | 0 | 2 | 230 |
| quit | 13 | 46 | 0 | 0 | 59 |
| load | 165 | 77 | 0 | 0 | 242 |
| load_relative | 0 | 0 | 0 | 0 | 0 |
| read | 15 | 71 | 0 | 0 | 86 |
| read_file | 0 | 0 | 0 | 0 | 0 |
| os_std | 0 | 5 | 0 | 2 | 7 |
| atomics_wait | 16 | 15 | 0 | 0 | 31 |
| agent | 4 | 0 | 0 | 0 | 4 |
| shell_io | 36 | 1610 | 0 | 0 | 1646 |
| empty | 3 | 10 | 6 | 0 | 19 |
| module_or_await | 185 | 13 | 0 | 4 | 202 |
| syntax_error | 46 | 65 | 172 | 0 | 283 |
| check_timeout | 0 | 0 | 0 | 0 | 0 |
| not_script_goal | 0 | 0 | 0 | 0 | 0 |
| duplicate | 21 | 40 | 188 | 0 | 249 |

Total seeds: 27369
