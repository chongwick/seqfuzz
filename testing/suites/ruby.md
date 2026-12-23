# Ruby seed corpus

## Command

    testing/docker/run.sh python3 -m testing.suites.ruby [--limit N] [--sources bootstraptest,benchmark,sample,test_ruby,spec] [--jobs N]

Seeds are written to `testing/data/seeds/ruby/`.

## Sources

- ruby/ruby (https://github.com/ruby/ruby) at `a7465aacfc7aeaaa1c48c6662252bf2ce7c7122b`, licence Ruby OR BSD-2-Clause: bootstraptest, benchmark, sample, test/ruby
- ruby/spec (https://github.com/ruby/spec) at `d276d062506272ebdc92080c200b5f18d6958c79`, licence MIT: language, core

## Last full run

Seeds in index: 11188

| source | extraction | candidates | kept | non_literal | not_standalone | too_large | too_short | not_utf8 | syntax | command | process | exit_bang | file_write | popen | signal | stdin | file_relative | load | require | sleep | duplicate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| bootstraptest | bootstraptest_snippet | 1749 | 1233 | 14 | 0 | 2 | 417 | 0 | 5 | 11 | 18 | 1 | 14 | 0 | 3 | 3 | 3 | 0 | 7 | 5 | 13 |
| benchmark | benchmark | 1375 | 1227 | 0 | 0 | 1 | 49 | 0 | 0 | 0 | 2 | 0 | 19 | 2 | 0 | 2 | 5 | 0 | 62 | 1 | 5 |
| sample | whole_file | 101 | 25 | 0 | 0 | 0 | 5 | 0 | 0 | 2 | 1 | 0 | 1 | 0 | 0 | 15 | 0 | 1 | 49 | 2 | 0 |
| test_ruby | test_method_body | 8285 | 2534 | 0 | 5392 | 2 | 189 | 6 | 6 | 16 | 44 | 0 | 42 | 22 | 4 | 5 | 4 | 0 | 2 | 16 | 1 |
| spec | spec_body | 18407 | 6169 | 0 | 8576 | 0 | 3489 | 0 | 1 | 17 | 65 | 0 | 5 | 9 | 5 | 8 | 12 | 3 | 5 | 15 | 28 |
| total |  | 29917 | 11188 | 14 | 13968 | 5 | 4149 | 6 | 12 | 46 | 130 | 1 | 81 | 33 | 12 | 33 | 24 | 4 | 125 | 39 | 47 |
