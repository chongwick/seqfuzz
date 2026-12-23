# Builtin mapping

`builtins.json` maps canonical operations to their spelling in each language. `lifting.degrade.adapt_builtins(program, target)` reads a foreign node with the spelling of its origin and rewrites it with the spelling of the target. Node id, `var` and `origin` never change.

## Entry

| field | meaning |
| --- | --- |
| `php`, `js`, `ruby` | list of shapes. The first one that is not `external` is written; every readable one is recognised. A missing language has no equivalent: the name is counted as unmapped and replaced (see Unmapped names) |
| `types` | expected type of each canonical argument, used only to choose between operations. Default: one entry taken from the prefix of the operation (`string`, `array`, `map`, `math`), otherwise `any` |
| `returns` | type of the result, used to infer the receiver of later calls |

## Shape

| kind | fields | node |
| --- | --- | --- |
| `call` | `name` | `Call` |
| `method` | `name` | `MethodCall`; position 0 is the receiver |
| `prop` | `name` | `PropGet`; position 0 is the object |
| `static` | `cls`, `name` | `StaticCall`; a `MethodCall` on a `VarRef` to the class is recognised too |
| `new` | `cls` | `New`; also names the class in `Catch.types`, `Class.parent` and `VarRef` |
| `class` | `cls` | a class used as a value or in `Catch.types` |
| `global`, `constant` | `name` | `VarRef` with that scope |
| `member` | `cls`, `name` | `PropGet` on a `VarRef`, as in `Math.PI` |
| `core` | `node`, `attrs` | any SeqIR node native to the language; only written, never recognised |
| `construct` | `name`, `block` | control flow, only written. `for` is a loop that calls the block with a counter (`args` give start, limit and step), `attempt` is a try/catch around a call of the block. Used when the call is a statement and its block is a function in the program; otherwise the next shape is used |

`args` lists what stands at each position. Without it, position i holds canonical argument i.

| position | meaning |
| --- | --- |
| integer | canonical argument with that index |
| `{"arg": i, "default": v}` | canonical argument i, or the literal when it is absent |
| `{"literal": v}` | a constant. When reading, the operand must be a Literal with this value |
| `{"rest": i}` | all canonical arguments from i on |
| `{"lambda": n, "body": shape}` | a new closure with n parameters that returns the shape. Its canonical arguments are the parameters |
| a shape | a nested expression. Shapes that contain one are only written, never recognised |

`external: true` marks a name that comes from a test harness and not from the language (`Test262Error`, `noInline`, `should`, `assert_equal`). It is recognised but never written, and the test that looks up every spelling in the real interpreter skips it.

A name can be a family: `cls` or `name` is `*`, or a constant ends in `*` (`E_*`, `Encoding::*`). An exact name goes first.

`requires` names a Ruby library; one `require` call is put at the start of the program when the shape is written.

`arity` is `[least, most]` positions, block excluded. On writing, extra arguments are cut and missing ones become NULL. `block` is the index of the canonical argument passed as the block. `mutates` marks PHP functions that take position 0 by reference: when that operand is a property or an element and the call is a statement, a store of the changed array is added after the call.

## Resolving ambiguous keys

One spelling can belong to several operations: `x.length` is a string or an array length. The choice is deterministic:

1. Shapes with too few arguments, a different literal, or a block where none is expected (or the reverse) are discarded.
2. Every canonical argument scores 3 for the expected type, 2 when the entry accepts `any`, 1 when the type cannot be inferred and -4 for a wrong type. A matching literal adds 1, too many arguments subtract 3, and so does an operation that the target cannot spell.
3. The highest score wins; on a tie, the entry that comes first in `builtins.json`.

The `any.*` operations therefore win when the receiver type is unknown. Their PHP spellings convert to an array first, so that they do not throw a TypeError for a string.

Types are inferred from the node that feeds the operand: literals, plain assignments, operators and earlier rewritten calls. A method or property that a class in the program defines is left alone when the receiver type is unknown, or is `$this` / `this` / `self` or an instance of a program class.

## Forms that need more than a table entry

| form | result |
| --- | --- |
| JS `X.prototype.m.call(value, ...)` | read as `value.m(...)` |
| JS `Object.defineProperty(o, k, { value: v })` | a store of `v` in `o`, followed by `o`. An accessor descriptor only gives `o` |
| JS function used as a value (`parseInt`, `Math.max`, `map(Number)`) | a closure that calls the target spelling |
| PHP function name passed as a callback (`array_map('strtoupper', $a)`) | the same; for a function of the program the closure calls that function |
| Ruby `x.method(:name)` | the same. The receiver is not bound: it becomes the first parameter |
| Ruby `send`, `public_send` with a literal name | the direct method call |
| PHP `define('X', v)` | later uses of `X` read `v` |
| Ruby `times`, `upto`, `downto`, `step` | a loop with a block, a list of numbers without one |
| Ruby `a[low..high]` | the slice operation |
| Ruby `a << x`, `a.push(x)`, and any array operation that PHP performs by reference (`sort`, `shuffle`) when its result is used | the call as a statement, then the array itself |
| JS `C.prototype` of a class or function of the program, in PHP | a new generic object |
| `eval` with code of another language | the code text itself, because the target cannot parse it |
| Ruby `Class.new`, `Struct.new` | the plain object class; a method defined in the block is lost |

## Unmapped names

An undefined name stops the program at once, so everything after it is never run. Every unmapped name is therefore counted and replaced. The replacement never catches an exception and never wraps a call of the target, so an error, a crash or a wrong result of a real operation stays visible.

| node | replacement |
| --- | --- |
| `New` of an unknown class | a new generic object (`stdClass`, `Object`) |
| `VarRef` that looks like a class (`CamelCase`) | the generic class |
| other `VarRef`, member or constant of an unknown name | NULL |
| `MethodCall` on a value | the receiver |
| `Call`, `StaticCall`, `MethodCall` on an unknown class | the first data argument, or NULL |

Arguments with side effects are kept as statements before the replaced node. Names that the program defines (functions, classes, members, keys it stores) are neither counted nor replaced.

## Class names

`New`, `StaticCall`, `Catch.types`, `__instanceof` and `Class.parent` use the `new` and `class` shapes, so an exception becomes the nearest exception of the target and a container becomes `ArrayObject`, `SplObjectStorage`, `Map`, `Set`, `Array` or `Hash`. For a class without an equivalent:

- `New` and a class used as a value follow the table above.
- `Class.parent` becomes the plain object class. Final classes and classes that cannot be created without a block (`Closure`, `Generator`, `Thread`, `Fiber`) are treated the same way.
- `Catch.types` keeps the unknown name. PHP never matches it; the JS and Ruby printers test that the class exists. Replacing it with a general type would catch errors that the program does not expect and hide them.

## Donors from the pool

A donor is taken from a program of the target language. Nodes are rejected when they use a harness name or a global name that the table does not know, because such a name exists only in the program or suite the donor comes from and throws anywhere else.

## Approximations

The aim is a program that keeps running with live values, not an equal result.

- JS `slice` and `substring` take an end index, PHP and Ruby take a length; the number is passed through.
- "Not found" is false in PHP, -1 in JS and nil in Ruby.
- PHP `sort` and similar functions return true, not the array.
- `time.*` operations differ in unit. A foreign `sleep` becomes `sleep(0)`.
- `gc()` in JS exists only when Node runs with `--expose-gc`.
- A JS or Ruby `eval`, a settings function (`ini_set`, `noInline`) and an identity function (`Object.freeze`, `to_proc`) become a copy of an argument or a constant. The coverage report counts these in their own column.
- Ruby `reject` is `filter` in JS, without the negation.
- Ruby `each` on a hash calls the JS callback with the pair and its index.

## Ambiguous keys

| language | key | operations, in order of preference |
| --- | --- | --- |
| php | `call:count` | array.length, map.count |
| php | `call:substr` | string.substring, string.slice, string.char_at |
| php | `call:str_replace` | string.replace, string.replace_first |
| php | `call:preg_match` | regex.test, regex.exec, regex.match, regex.search, regex.match_operator, regex.match_reversed |
| php | `call:explode` | string.split, string.lines |
| php | `call:str_pad` | string.pad_start, string.pad_end, string.center |
| php | `call:ord` | string.char_code, string.byte_index |
| php | `call:sprintf` | string.format, number.format_precise |
| php | `call:number_format` | string.format_number, string.format_grouped |
| php | `call:intval` | string.from_radix, math.truncate, type.to_int |
| php | `call:substr_replace` | string.insert_at, string.splice |
| php | `call:array_push` | array.push, collection.push |
| php | `call:array_pop` | array.pop, collection.pop |
| php | `call:array_slice` | array.slice, array.take, array.drop |
| php | `call:array_splice` | array.splice, array.clear, map.clear, array.insert |
| php | `call:array_merge` | array.concat, array.merge, map.merge, array.replace |
| php | `call:array_search` | array.index_of, map.key_of |
| php | `call:in_array` | array.includes, map.has_value, set.has |
| php | `call:array_reverse` | array.reverse, array.reverse_in_place |
| php | `call:sort` | array.sort_in_place, array.sort |
| php | `call:usort` | array.sort_by_comparator, array.sort_by |
| php | `call:array_map` | array.map, array.zip, array.map_other |
| php | `call:array_filter` | array.filter, array.compact, array.map_keys |
| php | `call:array_walk` | array.each, array.each_with_index, map.each, array.step_each, array.each_with_object |
| php | `call:array_keys` | array.keys, map.keys |
| php | `call:array_values` | array.values, map.values |
| php | `call:array_fill` | array.create, array.create_from_index, array.create_sized, buffer.create_sized |
| php | `call:min` | array.min, math.min |
| php | `call:max` | array.max, math.max |
| php | `call:array_sum` | array.sum, array.reduce_named |
| php | `call:current` | array.first, array.cursor |
| php | `call:end` | array.last, collection.peek |
| php | `call:range` | array.range, control.upto_list, control.step_list, range.create |
| php | `call:array_replace` | map.merge, map.assign |
| php | `call:array_column` | map.from_entries, array.column |
| php | `call:pow` | math.pow, math.cbrt |
| php | `call:log` | math.log2, math.log |
| php | `call:rand` | math.random, math.random_int |
| php | `call:mt_rand` | math.random, math.random_int, math.random_below |
| php | `call:fdiv` | math.float_division, number.rational |
| php | `call:floatval` | type.to_float, number.to_rational, number.box |
| php | `call:strval` | type.to_string, type.to_symbol, string.box |
| php | `call:boolval` | type.to_bool, bool.box |
| php | `call:get_debug_type` | type.name, type.class_name, type.class_of |
| php | `new:stdclass` | object.create, runtime.scope, task.lock, object.prototype, host.object, struct.anonymous |
| php | `call:call_user_func` | function.call, control.tap, runtime.evaluate_block, flow.catch, function.callable |
| php | `call:call_user_func_array` | function.apply, function.call_array |
| php | `call:var_export` | inspect.export, output.dump |
| php | `call:print_r` | inspect.export, output.dump |
| php | `new:exception` | exception.base, exception.aggregate, exception.fatal |
| php | `new:error` | exception.error, exception.name |
| php | `new:outofboundsexception` | exception.range, exception.index, exception.key |
| php | `new:underflowexception` | exception.range, exception.stop_iteration |
| php | `new:runtimeexception` | exception.runtime, exception.concurrency, exception.encoding, exception.io |
| php | `new:logicexception` | exception.logic, exception.frozen |
| php | `new:badfunctioncallexception` | exception.no_method, exception.not_implemented |
| php | `call:time` | time.now, date.timestamp, date.parse |
| php | `call:var_dump` | output.dump, debug.dump |
| php | `class:arrayobject` | class.array, class.string, class.number, class.float, class.map |
| php | `class:splobjectstorage` | class.array, class.set |
| php | `class:stdclass` | class.object, class.integer, class.regex, class.symbol, class.promise, class.interface, class.proxy |
| php | `new:dateinterval` | date.interval, date.difference |
| php | `call:date` | date.format, date.format_time |
| php | `method:send` | iterator.next, iterator.advance |
| js | `prop:length` | string.length, array.length, any.length, function.arity, buffer.length, collection.length |
| js | `method:toUpperCase` | string.upper, string.capitalize |
| js | `method:slice` | string.slice, any.slice, array.slice, array.take, array.drop |
| js | `method:indexOf` | string.index_of, any.index_of, array.index_of |
| js | `method:lastIndexOf` | string.last_index_of, array.last_index_of |
| js | `method:includes` | string.includes, any.includes, array.includes, path.match, collection.has |
| js | `method:replaceAll` | string.replace, regex.replace, regex.replace_callback, string.translate |
| js | `method:replace` | string.replace_first, regex.replace, regex.replace_callback |
| js | `method:test` | regex.test, regex.match_reversed |
| js | `method:search` | regex.search, regex.match_operator |
| js | `method:split` | regex.split, string.split, string.chars, string.lines |
| js | `call:String` | regex.quote, type.to_string, object.identity, string.box, string.recode, string.pack_values, path.basename, path.dirname, path.expand |
| js | `method:repeat` | string.repeat, string.random_bytes |
| js | `method:padStart` | string.pad_start, string.center |
| js | `method:at` | string.char_at, array.first, array.last, array.at, array.sample, array.cursor, collection.peek |
| js | `method:charCodeAt` | string.char_code, string.char_code_at, string.byte_index |
| js | `method:codePointAt` | string.char_code, string.char_code_at |
| js | `method:concat` | string.concat, string.insert_at, array.concat, array.merge, array.pad, string.splice, string.concat_many |
| js | `method:toString` | string.to_radix, string.to_hex, string.to_binary, string.to_octal, type.to_string, function.string |
| js | `call:parseInt` | string.from_radix, string.from_hex, string.from_binary, string.from_octal, type.to_int |
| js | `static:Number:parseInt` | string.from_radix, type.to_int |
| js | `method:join` | string.pack, array.join |
| js | `method:push` | array.push, array.product, collection.push |
| js | `method:pop` | array.pop, collection.pop |
| js | `method:splice` | array.splice, array.clear, array.insert |
| js | `method:sort` | array.sort_in_place, array.sort_by_comparator, array.sort_by |
| js | `method:toSorted` | array.sort, array.sort_by_comparator |
| js | `method:map` | array.map, array.map_other |
| js | `method:filter` | array.filter, array.reject, array.map_keys |
| js | `method:reduce` | array.reduce, array.each_with_object |
| js | `method:forEach` | array.each, array.each_with_index, map.each, array.step_each, array.walk_recursive |
| js | `method:find` | array.find, array.bsearch |
| js | `method:keys` | array.keys, map.keys |
| js | `method:values` | array.values, map.values |
| js | `method:entries` | array.entries, map.entries |
| js | `new:Array` | array.create_sized, array.create_empty, array.of |
| js | `call:Array` | array.create_sized, array.create_empty, array.of |
| js | `static:Array:from` | array.from, array.from_with, iterator.wrap |
| js | `method:has` | map.has_key, set.has |
| js | `new:Map` | map.create, map.from |
| js | `new:Object` | map.create, object.box |
| js | `new:WeakMap` | map.create, runtime.weak_map |
| js | `new:Set` | set.create, set.from |
| js | `static:Math:min` | math.min, number.gcd |
| js | `static:Math:imul` | math.to_fixed_width, math.multiply_int32 |
| js | `call:isFinite` | math.is_finite, type.is_numeric |
| js | `call:Number` | type.to_float, number.to_rational, number.box |
| js | `call:Boolean` | type.to_bool, bool.box |
| js | `static:Object:getPrototypeOf` | type.class_of, type.parent_class |
| js | `static:Reflect:has` | object.has_method, object.has_property |
| js | `static:Object:freeze` | object.freeze, object.identity_operation |
| js | `static:Object:seal` | object.freeze, object.identity_operation |
| js | `static:Object:preventExtensions` | object.freeze, object.identity_operation |
| js | `method:apply` | function.apply, function.call_array |
| js | `static:JSON:stringify` | json.encode, serialize.encode, inspect.export |
| js | `static:JSON:parse` | json.decode, serialize.decode |
| js | `new:Error` | exception.base, exception.error, exception.runtime, exception.stop_iteration, exception.not_implemented, exception.fatal, exception.concurrency, exception.encoding, exception.io |
| js | `new:TypeError` | exception.type, exception.argument_count, exception.no_method, exception.frozen |
| js | `new:RangeError` | exception.argument, exception.range, exception.index, exception.arithmetic, exception.division_by_zero |
| js | `new:ReferenceError` | exception.key, exception.name |
| js | `static:Date:now` | time.now, date.timestamp, date.parse |
| js | `static:performance:now` | time.now, time.monotonic |
| js | `static:console:log` | output.dump, debug.dump |
| js | `class:Number` | class.number, class.float, class.integer |
| js | `class:Object` | class.object, class.interface, class.proxy |
| js | `new:Uint8Array` | buffer.create_sized, buffer.from |
| js | `new:Int8Array` | buffer.create_sized, buffer.from |
| js | `new:Uint16Array` | buffer.create_sized, buffer.from |
| js | `new:Int16Array` | buffer.create_sized, buffer.from |
| js | `new:Uint32Array` | buffer.create_sized, buffer.from |
| js | `new:Int32Array` | buffer.create_sized, buffer.from |
| js | `new:Float32Array` | buffer.create_sized, buffer.from |
| js | `new:Float64Array` | buffer.create_sized, buffer.from |
| js | `new:Uint8ClampedArray` | buffer.create_sized, buffer.from |
| js | `new:BigInt64Array` | buffer.create_sized, buffer.from |
| js | `new:BigUint64Array` | buffer.create_sized, buffer.from |
| js | `method:next` | iterator.next, iterator.next_loose |
| ruby | `method:length` | string.length, array.length, any.length, map.count |
| ruby | `method:size` | string.length, array.length, any.length, map.count, constant.int_size, buffer.length, collection.length |
| ruby | `method:count` | array.length, string.count_substring, map.count, array.map_other |
| ruby | `method:slice` | string.substring, string.slice, string.char_at, any.slice, array.slice |
| ruby | `method:byteslice` | string.slice, string.recode |
| ruby | `method:index` | string.index_of, regex.search, any.index_of, array.index_of, array.find_index |
| ruby | `method:rindex` | string.last_index_of, array.last_index_of |
| ruby | `method:include?` | string.includes, any.includes, array.includes, map.has_key, set.has, collection.has |
| ruby | `method:gsub` | string.replace, regex.replace, regex.replace_callback |
| ruby | `method:sub` | string.replace_first, regex.replace, regex.replace_callback |
| ruby | `method:match` | regex.exec, regex.match |
| ruby | `method:split` | regex.split, string.split |
| ruby | `method:each_char` | string.chars, array.enumerate, string.each_part |
| ruby | `method:reverse` | string.reverse, array.reverse, any.reverse |
| ruby | `method:getbyte` | string.char_code_at, string.byte_index |
| ruby | `method:concat` | string.concat, array.concat, string.splice |
| ruby | `method:<<` | string.concat, array.push |
| ruby | `call:format` | string.format, number.format_precise |
| ruby | `method:%` | string.format, array.step |
| ruby | `method:to_s` | string.format_grouped, string.to_radix, string.to_hex, string.to_binary, string.to_octal, type.to_string, string.box, string.recode, symbol.key, symbol.description |
| ruby | `method:to_i` | string.from_radix, string.from_hex, string.from_binary, string.from_octal, type.to_int |
| ruby | `method:tr` | string.translate, string.recode |
| ruby | `method:unicode_normalize` | string.normalize, string.recode |
| ruby | `method:insert` | string.insert_at, array.insert |
| ruby | `method:empty?` | string.is_empty, any.is_empty |
| ruby | `method:unpack1` | string.base64_decode, string.recode |
| ruby | `method:push` | array.push, array.pad, collection.push |
| ruby | `method:pop` | array.pop, collection.pop |
| ruby | `method:prepend` | array.unshift, string.concat_many, object.identity_operation |
| ruby | `method:slice!` | array.splice, string.recode |
| ruby | `method:find_index` | array.index_of, array.find_index |
| ruby | `method:member?` | array.includes, map.has_key |
| ruby | `method:reverse!` | array.reverse_in_place, string.recode |
| ruby | `method:sort!` | array.sort_in_place, array.sort_by_comparator |
| ruby | `method:sort` | array.sort, array.sort_by_comparator |
| ruby | `method:map` | array.map, array.enumerate |
| ruby | `method:collect` | array.map, array.enumerate |
| ruby | `method:flat_map` | array.flat_map, array.enumerate, array.map_other |
| ruby | `method:select` | array.filter, array.enumerate, array.map_keys |
| ruby | `method:filter` | array.filter, array.enumerate |
| ruby | `method:reduce` | array.reduce, array.product, array.reduce_named |
| ruby | `method:inject` | array.reduce, array.reduce_named |
| ruby | `method:each` | array.each, map.each, array.enumerate, array.walk_recursive |
| ruby | `method:each_with_index` | array.each_with_index, array.entries, array.enumerate |
| ruby | `method:find` | array.find, array.enumerate |
| ruby | `method:detect` | array.find, array.enumerate |
| ruby | `method:any?` | array.some, array.any |
| ruby | `method:all?` | array.every, array.any |
| ruby | `method:each_index` | array.keys, array.enumerate, array.map_other |
| ruby | `method:to_a` | array.values, array.from, map.entries |
| ruby | `new:Array` | array.create, array.create_from_index, array.create_sized, array.create_empty, array.create_with, buffer.create_sized |
| ruby | `static:Array:new` | array.create, array.create_empty, array.create_with |
| ruby | `call:Array` | array.from, buffer.from, collection.wrap, iterator.wrap |
| ruby | `method:uniq` | array.unique, array.map_other |
| ruby | `method:min` | array.min, array.map_other |
| ruby | `method:max` | array.max, array.map_other |
| ruby | `method:sum` | array.sum, array.map_other, array.reduce_named |
| ruby | `method:first` | array.first, array.take, array.cursor |
| ruby | `method:last` | array.last, collection.peek |
| ruby | `method:fetch` | array.at, map.get, map.fetch_with |
| ruby | `method:join` | array.join, task.value |
| ruby | `method:each_slice` | array.chunk, array.each_in_groups |
| ruby | `method:difference` | array.difference, set.union |
| ruby | `method:intersection` | array.intersection, set.union |
| ruby | `method:clear` | array.clear, map.clear |
| ruby | `method:each_key` | map.keys, array.map_other |
| ruby | `method:each_value` | map.values, array.map_other |
| ruby | `method:delete` | map.delete, string.recode |
| ruby | `method:each_pair` | map.entries, map.each |
| ruby | `method:to_h` | map.from_entries, array.map_other |
| ruby | `new:Hash` | map.create, map.create_with |
| ruby | `static:Hash:new` | map.create, map.create_with |
| ruby | `new:Set` | set.create, set.from |
| ruby | `static:Math:sqrt` | math.sqrt, constant.sqrt2 |
| ruby | `static:Math:log` | math.log, constant.ln2, constant.ln10 |
| ruby | `call:rand` | math.random, math.random_below |
| ruby | `static:Random:rand` | math.random, math.random_below |
| ruby | `call:srand` | math.random_seed, runtime.configure |
| ruby | `method:to_str` | type.to_string, string.recode |
| ruby | `method:respond_to?` | type.is_callable, object.has_method |
| ruby | `method:freeze` | object.freeze, object.identity_operation |
| ruby | `method:frozen?` | object.is_frozen, reflect.defined |
| ruby | `new:Object` | object.create, runtime.scope, task.lock, object.prototype, host.object, struct.anonymous |
| ruby | `method:call` | function.call, function.call_with_receiver, function.callable |
| ruby | `method:times` | control.times, control.times_list |
| ruby | `method:upto` | control.upto, control.upto_list |
| ruby | `method:downto` | control.downto, control.upto_list |
| ruby | `method:inspect` | inspect.export, function.string |
| ruby | `new:StandardError` | exception.base, exception.aggregate, exception.fatal |
| ruby | `static:StandardError:new` | exception.base, exception.aggregate, exception.fatal |
| ruby | `new:ArgumentError` | exception.argument, exception.argument_count |
| ruby | `static:ArgumentError:new` | exception.argument, exception.argument_count |
| ruby | `new:RuntimeError` | exception.runtime, exception.logic, exception.concurrency |
| ruby | `static:RuntimeError:new` | exception.runtime, exception.logic, exception.concurrency |
| ruby | `static:Time:now` | time.now, date.create |
| ruby | `call:p` | output.dump, debug.dump |
| ruby | `constant:Math::E` | constant.e, constant.math_other |
| ruby | `class:Enumerator` | class.array, class.generator |
| ruby | `class:Object` | class.object, class.interface, class.proxy |
| ruby | `method:step` | control.step, control.step_list, array.step, array.step_each |
| ruby | `method:reject` | array.enumerate, array.reject |
| ruby | `method:each_entry` | array.enumerate, array.map_other, iterator.view |
| ruby | `method:lazy` | array.enumerate, iterator.view |
| ruby | `method:to_enum` | array.enumerate, iterator.view |
| ruby | `method:sort_by` | array.enumerate, array.sort_by |
| ruby | `method:group_by` | array.enumerate, array.map_other |
| ruby | `method:min_by` | array.enumerate, array.map_other |
| ruby | `method:max_by` | array.enumerate, array.map_other |
| ruby | `method:find_all` | array.enumerate, array.map_other |
| ruby | `method:partition` | array.enumerate, array.map_other |
| ruby | `method:delete_if` | array.enumerate, array.reject |
| ruby | `method:chunk_while` | array.enumerate, array.map_other |
| ruby | `method:none?` | array.map_other, array.any |
| ruby | `method:one?` | array.map_other, array.any |
| ruby | `method:minmax` | array.map_other, array.minmax |
| ruby | `method:replace` | array.replace, string.recode |
| ruby | `method:=~` | regex.match_operator, regex.match_reversed |
| ruby | `method:===` | regex.match_reversed, function.callable, object.equal |
| ruby | `call:omit` | runtime.configure, harness.attempt |
| ruby | `call:flunk` | runtime.configure, harness.attempt |
| ruby | `call:assert_file` | runtime.configure, harness.attempt |
| ruby | `call:assert_nothing_raised` | runtime.configure, harness.attempt |
| ruby | `call:assert_raise` | runtime.configure, harness.attempt |
| ruby | `call:assert_raises` | runtime.configure, harness.attempt |
| ruby | `call:assert_raise_with_message` | runtime.configure, harness.attempt |
| ruby | `call:assert_warning` | runtime.configure, harness.attempt |
| ruby | `call:assert_warn` | runtime.configure, harness.attempt |
| ruby | `call:assert_throw` | runtime.configure, harness.attempt |
| ruby | `call:assert_deprecated_warn` | runtime.configure, harness.attempt |
| ruby | `call:assert_in_out_err` | runtime.configure, harness.attempt |
| ruby | `call:assert_separately` | runtime.configure, harness.attempt |
| ruby | `call:assert_ruby_status` | runtime.configure, harness.attempt |
| ruby | `call:assert_normal_exit` | runtime.configure, harness.attempt |
| ruby | `call:assert_no_memory_leak` | runtime.configure, harness.attempt |
| ruby | `call:assert_performance_warning` | runtime.configure, harness.attempt |
| ruby | `call:assert_deprecated_warning` | runtime.configure, harness.attempt |
| ruby | `call:capture_output` | runtime.configure, harness.attempt |
| ruby | `call:refute_warning` | runtime.configure, harness.attempt |
| ruby | `call:silent_warning` | runtime.configure, harness.attempt |
| ruby | `call:suppress_warning` | runtime.configure, harness.attempt |
| ruby | `call:ruby_exe` | runtime.configure, harness.attempt |
| ruby | `call:complain` | runtime.configure, harness.attempt |
| ruby | `call:pend` | runtime.configure, harness.attempt |
| ruby | `call:skip` | runtime.configure, harness.attempt |
| ruby | `call:assert_syntax_error` | runtime.configure, harness.attempt |
| ruby | `call:assert_valid_syntax` | runtime.configure, harness.attempt |
| ruby | `call:guard` | runtime.configure, harness.attempt |
| ruby | `call:ruby_version_is` | runtime.configure, harness.attempt |
| ruby | `call:platform_is` | runtime.configure, harness.attempt |
| ruby | `call:it` | runtime.configure, harness.attempt |
| ruby | `call:describe` | runtime.configure, harness.attempt |
| ruby | `call:context` | runtime.configure, harness.attempt |
| ruby | `call:before` | runtime.configure, harness.attempt |
| ruby | `call:after` | runtime.configure, harness.attempt |
| ruby | `method:raise` | harness.attempt, harness.identity |
| ruby | `method:instance_eval` | runtime.evaluate, runtime.evaluate_block |
| ruby | `method:class_eval` | runtime.evaluate, runtime.evaluate_block |
| ruby | `method:module_eval` | runtime.evaluate, runtime.evaluate_block |
