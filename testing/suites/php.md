# PHP seed corpus

- Source: https://github.com/php/php-src
- Commit: 04898bd7e5bc2d2d6b3feb9357eaebc50a18ff28
- Licence: BSD-3-Clause
- Command: `testing/docker/run.sh python3 -m testing.suites.php`
- Output: `testing/data/seeds/php/<id>.php` and `testing/data/seeds/php/index.jsonl`

Each removed source file is counted once, under the first rule that matched it.

| directory | seen | kept | removed |
| --- | --- | --- | --- |
| Zend/tests | 5783 | 3867 | 1916 |
| tests | 900 | 560 | 340 |
| ext/standard/tests | 4151 | 2246 | 1905 |
| ext/opcache/tests | 1138 | 789 | 349 |
| ext/spl/tests | 823 | 641 | 182 |
| ext/json/tests | 112 | 93 | 19 |
| ext/reflection/tests | 588 | 509 | 79 |
| ext/date/tests | 748 | 651 | 97 |
| ext/pcre/tests | 180 | 167 | 13 |
| ext/mbstring/tests | 465 | 342 | 123 |
| ext/ctype/tests | 49 | 38 | 11 |
| ext/random/tests | 71 | 48 | 23 |
| total | 15008 | 9951 | 5057 |

| rule | Zend/tests | tests | ext/standard/tests | ext/opcache/tests | ext/spl/tests | ext/json/tests | ext/reflection/tests | ext/date/tests | ext/pcre/tests | ext/mbstring/tests | ext/ctype/tests | ext/random/tests | total |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| lint_failed | 1344 | 72 | 6 | 21 | 1 | 1 | 51 | 1 | 0 | 2 | 0 | 0 | 1499 |
| banned:fopen | 50 | 9 | 467 | 4 | 14 | 3 | 0 | 0 | 2 | 14 | 11 | 0 | 574 |
| banned:__DIR__ | 56 | 17 | 137 | 42 | 34 | 0 | 3 | 37 | 0 | 29 | 0 | 2 | 357 |
| skipif_unavailable | 1 | 24 | 289 | 4 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 320 |
| banned:unlink | 7 | 9 | 253 | 5 | 14 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 288 |
| extension | 127 | 6 | 80 | 24 | 7 | 0 | 14 | 1 | 4 | 1 | 0 | 0 | 264 |
| ini_extension | 20 | 8 | 44 | 173 | 2 | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 260 |
| includes_file | 65 | 43 | 39 | 4 | 1 | 12 | 1 | 46 | 0 | 10 | 0 | 0 | 221 |
| banned:eval | 93 | 16 | 17 | 7 | 5 | 1 | 7 | 4 | 0 | 0 | 0 | 0 | 150 |
| request_input | 4 | 68 | 52 | 0 | 0 | 0 | 0 | 1 | 0 | 8 | 0 | 0 | 133 |
| banned:fwrite | 3 | 10 | 95 | 0 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 120 |
| duplicate | 32 | 14 | 23 | 10 | 3 | 1 | 1 | 6 | 1 | 5 | 0 | 0 | 96 |
| banned:__FILE__ | 11 | 1 | 23 | 3 | 41 | 0 | 1 | 0 | 0 | 2 | 0 | 0 | 82 |
| banned:file_put_contents | 14 | 2 | 29 | 17 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 74 |
| banned:proc_open | 1 | 5 | 58 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 66 |
| banned:die( | 17 | 0 | 10 | 4 | 3 | 0 | 0 | 0 | 1 | 11 | 0 | 19 | 65 |
| banned:mkdir | 0 | 4 | 37 | 0 | 14 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 55 |
| banned:exit( | 25 | 2 | 3 | 4 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 43 |
| banned:chmod | 1 | 2 | 34 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 38 |
| banned:ini_set memory_limit | 18 | 7 | 5 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 32 |
| banned:header( | 0 | 0 | 10 | 1 | 0 | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 24 |
| banned:stream_socket | 0 | 0 | 23 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 |
| banned:symlink | 0 | 1 | 20 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 |
| not_utf8 | 5 | 1 | 4 | 0 | 0 | 0 | 0 | 0 | 1 | 12 | 0 | 0 | 23 |
| banned:rmdir | 0 | 2 | 19 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 |
| banned:touch( | 1 | 1 | 6 | 10 | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 |
| banned:exec | 6 | 0 | 12 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 19 |
| banned:mail( | 0 | 0 | 15 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 16 |
| banned:set_time_limit | 1 | 5 | 7 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 14 |
| banned:system | 0 | 0 | 12 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 14 |
| banned:shell_exec | 4 | 0 | 5 | 1 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 12 |
| no_php_code | 0 | 6 | 0 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 12 |
| banned:STDIN | 3 | 0 | 5 | 2 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 11 |
| banned:dl( | 0 | 0 | 8 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 10 |
| banned:rename | 0 | 2 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 10 |
| banned:setcookie | 0 | 0 | 10 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 10 |
| too_large | 3 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | 0 | 1 | 8 |
| banned:fsockopen | 0 | 0 | 7 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 7 |
| banned:popen | 0 | 0 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 |
| banned:copy( | 0 | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 |
| banned:passthru | 0 | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 |
| banned:usleep( | 2 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 |
| no_file_section | 1 | 2 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 |
| banned:pfsockopen | 0 | 0 | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 |
| banned:socket_ | 0 | 0 | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 |
| banned:$argv | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |
| banned:chown | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |
| banned:sleep( | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |
| banned:backtick | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| banned:chgrp | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| banned:link( | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| banned:php://stdin | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| banned:posix_setrlimit | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| banned:tempnam | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
