import re
import sys
from collections import namedtuple

from lifting import base
from nodes.program import Program, Seq

BUILTIN_FUNCTIONS = frozenset("""
_ abs acos acosh addcslashes addslashes array_all array_any array_change_key_case array_chunk
array_column array_combine array_count_values array_diff array_diff_assoc array_diff_key
array_diff_uassoc array_diff_ukey array_fill array_fill_keys array_filter array_find
array_find_key array_first array_flip array_intersect array_intersect_assoc array_intersect_key
array_intersect_uassoc array_intersect_ukey array_is_list array_key_exists array_key_first
array_key_last array_keys array_last array_map array_merge array_merge_recursive array_multisort
array_pad array_pop array_product array_push array_rand array_reduce array_replace
array_replace_recursive array_reverse array_search array_shift array_slice array_splice array_sum
array_udiff array_udiff_assoc array_udiff_uassoc array_uintersect array_uintersect_assoc
array_uintersect_uassoc array_unique array_unshift array_values array_walk array_walk_recursive
arsort asin asinh asort assert assert_options atan atan2 atanh base64_decode base64_encode
base_convert basename bin2hex bind_textdomain_codeset bindec bindtextdomain boolval
cal_days_in_month cal_from_jd cal_info cal_to_jd call_user_func call_user_func_array ceil chdir
checkdate checkdnsrr chgrp chmod chop chown chr chroot chunk_split clamp class_alias class_exists
class_implements class_parents class_uses clearstatcache cli_get_process_title
cli_set_process_title closedir closelog compact connection_aborted connection_status constant
convert_uudecode convert_uuencode copy cos cosh count count_chars crc32 crypt ctype_alnum
ctype_alpha ctype_cntrl ctype_digit ctype_graph ctype_lower ctype_print ctype_punct ctype_space
ctype_upper ctype_xdigit current date date_add date_create date_create_from_format
date_create_immutable date_create_immutable_from_format date_date_set date_default_timezone_get
date_default_timezone_set date_diff date_format date_get_last_errors
date_interval_create_from_date_string date_interval_format date_isodate_set date_modify
date_offset_get date_parse date_parse_from_format date_sub date_sun_info date_sunrise date_sunset
date_time_set date_timestamp_get date_timestamp_set date_timezone_get date_timezone_set dcgettext
dcngettext debug_backtrace debug_print_backtrace debug_zval_dump decbin dechex decoct define
defined deg2rad dgettext dir dirname disk_free_space disk_total_space diskfreespace dl dngettext
dns_check_record dns_get_mx dns_get_record doubleval easter_date easter_days end enum_exists
error_clear_last error_get_last error_log error_reporting escapeshellarg escapeshellcmd exec exp
explode expm1 extension_loaded extract fclose fdatasync fdiv feof fflush fgetc fgetcsv fgets file
file_exists file_get_contents file_put_contents fileatime filectime filegroup fileinode filemtime
fileowner fileperms filesize filetype filter_has_var filter_id filter_input filter_input_array
filter_list filter_var filter_var_array floatval flock floor flush fmod fnmatch fopen
forward_static_call forward_static_call_array fpassthru fprintf fputcsv fputs fread frenchtojd
fscanf fseek fsockopen fstat fsync ftell ftok ftruncate func_get_arg func_get_args func_num_args
function_exists fwrite gc_collect_cycles gc_disable gc_enable gc_enabled gc_mem_caches gc_status
get_browser get_called_class get_cfg_var get_class get_class_methods get_class_vars
get_current_user get_debug_type get_declared_classes get_declared_interfaces get_declared_traits
get_defined_constants get_defined_functions get_defined_vars get_error_handler
get_exception_handler get_extension_funcs get_headers get_html_translation_table get_include_path
get_included_files get_loaded_extensions get_mangled_object_vars get_meta_tags get_object_vars
get_parent_class get_required_files get_resource_id get_resource_type get_resources getcwd getdate
getenv gethostbyaddr gethostbyname gethostbynamel gethostname getimagesize getimagesizefromstring
getlastmod getmxrr getmygid getmyinode getmypid getmyuid getopt getprotobyname getprotobynumber
getrusage getservbyname getservbyport gettext gettimeofday gettype glob gmdate gmmktime gmstrftime
gregoriantojd gzclose gzcompress gzdecode gzdeflate gzencode gzeof gzfile gzgetc gzgets gzinflate
gzopen gzpassthru gzputs gzread gzrewind gzseek gztell gzuncompress gzwrite hash hash_algos
hash_copy hash_equals hash_file hash_final hash_hkdf hash_hmac hash_hmac_algos hash_hmac_file
hash_init hash_pbkdf2 hash_update hash_update_file hash_update_stream header
header_register_callback header_remove headers_list headers_sent hebrev hex2bin hexdec
highlight_file highlight_string hrtime html_entity_decode htmlentities htmlspecialchars
htmlspecialchars_decode http_build_query http_get_last_response_headers http_response_code hypot
iconv idate ignore_user_abort image_type_to_extension image_type_to_mime_type implode in_array
inet_ntop inet_pton ini_alter ini_get ini_get_all ini_parse_quantity ini_restore ini_set intdiv
interface_exists intval ip2long iptcembed iptcparse is_a is_array is_bool is_callable is_countable
is_dir is_double is_executable is_file is_finite is_float is_infinite is_int is_integer
is_iterable is_link is_long is_nan is_null is_numeric is_object is_readable is_resource is_scalar
is_string is_subclass_of is_uploaded_file is_writable is_writeable iterator_apply iterator_count
iterator_to_array jddayofweek jdmonthname jdtofrench jdtogregorian jdtojewish jdtojulian jdtounix
jewishtojd join json_decode json_encode json_last_error json_last_error_msg json_validate
juliantojd key key_exists krsort ksort lcfirst lchgrp lchown levenshtein link linkinfo localeconv
localtime log log10 log1p long2ip lstat ltrim mail max mb_check_encoding mb_chr mb_convert_case
mb_convert_encoding mb_convert_kana mb_convert_variables mb_decode_mimeheader
mb_decode_numericentity mb_detect_encoding mb_detect_order mb_encode_mimeheader
mb_encode_numericentity mb_encoding_aliases mb_ereg mb_ereg_match mb_ereg_replace
mb_ereg_replace_callback mb_ereg_search mb_ereg_search_getpos mb_ereg_search_getregs
mb_ereg_search_init mb_ereg_search_pos mb_ereg_search_regs mb_ereg_search_setpos mb_eregi
mb_eregi_replace mb_get_info mb_http_input mb_http_output mb_internal_encoding mb_language
mb_lcfirst mb_list_encodings mb_ltrim mb_ord mb_output_handler mb_parse_str mb_preferred_mime_name
mb_regex_encoding mb_regex_set_options mb_rtrim mb_scrub mb_send_mail mb_split mb_str_pad
mb_str_split mb_strcut mb_strimwidth mb_stripos mb_stristr mb_strlen mb_strpos mb_strrchr
mb_strrichr mb_strripos mb_strrpos mb_strstr mb_strtolower mb_strtoupper mb_strwidth
mb_substitute_character mb_substr mb_substr_count mb_trim mb_ucfirst md5 md5_file
memory_get_peak_usage memory_get_usage memory_reset_peak_usage metaphone method_exists mhash
mhash_count mhash_get_block_size mhash_get_hash_name mhash_keygen_s2k microtime mime_content_type
min mkdir mktime move_uploaded_file natcasesort natsort net_get_interfaces next ngettext nl2br
nl_langinfo number_format ob_clean ob_end_clean ob_end_flush ob_flush ob_get_clean ob_get_contents
ob_get_flush ob_get_length ob_get_level ob_get_status ob_implicit_flush ob_list_handlers ob_start
octdec opendir openlog ord output_add_rewrite_var output_reset_rewrite_vars pack parse_ini_file
parse_ini_string parse_str parse_url passthru password_algos password_get_info password_hash
password_needs_rehash password_verify pathinfo pclose pdo_drivers pfsockopen php_ini_loaded_file
php_ini_scanned_files php_sapi_name php_strip_whitespace php_uname phpcredits phpinfo phpversion
pi popen pos pow preg_filter preg_grep preg_last_error preg_last_error_msg preg_match
preg_match_all preg_quote preg_replace preg_replace_callback preg_replace_callback_array
preg_split prev print_r printf proc_close proc_get_status proc_nice proc_open proc_terminate
property_exists putenv quoted_printable_decode quoted_printable_encode quotemeta rad2deg
random_bytes random_int range rawurldecode rawurlencode readdir readfile readgzfile readline
readlink realpath realpath_cache_get realpath_cache_size register_shutdown_function
register_tick_function rename request_parse_body reset restore_error_handler
restore_exception_handler rewind rewinddir rmdir round rsort rtrim scandir serialize
set_error_handler set_exception_handler set_file_buffer set_include_path set_time_limit setcookie
setlocale setrawcookie settype sha1 sha1_file shell_exec show_source shuffle similar_text sin sinh
sizeof sleep socket_get_status socket_set_blocking socket_set_timeout sort soundex spl_autoload
spl_autoload_call spl_autoload_extensions spl_autoload_functions spl_autoload_register
spl_autoload_unregister spl_classes spl_object_hash spl_object_id sprintf sqrt sscanf stat
str_contains str_decrement str_ends_with str_getcsv str_increment str_ireplace str_pad str_repeat
str_replace str_rot13 str_shuffle str_split str_starts_with str_word_count strcasecmp strchr
strcmp strcoll strcspn stream_bucket_append stream_bucket_make_writeable stream_bucket_new
stream_bucket_prepend stream_context_create stream_context_get_default stream_context_get_options
stream_context_get_params stream_context_set_default stream_context_set_option
stream_context_set_params stream_copy_to_stream stream_filter_append stream_filter_prepend
stream_filter_register stream_filter_remove stream_get_contents stream_get_filters stream_get_line
stream_get_meta_data stream_get_transports stream_get_wrappers stream_is_local stream_isatty
stream_register_wrapper stream_resolve_include_path stream_select stream_set_blocking
stream_set_chunk_size stream_set_read_buffer stream_set_timeout stream_set_write_buffer
stream_socket_accept stream_socket_client stream_socket_enable_crypto stream_socket_get_name
stream_socket_pair stream_socket_recvfrom stream_socket_sendto stream_socket_server
stream_socket_shutdown stream_supports_lock stream_wrapper_register stream_wrapper_restore
stream_wrapper_unregister strftime strip_tags stripcslashes stripos stripslashes stristr strlen
strnatcasecmp strnatcmp strncasecmp strncmp strpbrk strpos strptime strrchr strrev strripos
strrpos strspn strstr strtok strtolower strtotime strtoupper strtr strval substr substr_compare
substr_count substr_replace symlink sys_get_temp_dir sys_getloadavg syslog system tan tanh tempnam
textdomain time time_nanosleep time_sleep_until timezone_abbreviations_list
timezone_identifiers_list timezone_location_get timezone_name_from_abbr timezone_name_get
timezone_offset_get timezone_open timezone_transitions_get timezone_version_get tmpfile touch
trait_exists trigger_error trim uasort ucfirst ucwords uksort umask uniqid unixtojd unlink unpack
unregister_tick_function unserialize urldecode urlencode user_error usleep usort utf8_decode
utf8_encode var_dump var_export version_compare vfprintf vprintf vsprintf wordwrap zend_version
zlib_decode zlib_encode zlib_get_coding_type
""".split())

BUILTIN_CLASSES = frozenset("""
addressinfo allowdynamicproperties appenditerator argumentcounterror arithmeticerror arrayaccess
arrayiterator arrayobject assertionerror attribute backedenum badfunctioncallexception
badmethodcallexception cachingiterator callbackfilteriterator closedgeneratorexception closure
compileerror countable domattr domcdatasection domcharacterdata domchildnode domcomment
domdocument domdocumentfragment domdocumenttype domelement domentity domentityreference
domexception domimplementation domnamespacenode domnamednodemap domnode domnodelist domnotation
domparentnode domprocessinginstruction domtext domxpath dateinterval dateperiod datetime
datetimeimmutable datetimeinterface datetimezone deflatecontext directory directoryiterator
divisionbyzeroerror domainexception emptyiterator error errorexception exception ffi fiber
fibererror filesystemiterator filteriterator generator globiterator hashcontext infiniteiterator
inflatecontext internaliterator invalidargumentexception iterator iteratoraggregate
iteratoriterator jsonexception jsonserializable lengthexception libxmlerror limititerator
logicexception multipleiterator norewinditerator opensslasymmetrickey opensslcertificate
opensslcertificatesigningrequest outofboundsexception outofrangeexception outeriterator
overflowexception pdo pdoexception pdorow pdostatement parentiterator parseerror phar phardata
pharexception pharfileinfo phptoken rangeexception recursivearrayiterator recursivecachingiterator
recursivecallbackfilteriterator recursivedirectoryiterator recursivefilteriterator
recursiveiterator recursiveiteratoriterator recursiveregexiterator recursivetreeiterator
reflection reflectionattribute reflectionclass reflectionclassconstant reflectionenum
reflectionenumbackedcase reflectionenumunitcase reflectionexception reflectionextension
reflectionfiber reflectionfunction reflectionfunctionabstract reflectiongenerator
reflectionintersectiontype reflectionmethod reflectionnamedtype reflectionobject
reflectionparameter reflectionproperty reflectionreference reflectiontype reflectionuniontype
reflectionzendextension reflector regexiterator returntypewillchange runtimeexception
seekableiterator sensitiveparameter sensitiveparametervalue serializable sessionhandler
sessionhandlerinterface sessionidinterface sessionupdatetimestamphandlerinterface shmop
simplexmlelement simplexmliterator socket sodiumexception spldoublylinkedlist splfileinfo
splfileobject splfixedarray splheap splmaxheap splminheap splobjectstorage splobserver
splpriorityqueue splqueue splstack splsubject spltempfileobject stringable sysvmessagequeue
sysvsemaphore sysvsharedmemory throwable traversable typeerror underflowexception
unexpectedvalueexception unhandledmatcherror unitenum valueerror weakmap weakreference xmlparser
xmlreader xmlwriter xsltprocessor __php_incomplete_class finfo php_user_filter stdclass override
deprecated delayedtargetvalidation nodiscard
""".split())

UNEXTENDABLE = frozenset("""
addressinfo allowdynamicproperties arrayaccess attribute backedenum closure countable domchildnode
domexception domparentnode datetimeinterface deflatecontext ffi fiber fibererror generator
hashcontext inflatecontext internaliterator iterator iteratoraggregate jsonserializable
opensslasymmetrickey opensslcertificate opensslcertificatesigningrequest outeriterator pdorow
recursiveiterator reflectionfiber reflectiongenerator reflectionreference reflector
returntypewillchange seekableiterator sensitiveparameter sensitiveparametervalue serializable
sessionhandlerinterface sessionidinterface sessionupdatetimestamphandlerinterface shmop socket
splobserver splsubject stringable sysvmessagequeue sysvsemaphore sysvsharedmemory throwable
traversable unitenum weakmap weakreference xmlparser __php_incomplete_class
""".split())

EXTENSION_FUNCTION = re.compile(
    r"(?:openssl|sodium|socket|ftp|posix|pcntl|xml|sem|shm|msg|shmop|iconv|exif|readline|session|libxml|"
    r"xmlwriter|utf8|curl|mysqli|pg|sqlite|opcache|token|finfo|deflate|inflate|dom|simplexml|bc|gmp|"
    r"zend_test)_")
RESERVED = frozenset("""
__halt_compiler abstract and array as break callable case catch class clone const continue declare
default do echo else elseif empty enddeclare endfor endforeach endif endswitch endwhile eval exit die
extends final finally fn for foreach function global goto if implements include include_once
instanceof insteadof interface isset list match namespace new or print private protected public
readonly require require_once return static switch throw trait try unset use var while xor yield
__class__ __dir__ __file__ __function__ __line__ __method__ __namespace__ __trait__ __property__
""".split())
RESERVED_CLASSES = RESERVED | frozenset(
    "self parent bool int float string true false null void iterable object mixed never enum "
    "resource numeric".split())
RESERVED_FUNCTIONS = RESERVED | {"__autoload"}
HELPERS = frozenset("__assert __instanceof __clone __throwable __caught __thrown __ushr __str __iter "
                    "__fields __const __key __classname __newable __prop_store "
                    "__send __repeat __number".split())
CONSTRUCTS = {"exit": (0, 1), "die": (0, 1), "eval": (1, 1), "include": (1, 1), "print": (1, 1),
              "include_once": (1, 1), "require": (1, 1), "require_once": (1, 1), "empty": (1, 1)}
MAGIC_ARITY = {"__get": 1, "__set": 2, "__isset": 1, "__unset": 1, "__call": 2, "__callstatic": 2,
               "__tostring": 0, "__debuginfo": 0, "__serialize": 0, "__unserialize": 1,
               "__set_state": 1, "__sleep": 0, "__wakeup": 0, "__clone": 0, "__destruct": 0}
FIXED_RULES = ("final", "static", "ref")
MAGIC_STATIC = ("__callstatic", "__set_state")
THROWABLE_FINAL = frozenset("getmessage getcode getprevious getfile getline gettrace gettraceasstring "
                            "__clone".split())
RIGID_METHODS = {name: dict(item.rsplit(":", 1) for item in methods.split())
                 for row in re.sub(r"\n +", " ", """
exception error compileerror parseerror typeerror argumentcounterror valueerror arithmeticerror
    divisionbyzeroerror unhandledmatcherror closedgeneratorexception jsonexception
    reflectionexception logicexception badfunctioncallexception badmethodcallexception
    domainexception invalidargumentexception lengthexception outofrangeexception runtimeexception
    outofboundsexception overflowexception rangeexception underflowexception
    unexpectedvalueexception assertionerror sodiumexception pdoexception pharexception =
    getcode:final getfile:final getline:final getmessage:final getprevious:final gettrace:final
    gettraceasstring:final
errorexception = getcode:final getfile:final getline:final getmessage:final getprevious:final
    getseverity:final gettrace:final gettraceasstring:final
datetime = __serialize:array __set_state:static __unserialize:void createfromformat:static
    createfromimmutable:static createfrominterface:final getlasterrors:static
datetimeimmutable = __serialize:array __set_state:static __unserialize:void
    createfromformat:static createfrominterface:final createfrommutable:static
    getlasterrors:static
datetimezone = __serialize:array __set_state:static __unserialize:void listabbreviations:static
    listidentifiers:static
dateinterval = __serialize:array __set_state:static __unserialize:void createfromdatestring:static
dateperiod = __serialize:array __set_state:static __unserialize:void getiterator:Iterator
reflection = getmodifiernames:static
reflectionfunctionabstract = getattributes:array getclosureusedvariables:array
    gettentativereturntype:?ReflectionType hastentativereturntype:bool
reflectionfunction = getattributes:array getclosureusedvariables:array
    gettentativereturntype:?ReflectionType hastentativereturntype:bool isanonymous:bool
reflectionparameter = getattributes:array ispromoted:bool
reflectionuniontype reflectionintersectiontype = gettypes:array
reflectionmethod = getattributes:array getclosureusedvariables:array
    gettentativereturntype:?ReflectionType hasprototype:bool hastentativereturntype:bool
reflectionclass reflectionobject = getattributes:array isenum:bool isreadonly:bool
reflectionproperty = getattributes:array hasdefaultvalue:bool ispromoted:bool isreadonly:bool
reflectionclassconstant = getattributes:array isenumcase:bool isfinal:bool
reflectionattribute = getarguments:array getname:string gettarget:int isrepeated:bool
    newinstance:object
reflectionenum = getattributes:array getbackingtype:?ReflectionNamedType
    getcase:ReflectionEnumUnitCase getcases:array hascase:bool isbacked:bool isenum:bool
    isreadonly:bool
reflectionenumunitcase = getattributes:array getenum:ReflectionEnum getvalue:UnitEnum
    isenumcase:bool isfinal:bool
reflectionenumbackedcase = getattributes:array getbackingvalue:string|int getenum:ReflectionEnum
    getvalue:UnitEnum isenumcase:bool isfinal:bool
splfileobject spltempfileobject = flock:ref fscanf:ref
splfixedarray = __serialize:array __unserialize:void fromarray:static getiterator:Iterator
    jsonserialize:array
php_user_filter = filter:ref
pdo = getavailabledrivers:static
pdostatement = bindcolumn:ref bindparam:ref getiterator:Iterator
domnode domnamespacenode domattr domdocumenttype domnotation domentity domentityreference
    domprocessinginstruction = __sleep:array __wakeup:void
domdocumentfragment domdocument = __sleep:array __wakeup:void append:void prepend:void
domnodelist domnamednodemap = getiterator:Iterator
domcharacterdata domtext domcomment domcdatasection = __sleep:array __wakeup:void after:void
    before:void remove:void replacewith:void
domelement = __sleep:array __wakeup:void after:void append:void before:void prepend:void
    remove:void replacewith:void
phar phardata = apiversion:final cancompress:final canwrite:final createdefaultstub:final
    getsupportedcompression:final getsupportedsignatures:final interceptfilefuncs:final
    isvalidpharfilename:final loadphar:final mapphar:final mount:final mungserver:final
    running:final unlinkarchive:final webphar:final
phptoken = gettokenname:?string is:bool isignorable:bool tokenize:final
xmlreader = open:static xml:static
""").strip().split("\n")
                 for names, methods in [row.split(" = ")] for name in names.split()}
INTERFACE_METHODS = {
    "arrayaccess": {"offsetget": 1, "offsetset": 2, "offsetexists": 1, "offsetunset": 1},
    "iterator": {"current": 0, "key": 0, "next": 0, "rewind": 0, "valid": 0},
    "iteratoraggregate": {"getiterator": 0}, "countable": {"count": 0},
    "jsonserializable": {"jsonserialize": 0}, "stringable": {"__tostring": 0},
    "serializable": {"serialize": 0, "unserialize": 1}, "splobserver": {"update": 1},
    "splsubject": {"attach": 1, "detach": 1, "notify": 0},
}
INTERFACE_METHODS["outeriterator"] = {**INTERFACE_METHODS["iterator"], "getinneriterator": 0}
INTERFACE_METHODS["seekableiterator"] = {**INTERFACE_METHODS["iterator"], "seek": 1}
INTERFACE_METHODS["recursiveiterator"] = {**INTERFACE_METHODS["iterator"], "haschildren": 0,
                                          "getchildren": 0}
ABSTRACT_PARENTS = {"filteriterator": "accept", "recursivefilteriterator": "accept", "splheap": "compare",
                    "reflectionfunctionabstract": "__tostring"}
FOREIGN_CLASSES = {
    "Object": "stdClass", "BasicObject": "stdClass", "Map": "ArrayObject", "Set": "ArrayObject",
    "Array": "ArrayObject", "Hash": "ArrayObject", "WeakMap": "WeakMap",
    "Error": "Error", "Exception": "Exception", "StandardError": "Exception",
    "ScriptError": "Error", "RuntimeError": "RuntimeException",
    "ArgumentError": "InvalidArgumentException", "TypeError": "TypeError",
    "RangeError": "RangeException", "SyntaxError": "ParseError", "ReferenceError": "Error",
    "ZeroDivisionError": "DivisionByZeroError", "IndexError": "OutOfBoundsException",
    "KeyError": "OutOfBoundsException", "NameError": "Error", "NoMethodError": "Error",
    "NotImplementedError": "LogicException", "StopIteration": "OutOfBoundsException",
    "FloatDomainError": "RangeException", "FrozenError": "RuntimeException",
}
FOREIGN_CATCHES = {"Exception": "Throwable", "StandardError": "Throwable", "Error": "Throwable",
                   "Object": "Throwable"}
FOREIGN_CONSTANTS = {
    "Float::MAX": "PHP_FLOAT_MAX", "Float::MIN": "PHP_FLOAT_MIN", "Float::EPSILON": "PHP_FLOAT_EPSILON",
    "Float::NAN": "NAN", "Float::INFINITY": "INF", "Float::DIG": "PHP_FLOAT_DIG",
    "Math::PI": "M_PI", "Math::E": "M_E", "RUBY_VERSION": "PHP_VERSION",
    "RUBY_PLATFORM": "PHP_OS", "Infinity": "INF", "NaN": "NAN",
}
CHARACTERS = {"?": "_p", "!": "_bang", "=": "_set", "$": "_S", "\\": "_"}
OPERATORS = {
    "add": "+", "sub": "-", "mul": "*", "div": "/", "mod": "%", "pow": "**", "concat": ".",
    "eq": "==", "ne": "!=", "strict_eq": "===", "strict_ne": "!==", "lt": "<", "le": "<=",
    "gt": ">", "ge": ">=", "cmp": "<=>", "and": "&&", "or": "||", "xor": "xor",
    "bit_and": "&", "bit_or": "|", "bit_xor": "^", "shl": "<<", "shr": ">>", "ushr": ">>",
    "coalesce": "??", "not": "!", "bit_not": "~", "neg": "-", "pos": "+",
    "pre_inc": "++", "pre_dec": "--", "post_inc": "++", "post_dec": "--",
}
EXPANDED = ("and", "or", "ushr")
SPECIAL_TEXT = {
    "INT_MAX": "PHP_INT_MAX", "INT_MIN": "PHP_INT_MIN", "FLOAT_MAX": "PHP_FLOAT_MAX",
    "FLOAT_EPSILON": "PHP_FLOAT_EPSILON", "NAN": "NAN", "INF": "INF", "NEG_INF": "-INF",
    "NEG_ZERO": "-0.0", "EMPTY_STR": "''", "HUGE_STR": 'str_repeat("A", 65536)', "NULL": "null",
    "TRUE": "true", "FALSE": "false", "EMPTY_ARRAY": "[]",
}
SPECIAL_TYPES = {
    "INT_MAX": "int", "INT_MIN": "int", "FLOAT_MAX": "float", "FLOAT_EPSILON": "float",
    "NAN": "float", "INF": "float", "NEG_INF": "float", "NEG_ZERO": "float", "EMPTY_STR": "string",
    "HUGE_STR": "string", "NULL": "null", "TRUE": "bool", "FALSE": "bool", "EMPTY_ARRAY": "array",
}
STRING_CALLS = frozenset("""
implode join strval strtolower strtoupper mb_strtolower mb_strtoupper ucfirst lcfirst ucwords trim ltrim
rtrim chop strrev str_repeat str_pad substr mb_substr sprintf vsprintf number_format chr dechex decbin
decoct pack bin2hex md5 sha1 nl2br wordwrap strtr addslashes gettype get_debug_type
""".split())
CASTS = {"int": "int", "float": "float", "str": "string", "bool": "bool", "array": "array",
         "object": "object"}
BUILTIN_TYPES = frozenset("int float string bool array callable iterable object mixed".split())
UNTYPED = frozenset("false true void never null self parent static".split())
ESCAPES = {10: "\\n", 13: "\\r", 9: "\\t", 34: '\\"', 36: "\\$", 92: "\\\\"}
VARIABLE = re.compile(r"\$v\d+\Z")
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
CLASS_VALUE = re.compile(r"([A-Za-z_][A-Za-z0-9_\\]*)::class\Z")
TOKENS = re.compile(
    r"""(?P<text>'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`"""
    r"""|<<<[ \t]*(?P<quote>['"]?)(?P<mark>[A-Za-z_]\w*)(?P=quote)\r?\n(?:.*?\n)?[ \t]*(?P=mark)\b)"""
    r"""|//[^\n]*|\#(?!\[)[^\n]*|/\*.*?\*/""", re.S)
DECLARES = re.compile(r"(?<!:)(?<!\$)(?<!>)\b(?:(?<!new )class|interface|trait|enum|function(?:\s*&)?)"
                      r"\s+(?!extends\b|implements\b)[A-Za-z_]", re.I)
SELF_CONTAINED = re.compile(r"(?<!\$)(?<!->)(?<!::)\b(?:new\s+class\b|function\s*&?\s*\()", re.I)
INNER_SCOPE = re.compile(r"(?<!\$)(?<!->)(?<!::)\b(?:function|fn|class)\b", re.I)
MISPLACED = re.compile(r"(?<!\$)(?<!->)(?<!::)\b(?:break|continue|goto|namespace|declare|const|"
                       r"use|__halt_compiler|default|case)\b|\$this\s*=(?!=)|\$GLOBALS\s*=(?!=)|^\s*\w+\s*:(?!:)",
                       re.I | re.M)
UNREADABLE = re.compile(r"\breturn\b[^;]*[\w\])}]\s*\[\s*\]\s*(?:;|\Z)", re.I)
APPEND_VALUE = re.compile(r"[\w\])}]\s*\[\s*\]\s*\Z")
YIELDS = re.compile(r"(?<!\$)(?<!->)(?<!::)\byield\b", re.I)
SCOPED = re.compile(r"(?<!\$)(?<!->)\b(self|parent|static)\s*::|\bnew\s+(self|parent|static)\b", re.I)
STATIC_VARIABLE = re.compile(r"(?<!\$)(?<!->)(?<!::)\bstatic\s+\$", re.I)
PRELUDE = """<?php
define('__HUGE_STR', str_repeat("A", 65536));
class __Thrown extends \\Exception {
    public $value = null;
}
function __throwable($value) {
    if ($value instanceof \\Throwable) {
        return $value;
    }
    $wrapped = new __Thrown(\\is_scalar($value) ? (string) $value : \\get_debug_type($value));
    $wrapped->value = $value;
    return $wrapped;
}
function __caught($error) {
    return $error instanceof __Thrown ? $error->value : $error;
}
function __assert($actual, $expected = null) {
    if (\\func_num_args() < 2) {
        $same = (bool) $actual;
    } elseif (\\is_array($actual) && \\is_array($expected)) {
        $same = \\count($actual) === \\count($expected);
    } elseif (\\is_array($actual) || \\is_array($expected) || \\is_object($actual) || \\is_object($expected)) {
        $same = \\gettype($actual) === \\gettype($expected);
    } else {
        $same = $actual == $expected;
    }
    if (!$same) {
        echo "assertion mismatch\\n";
    }
    return $same;
}
function __instanceof($value, $class) {
    if (\\is_object($class)) {
        $class = \\get_class($class);
    }
    return \\is_object($value) && \\is_string($class) && \\is_a($value, $class);
}
function __clone($value) {
    if (!\\is_object($value)) {
        return $value;
    }
    try {
        return clone $value;
    } catch (\\Throwable $error) {
        return $value;
    }
}
function __ushr($value, $count) {
    $value = (int) $value;
    $count = (int) $count & 63;
    return $count === 0 ? $value : ($value >> $count) & (PHP_INT_MAX >> ($count - 1));
}
function __str($value) {
    if (\\is_array($value)) {
        return 'Array(' . \\count($value) . ')';
    }
    try {
        return (string) $value;
    } catch (\\Throwable $error) {
        return \\get_debug_type($value);
    }
}
function __iter($value) {
    if (\\is_array($value) || \\is_object($value)) {
        return $value;
    }
    return \\is_string($value) && $value !== '' ? \\str_split($value) : [];
}
function __fields($value) {
    if (\\is_array($value) || $value instanceof \\ArrayAccess) {
        return $value;
    }
    if ($value instanceof \\Traversable) {
        $found = [];
        foreach ($value as $item) {
            $found[] = $item;
            if (\\count($found) >= 1024) {
                break;
            }
        }
        return $found;
    }
    return \\is_object($value) ? \\get_object_vars($value) : [];
}
function __const($name) {
    try {
        return \\defined($name) ? \\constant($name) : $name;
    } catch (\\Throwable $error) {
        return $name;
    }
}
function __key($value) {
    return \\is_scalar($value) || $value === null ? $value : \\get_debug_type($value);
}
function __classname($value) {
    return \\is_object($value) || \\is_string($value) ? $value : 'stdClass';
}
function __newable($value) {
    return \\is_object($value) || \\is_string($value) && \\class_exists($value) ? $value : 'stdClass';
}
function __send($__receiver, $__member, ...$__arguments) {
    if (\\is_object($__receiver)) {
        if (\\is_callable([$__receiver, $__member])) {
            return $__receiver->{$__member}(...$__arguments);
        }
        $__found = \\get_object_vars($__receiver)[$__member] ?? null;
    } elseif (\\is_array($__receiver)) {
        $__found = $__receiver[$__member] ?? null;
    } else {
        $__found = \\is_string($__receiver) && \\class_exists($__receiver)
            && \\is_callable([$__receiver, $__member]) ? [$__receiver, $__member] : null;
        return $__found === null ? null : $__found(...$__arguments);
    }
    return $__found instanceof \\Closure ? $__found(...$__arguments) : null;
}
function __number($value) {
    if (!\\is_string($value)) {
        return $value;
    }
    try {
        return \\trim($value) === '' ? 0 : @($value + 0);
    } catch (\\TypeError $error) {
        return NAN;
    }
}
function __repeat($value, $count) {
    $count = \\is_scalar($count) ? \\max(0, (int) $count) : 0;
    if (\\is_array($value)) {
        $copies = $value === [] ? [] : \\array_fill(0, \\min($count, \\intdiv(65536, \\count($value)) + 1), \\array_values($value));
        return \\array_merge(...$copies);
    }
    $value = __str($value);
    return $value === '' ? '' : \\str_repeat($value, \\min($count, \\intdiv(1048576, \\strlen($value)) + 1));
}
function __prop_store($object, $name, $value) {
    if (\\is_object($object)) {
        $object->{$name} = $value;
    }
    return $value;
}"""

Shape = namedtuple("Shape", "name relaxed static visibility abstract returns")


def identifier(name):
    clean = "".join(c if c == "_" or c.isascii() and c.isalnum() else CHARACTERS.get(c, f"_x{ord(c):x}")
                    for c in name) or "_"
    return f"_{clean}" if clean[0].isdigit() else clean


def quoted(data):
    if all(32 <= b < 127 for b in data):
        return "'" + data.decode("ascii").replace("\\", "\\\\").replace("'", "\\'") + "'"
    return '"' + "".join(ESCAPES.get(b) or (chr(b) if 32 <= b < 127 else f"\\x{b:02x}")
                         for b in data) + '"'


def string(text):
    return quoted(text.encode("utf-8", "surrogatepass"))


def integer(value):
    if value == -2 ** 63:
        return "PHP_INT_MIN"
    if not -2 ** 63 < value < 2 ** 63:
        return string(str(value))
    return str(value) if value >= 0 else f"({value})"


def grouped(text):
    return text if VARIABLE.match(text) else f"({text})"


def local_variable(name):
    name = name.lstrip("$")
    return f"${name}" if IDENTIFIER.match(name) else f"${{{string(name)}}}"


def skeleton(text):
    bare = TOKENS.sub(lambda m: "''" if m.group("text") else " ", text)
    if re.sub("''", "", bare).count("'") or '"' in bare or "`" in bare or "/*" in bare \
            or "<<<" in bare or "?>" in text or "<?" in text:
        return None
    opened = []
    closers = {")": "(", "]": "[", "}": "{"}
    for char in bare:
        if char in "([{":
            opened.append(char)
        elif char in closers and (not opened or opened.pop() != closers[char]):
            return None
    return None if opened else bare


def without_inner_scopes(bare):
    found = SELF_CONTAINED.search(bare)
    while found:
        position = bare.find("{", found.end())
        depth = 0
        while 0 <= position < len(bare):
            depth += {"{": 1, "}": -1}.get(bare[position], 0)
            position += 1
            if not depth:
                break
        if position < 0:
            return bare
        bare = bare[:found.start()] + "null" + bare[position:]
        found = SELF_CONTAINED.search(bare)
    return bare


def follow_copies(program, node):
    while node.KIND == "Assign" and node.attrs["op"] is None:
        node = program.nodes[program.slots[node.operands[0]]]
    return node


def textual(program, node, depth=6):
    node = follow_copies(program, node)
    if node.KIND == "Literal":
        return node.attrs["type"] in ("str", "bytes") \
            or node.attrs["type"] == "special" and SPECIAL_TYPES[node.attrs["value"]] == "string"
    if node.KIND == "StrInterp" or node.KIND == "Convert" and node.attrs["to"] == "str":
        return True
    if node.KIND == "Call":
        return node.attrs["name"] is not None and node.attrs["name"].lower() in STRING_CALLS
    if node.KIND not in ("BinaryOp", "Assign") or not depth:
        return False
    if node.attrs["op"] == "mul" and node.origin == "ruby":
        return textual(program, program.nodes[program.operand_nids(node)[node.KIND == "Assign"]], depth - 1)
    return node.attrs["op"] == "concat" or node.attrs["op"] == "add" and any(
        textual(program, program.nodes[n], depth - 1) for n in program.operand_nids(node))


class Layout:
    def __init__(self, emitter, lifter):
        self.emitter = emitter
        self.lifter = lifter
        self.program = lifter.program
        self.parent_seq = {}
        self.owner_seq = {}
        self.names = {}
        self.parameters = {}
        self.methods = {}
        for place in self.program.sequences(library=True):
            self.parent_seq[id(place.seq)] = place.parent
            for item in place.seq.items:
                if not isinstance(item, Seq):
                    self.owner_seq[item] = place.seq
        nodes = self.program.nodes
        for nid in sorted(lifter.names):
            node = nodes[nid]
            self.names.setdefault((node.KIND, node.origin, node.attrs["name"].lower()), nid)
        for nid in sorted(nodes):
            node = nodes[nid]
            if node.KIND == "Param" and node.attrs["name"]:
                self.parameters.setdefault(node.structural[0], {}).setdefault(
                    node.attrs["name"], f"v{node.var}")
            elif node.KIND == "Method":
                self.methods.setdefault(node.attrs["name"], []).append(nid)
        self.static_texts = sum(
            1 for n in nodes.values() if n.KIND == "Opaque" and STATIC_VARIABLE.search(n.attrs["text"]))
        self.delegates = any(n.KIND == "GenYield" and n.attrs["delegate"] for n in nodes.values())
        self.classes = [n for n in sorted(lifter.names) if nodes[n].KIND == "Class" and n in lifter.bodies]
        self.link_parents()
        self.shape_methods()
        self.shape_props()

    def known(self, kind, name, origin):
        return self.names.get((kind, origin, name.lstrip("\\").lower()))

    def link_parents(self):
        self.parent_node = {}
        self.parent_text = {}
        self.members = {}
        for nid in self.classes:
            node = self.program.nodes[nid]
            name = node.attrs["parent"]
            parent = node.structural[0] if node.structural else None
            if parent is None and name is not None:
                parent = self.known("Class", name, node.origin)
            if parent in self.classes and nid not in self.ancestry(parent):
                self.parent_node[nid] = parent
                self.parent_text[nid] = self.lifter.names[parent]
            elif parent is None and name is not None:
                self.parent_text[nid] = self.external_parent(nid, name, node.origin)
        for nid in self.classes:
            self.members.setdefault(self.ancestry(nid)[-1], []).append(nid)
        for family in self.members.values():
            family.sort(key=lambda n: (len(self.ancestry(n)), n))

    def ancestry(self, nid):
        found = [nid]
        while found[-1] in self.parent_node:
            found.append(self.parent_node[found[-1]])
        return found

    def external_parent(self, nid, name, origin):
        if origin != "php":
            name = FOREIGN_CLASSES.get(name)
            return None if name is None or name.lower() in UNEXTENDABLE else name
        path = name.lstrip("\\")
        legal = all(IDENTIFIER.match(part) for part in path.split("\\"))
        if not legal or path.lower() in RESERVED_CLASSES or path.lower() in UNEXTENDABLE:
            return None
        needed = ABSTRACT_PARENTS.get(path.lower())
        if needed is not None and needed not in [
                self.method_name(self.program.nodes[n]).lower() for n in self.heads(nid)]:
            return None
        return path

    def heads(self, nid):
        return [item.head for item in self.lifter.bodies[nid].items
                if isinstance(item, Seq) and item.head is not None
                and self.program.nodes[item.head].KIND == "Method"]

    def params_of(self, nid):
        return [self.program.nodes[n] for n in self.lifter.params.get(nid, [])]

    def method_name(self, node):
        attrs = node.attrs
        if attrs["role"] == "constructor":
            return "__construct"
        name = self.emitter.member_name(attrs["name"])
        if attrs["role"] in ("getter", "setter"):
            return f"{attrs['role'][:3]}_{name}"
        arity = MAGIC_ARITY.get(name.lower())
        if arity is None:
            return name
        params = self.params_of(node.nid)
        legal = len(params) == arity \
            and all(p.attrs["role"] == "positional" and not p.attrs["by_ref"] for p in params) \
            and attrs["static"] == (name.lower() in MAGIC_STATIC) and not attrs["generator"]
        return name if legal else f"{name}_{node.nid}"

    def outline(self, node):
        params = tuple((p.attrs["role"], p.attrs["by_ref"], self.type_of(p), bool(p.operands),
                        p.origin == "php") for p in self.params_of(node.nid))
        return params, node.attrs["visibility"], node.attrs["static"]

    def shape_methods(self):
        self.shapes = {}
        nodes = self.program.nodes
        for root, family in self.members.items():
            parent = self.parent_text.get(root)
            external = parent is not None
            foreign = any(nodes[n].origin != "php" for n in family)
            statics = {}
            entries = {}
            for owner in family:
                taken = set()
                for nid in self.heads(owner):
                    node = nodes[nid]
                    name = self.method_name(node)
                    static = node.attrs["static"] and name != "__construct"
                    if name.lower() in taken or statics.setdefault(name.lower(), static) != static:
                        name = f"{name}_{nid}"
                    taken.add(name.lower())
                    entries.setdefault(name.lower(), []).append((owner, nid, name, static))
            for lowered, found in entries.items():
                outlines = {self.outline(nodes[nid]) for _, nid, _, _ in found}
                exempt = lowered in MAGIC_ARITY or lowered == "__construct"
                relaxed = not exempt and (len(outlines) > 1 or external and foreign)
                rule = self.builtin_rule(parent, lowered)
                relaxed = relaxed or not exempt and rule not in (None, "ref")
                for owner, nid, name, static in found:
                    returns = rule if rule not in FIXED_RULES else None
                    if not self.obeys(nodes[nid], rule, relaxed, static):
                        name, returns = f"{name}_{nid}", None
                    attrs = nodes[nid].attrs
                    public = relaxed or lowered in MAGIC_ARITY or len(outlines) > 1
                    self.shapes[nid] = Shape(name, relaxed, static,
                                             "public" if public else attrs["visibility"],
                                             self.is_abstract(nodes[nid], owner, family), returns)

    def builtin_rule(self, parent, name):
        if parent is None:
            return None
        rules = RIGID_METHODS.get(parent.lower())
        if rules is None:
            return "final" if parent.lower() not in BUILTIN_CLASSES and name in THROWABLE_FINAL else None
        return rules.get(name)

    def obeys(self, node, rule, relaxed, static):
        if rule in (None, "final"):
            return rule is None
        if rule == "static":
            return static
        if rule == "ref":
            return not static and not relaxed and any(p.attrs["by_ref"] for p in self.params_of(node.nid))
        return not static and (rule == "Iterator" or not node.attrs["generator"])

    def implemented(self, nid):
        node = self.program.nodes[nid]
        if node.origin != "php":
            return []
        found = {}
        for lowered, shape, head in ((self.shapes[h].name.lower(), self.shapes[h], h)
                                     for owner in reversed(self.ancestry(nid)) for h in self.heads(owner)):
            found[lowered] = (shape, self.params_of(head))
        names = []
        for name in node.attrs["interfaces"]:
            needed = INTERFACE_METHODS.get(name.lstrip("\\").lower())
            if needed is None:
                path = self.opaque_interface(name)
            else:
                met = all(m in found and self.fits(*found[m], count) for m, count in needed.items())
                path = name.lstrip("\\") if met else None
            if path is not None and path.lower() not in [n.lower() for n in names]:
                names.append(path)
        lowered = {n.lower() for n in names}
        return names if not {"iterator", "iteratoraggregate"} <= lowered \
            else [n for n in names if n.lower() != "iteratoraggregate"]

    def fits(self, shape, params, count):
        plain = [p for p in params if p.attrs["role"] == "positional" and not p.attrs["by_ref"]]
        return shape.visibility == "public" and not shape.static \
            and (shape.relaxed or len(plain) == len(params) == count)

    def opaque_interface(self, name):
        short = name.rpartition("\\")[2]
        pattern = re.compile(rf"\binterface\s+{re.escape(short)}\b", re.I)
        legal = IDENTIFIER.match(short) and any(
            n.KIND == "Opaque" and n.attrs["lang"] == "php" and pattern.search(n.attrs["text"])
            for n in self.program.nodes.values())
        return short if legal else None

    def defines(self, nid, name):
        return nid in self.classes and any(self.shapes[h].name.lower() == name.lower()
                                           for owner in self.ancestry(nid) for h in self.heads(owner))

    def is_abstract(self, node, owner, family):
        body = self.lifter.bodies[node.nid]
        return node.attrs["abstract"] and self.program.nodes[owner].attrs["abstract"] \
            and len(family) == 1 and node.attrs["role"] == "method" \
            and node.attrs["visibility"] != "private" and not node.attrs["generator"] \
            and all(not isinstance(i, Seq) and i in self.lifter.params.get(node.nid, ())
                    for i in body.items) \
            and not any(p.attrs["role"] in ("rest", "keyword_rest") for p in self.params_of(node.nid))

    def shape_props(self):
        self.prop_shapes = {}
        for root, family in self.members.items():
            external = self.parent_text.get(root) is not None
            decided = {}
            for owner in family:
                taken = set()
                for index, prop in enumerate(self.program.nodes[owner].attrs["props"]):
                    name = self.emitter.member_name(prop["name"])
                    constant = prop["member"] == "const"
                    if constant and name.lower() == "class":
                        name = "class_"
                    key = (constant, name)
                    member = prop["member"]
                    if key in taken or decided.setdefault(key, member) != member:
                        continue
                    if external and not constant and (
                            name in ("file", "line") or name in ("message", "code") and member == "static"):
                        continue
                    taken.add(key)
                    public = len(family) > 1 or external
                    self.prop_shapes[owner, index] = (
                        name, member, "public" if public else prop["visibility"])

    def type_of(self, param):
        raw = param.attrs["type"]
        if param.origin != "php" or not raw or param.attrs["role"] in ("key", "value", "exception"):
            return None
        text = raw.strip()
        optional = text.startswith("?")
        parts = [p.strip().lstrip("\\") for p in text[optional:].split("|")]
        lowered = [p.lower() for p in parts]
        if len(set(lowered)) != len(parts) or len(parts) > 1 and (
                optional or {"mixed", "iterable", "object"} & set(lowered)):
            return None
        if optional and lowered == ["mixed"]:
            return None
        shown = []
        for part, lower in zip(parts, lowered):
            if lower in BUILTIN_TYPES or lower == "null" and len(parts) > 1:
                shown.append(lower)
            elif lower in UNTYPED or lower in RESERVED \
                    or not all(IDENTIFIER.match(p) for p in part.split("\\")):
                return None
            else:
                known = self.known("Class", part, param.origin)
                shown.append(part if known is None else self.lifter.names[known])
        if param.operands and not self.default_fits(param, lowered):
            return None
        return ("?" if optional else "") + "|".join(shown)

    def default_fits(self, param, types):
        node = self.program.nodes[self.program.slots[param.operands[0]]]
        if node.KIND == "VarRef" or "mixed" in types:
            return True
        if node.KIND in ("ArrayLit", "MapLit"):
            found = "array"
        elif node.KIND != "Literal":
            return False
        elif node.attrs["type"] == "special":
            found = SPECIAL_TYPES[node.attrs["value"]]
        else:
            found = {"int": "int", "bigint": "int", "float": "float"}.get(node.attrs["type"], "string")
            if found == "int" and not -2 ** 63 <= node.attrs["value"] < 2 ** 63:
                found = "string"
        return found == "null" or found in types or found == "int" and "float" in types \
            or found == "array" and "iterable" in types

    def crossed_finally(self, seq, level):
        nodes = self.program.nodes
        inside = 0
        below = None
        while seq is not None and seq.head is not None:
            node = nodes[seq.head]
            if seq.role == "body":
                looped = node.KIND in base.LOOPS and not (
                    below is not None and below.head == seq.head and below.role == "init")
                chosen = node.KIND == "Switch" and below is not None \
                    and below.head is not None and nodes[below.head].KIND in base.CASES
                inside += looped or chosen
                if inside >= level or node.KIND in base.FRAMES:
                    return None
                if node.KIND == "Finally" and self.is_attached(seq, node):
                    return seq, inside
            below = seq
            seq = self.parent_seq[id(seq)]
        return None

    def is_attached(self, seq, node):
        parent = self.parent_seq[id(seq)]
        return parent is not None and any(
            isinstance(i, Seq) and i.role == "body" and i.head == node.structural[0] for i in parent.items)


class Emitter(base.Emitter):
    language = "php"
    toplevel_kinds = frozenset(("Func", "Class"))

    def __init__(self):
        self._layout = None
        self._constant = False
        self._constant_class = None
        self._pending = {}

    def prelude(self):
        return PRELUDE

    def var_name(self, var):
        return f"$v{var}"

    def spell_op(self, op):
        return OPERATORS[op]

    def spell_special(self, token):
        return SPECIAL_TEXT[token]

    def assign(self, name, expr, first):
        return f"{name} = {expr};"

    def assign_expr(self, name, expr):
        return f"({name} = {expr})"

    def func_ref(self, name):
        return string(name)

    def class_ref(self, name):
        return f"{name}::class"

    def member_name(self, name):
        clean = "__construct" if name == "__constructor" else identifier(name)
        return f"{clean}_" if clean.lower() == "__halt_compiler" else clean

    def def_name(self, node):
        name = identifier(node.attrs["name"])
        if node.origin != self.language:
            return f"{name}_{node.nid}"
        reserved, builtin = (RESERVED_FUNCTIONS, BUILTIN_FUNCTIONS) if node.KIND == "Func" \
            else (RESERVED_CLASSES, BUILTIN_CLASSES)
        if name.lower() in reserved:
            return f"{name}_"
        if name.lower() in builtin or name.lower() in HELPERS \
                or node.KIND == "Func" and EXTENSION_FUNCTION.match(name.lower()):
            return f"{name}_{node.nid}"
        return name

    def layout(self, ctx):
        if self._layout is None or self._layout.lifter is not ctx._lifter:
            self._layout = Layout(self, ctx._lifter)
        return self._layout

    def constants(self, read, owner=None):
        self._constant, self._constant_class = True, owner
        try:
            return read()
        finally:
            self._constant, self._constant_class = False, None

    def scope_class(self, ctx):
        if self._constant_class is not None:
            return self._constant_class
        for frame in ctx._lifter.frame.chain():
            if frame.kind == "Class":
                return frame.node
        return None

    def path(self, name, reserved):
        parts = [identifier(p) for p in re.split(r"\\|::", name.strip("\\:"))]
        if "\\" not in name:
            joined = "_".join(parts)
            return f"{joined}_" if joined.lower() in reserved else joined
        return "\\".join(f"{p}_" if p.lower() in reserved else p for p in parts)

    def class_text(self, ctx, name, origin):
        layout = self.layout(ctx)
        lowered = name.lower()
        if lowered in ("self", "static", "parent"):
            scope = self.scope_class(ctx)
            if scope is None or lowered == "parent" and layout.parent_text.get(scope.nid) is None:
                return f"{lowered}_"
            return "self" if lowered == "static" and self._constant else lowered
        known = layout.known("Class", name, origin)
        if known is not None:
            return ctx._lifter.names[known]
        if origin != "php" and name in FOREIGN_CLASSES:
            return FOREIGN_CLASSES[name]
        return self.path(name, RESERVED_CLASSES - BUILTIN_TYPES - {"enum", "resource", "numeric"}
                         | {"static", "array", "callable"})

    def expr_Literal(self, node, ctx):
        kind, value = node.attrs["type"], node.attrs["value"]
        if kind == "special":
            if value == "HUGE_STR" and self._constant:
                return "__HUGE_STR"
            text = self.spell_special(value)
            return f"({text})" if text.startswith("-") else text
        if kind in ("int", "bigint"):
            return integer(value)
        if kind == "float":
            text = repr(value)
            return f"({text})" if text.startswith("-") else text
        return quoted(value.encode("latin-1")) if kind == "bytes" else string(value)

    def expr_ArrayLit(self, node, ctx):
        return f"[{', '.join(ctx.args('items'))}]"

    def map_key(self, node, text, feed):
        literal = feed.KIND in ("Literal", "Symbol") and feed.attrs.get("value") != "EMPTY_ARRAY" \
            or feed.KIND in ("VarRef", "MagicConst")
        if literal or VARIABLE.match(text) and node.origin == "php":
            return text
        return "0" if self._constant else f"__key({text})"

    def expr_MapLit(self, node, ctx):
        entries = ctx.args("entries")
        pairs = []
        for position in range(0, len(entries), 2):
            key = self.map_key(node, entries[position], ctx.operand("entries", position))
            pairs.append(f"{key} => {entries[position + 1]}")
        return f"[{', '.join(pairs)}]"

    def expr_Index(self, node, ctx):
        return f"{grouped(ctx.arg('base'))}[{ctx.arg('key')}]"

    def store(self, place, op, value):
        if op is None:
            return f"({place} = {value})"
        if op in EXPANDED:
            return f"({place} = {self.binary(op, place, value)})"
        return f"({place} {OPERATORS[op]}= {value})"

    def expr_IndexStore(self, node, ctx):
        place = ctx.arg("base") + "".join(f"[{k}]" for k in ctx.args("keys"))
        if node.attrs["append"]:
            return f"({place}[] = {ctx.arg('value')})"
        return self.store(place, node.attrs["op"], ctx.arg("value"))

    def binary(self, op, left, right):
        if op == "ushr" and not self._constant:
            return f"__ushr({left}, {right})"
        return f"({left} {self.spell_op(op)} {right})"

    def combined(self, node, ctx, left, right):
        op = node.attrs["op"]
        if node.origin == "php" or self._constant:
            return self.binary(op, left, right)
        feeds = [follow_copies(ctx.program, ctx.program.nodes[n]) for n in ctx.program.operand_nids(node)]
        if node.KIND == "Assign":
            feeds.reverse()
        strings = [textual(ctx.program, feed) for feed in feeds]
        if op == "add" and any(strings):
            return self.binary("concat", left, right)
        if node.origin == "ruby":
            repeats = op == "mul" and (strings[0] or feeds[0].KIND == "ArrayLit")
            return f"__repeat({left}, {right})" if repeats else self.binary(op, left, right)
        if op in ("sub", "mul", "div", "mod", "pow"):
            left, right = (f"__number({t})" if s else t for s, t in zip(strings, (left, right)))
        return self.binary(op, left, right)

    def expr_BinaryOp(self, node, ctx):
        return self.combined(node, ctx, ctx.arg("left"), ctx.arg("right"))

    def expr_UnaryOp(self, node, ctx):
        op, value = node.attrs["op"], ctx.arg("value")
        if op in ("neg", "pos") and node.origin != "php" and not self._constant \
                and textual(ctx.program, ctx.operand("value")):
            if node.origin == "ruby":
                return value
            value = f"__number({value})"
        return f"({self.spell_op(op)}{value})"

    def expr_UpdateOp(self, node, ctx):
        token, target = self.spell_op(node.attrs["op"]), ctx.arg("target")
        return f"({token}{target})" if node.attrs["op"].startswith("pre") else f"({target}{token})"

    def expr_Assign(self, node, ctx):
        if node.attrs["op"] is None:
            return ctx.arg("value")
        return self.combined(node, ctx, ctx.arg("previous"), ctx.arg("value"))

    def emit_Assign(self, node, ctx):
        op = node.attrs["op"]
        text = self.expr_Assign(node, ctx)
        if op is not None and op not in EXPANDED and ctx.arg("previous") == ctx.name:
            for token in (OPERATORS[op], "."):
                if text == f"({ctx.name} {token} {ctx.arg('value')})":
                    return f"{ctx.name} {token}= {ctx.arg('value')};"
        return self.assign(ctx.name, text, ctx.first)

    def expr_Ternary(self, node, ctx):
        return f"({ctx.arg('cond')} ? {ctx.arg('then')} : {ctx.arg('otherwise')})"

    def shown(self, node, text):
        return text if node.origin == "php" else f"__str({text})"

    def expr_StrInterp(self, node, ctx):
        values = iter(ctx.args("values"))
        parts = [self.shown(node, next(values)) if p is None else string(p) for p in node.attrs["parts"]]
        if not parts or node.attrs["parts"][0] is None:
            parts.insert(0, "''")
        return f"({' . '.join(parts)})"

    def expr_Convert(self, node, ctx):
        if node.attrs["to"] == "str" and node.origin != "php":
            return f"__str({ctx.arg('value')})"
        return f"(({CASTS[node.attrs['to']]}) {ctx.arg('value')})"

    def expr_VarRef(self, node, ctx):
        scope, name = node.attrs["scope"], node.attrs["name"]
        if scope == "constant":
            return self.constant_text(node, ctx)
        if scope == "global":
            return f"($GLOBALS[{string(name.lstrip('$'))}] ?? null)"
        place = "$this" if scope == "self" else local_variable(name)
        if place == "$this" and self.is_bound(ctx):
            return place
        return "(isset($this) ? $this : null)" if place == "$this" else f"({place} ?? null)"

    def constant_text(self, node, ctx):
        name = node.attrs["name"].lstrip("\\")
        native = node.origin == "php"
        lowered = name.lower()
        if lowered in ("true", "false", "null"):
            return lowered
        if not native and name in FOREIGN_CONSTANTS:
            return FOREIGN_CONSTANTS[name]
        if lowered in ("self", "static", "parent"):
            found = self.class_text(ctx, name, node.origin)
            return string(name) if found.endswith("_") else f"{found}::class"
        if self.layout(ctx).known("Class", name, node.origin) is not None:
            return f"{self.class_text(ctx, name, node.origin)}::class"
        if native and "::" in name:
            owner, member = name.rsplit("::", 1)
            owner = self.class_text(ctx, owner, node.origin)
            if owner in ("self_", "static_", "parent_"):
                return "null"
            return f"{owner}::{self.member_name(member)}"
        path = self.path(name, RESERVED)
        plain = path == name and lowered != "__compiler_halt_offset__"
        if native and plain and (self._constant or name == name.upper()):
            return name
        if self._constant:
            return "null"
        return string(FOREIGN_CLASSES[name]) if not native and name in FOREIGN_CLASSES \
            else f"__const({string(name)})"

    def argument_name(self, node, ctx, name):
        layout = self.layout(ctx)
        nodes = ctx.program.nodes
        owners = []
        if node.KIND == "Call":
            linked = node.structural[0] if node.structural else None
            if node.attrs["dynamic"]:
                linked = follow_copies(ctx.program, nodes[ctx.program.slots[node.operands[0]]]).nid
            elif linked is None:
                linked = layout.known("Func", node.attrs["name"], node.origin)
            owners = [linked]
        elif node.KIND == "New":
            for owner in layout.ancestry(node.structural[0]) if node.structural else ():
                if owner in ctx._lifter.bodies:
                    owners.extend(n for n in layout.heads(owner) if nodes[n].attrs["role"] == "constructor")
        else:
            owners = layout.methods.get(node.attrs["name"], [])
        for owner in owners:
            found = layout.parameters.get(owner, {}).get(name)
            if found is not None:
                return found
        return self.member_name(name)

    def arguments(self, node, ctx):
        texts = ctx.args()
        names = node.attrs["arg_names"] or [None] * len(texts)
        plain = []
        named = {}
        unpacked = False
        for name, text in zip(names, texts):
            if text.startswith("..."):
                unpacked = True
                plain.append(text)
            elif name is not None:
                named.setdefault(self.argument_name(node, ctx, name), text)
            else:
                plain.append(f"...[{text}]" if unpacked else text)
        return ", ".join(plain + [f"{name}: {text}" for name, text in named.items()])

    def expr_Call(self, node, ctx):
        callee = ctx.callee()
        arguments = self.arguments(node, ctx)
        if callee.kind == "value":
            return f"{grouped(callee.text)}({arguments})"
        if callee.kind == "defined":
            return f"{callee.text}({arguments})"
        name = callee.text
        known = self.layout(ctx).known("Func", name, node.origin)
        if known is not None:
            return f"{ctx._lifter.names[known]}({arguments})"
        lowered = name.lower()
        texts = ctx.args()
        simple = not any(node.attrs["arg_names"]) and not any(t.startswith("...") for t in texts)
        if lowered == "array" and simple:
            return f"[{arguments}]"
        if lowered in CONSTRUCTS and simple and node.origin == "php" \
                and CONSTRUCTS[lowered][0] <= len(texts) <= CONSTRUCTS[lowered][1]:
            return f"({lowered}({arguments}))"
        if "::" in name:
            owner, member = name.rsplit("::", 1)
            return f"{self.class_text(ctx, owner, node.origin)}::{self.member_name(member)}({arguments})"
        return f"{self.path(name, RESERVED_FUNCTIONS)}({arguments})"

    def class_operand(self, ctx, role):
        text = ctx.arg(role)
        found = CLASS_VALUE.match(text)
        if found and ctx.operand(role).KIND in ("Class", "VarRef"):
            return found.group(1)
        return None

    def static_owner(self, ctx):
        found = self.class_operand(ctx, "object")
        if found is not None:
            return found
        return self.class_value(ctx.arg("object"))

    def class_value(self, text):
        return text if VARIABLE.match(text) else f"(__classname({text}))"

    def expr_MethodCall(self, node, ctx):
        name = self.member_name(node.attrs["name"])
        if name == "call" and node.origin == "ruby":
            name = "__invoke"
        arguments = self.arguments(node, ctx)
        owner = self.class_operand(ctx, "receiver")
        if node.origin != "php" and not self.answers(node, ctx, name):
            rest = f", {arguments}" if arguments else ""
            return f"__send({ctx.arg('receiver')}, {string(name)}{rest})"
        if owner is not None:
            return f"{owner}::{name}({arguments})"
        arrow = "?->" if node.attrs["safe"] else "->"
        return f"{grouped(ctx.arg('receiver'))}{arrow}{name}({arguments})"

    def answers(self, node, ctx, name):
        layout = self.layout(ctx)
        feed = follow_copies(ctx.program, ctx.operand("receiver"))
        if feed.KIND == "Class":
            return layout.defines(feed.nid, name)
        if feed.KIND == "New" and feed.structural:
            return layout.defines(feed.structural[0], name)
        scope = self.scope_class(ctx)
        return feed.KIND == "VarRef" and feed.attrs["scope"] == "self" and scope is not None \
            and ctx.arg("receiver") != "null" and self.is_bound(ctx) and layout.defines(scope.nid, name)

    def is_bound(self, ctx):
        return any(f.kind == "Method" and not f.node.attrs["static"] for f in ctx._lifter.frame.chain())

    def has_constructor(self, ctx, scope):
        layout = self.layout(ctx)
        ancestry = layout.ancestry(scope.nid)
        if layout.parent_text.get(ancestry[-1]) is not None:
            return True
        return any(ctx.program.nodes[n].attrs["role"] == "constructor"
                   for owner in ancestry[1:] for n in layout.heads(owner))

    def expr_StaticCall(self, node, ctx):
        callee = ctx.callee()
        name = self.member_name(node.attrs["name"])
        if callee.kind == "super":
            scope = self.scope_class(ctx)
            if scope is None or self.layout(ctx).parent_text.get(scope.nid) is None \
                    or name == "__construct" and not self.has_constructor(ctx, scope):
                return "null"
            owner = "parent"
        elif callee.kind == "defined":
            owner = callee.text
        else:
            owner = self.class_text(ctx, callee.text, node.origin)
        return f"{owner}::{name}({self.arguments(node, ctx)})"

    def expr_New(self, node, ctx):
        callee = ctx.callee()
        if callee.kind == "value":
            found = CLASS_VALUE.match(callee.text)
            owner = found.group(1) if found else f"(__newable({callee.text}))"
        elif callee.kind == "defined":
            owner = callee.text
        else:
            owner = self.class_text(ctx, callee.text, node.origin)
        return f"(new {owner}({self.arguments(node, ctx)}))"

    def map_operand(self, node, ctx):
        return node.origin != "php" and node.attrs["member"] == "instance" \
            and VARIABLE.match(ctx.arg("object")) \
            and follow_copies(ctx.program, ctx.operand("object")).KIND == "MapLit"

    def expr_PropGet(self, node, ctx):
        name = node.attrs["name"]
        key = ctx.arg("key")
        member = node.attrs["member"]
        if self.map_operand(node, ctx):
            return f"({ctx.arg('object')}[{string(name) if key is None else key}] ?? null)"
        if member == "instance" and self.class_operand(ctx, "object") is not None:
            member = "static"
        shown = self.member_name(name) if key is None else f"{{{key}}}"
        if member == "instance":
            arrow = "?->" if node.attrs["safe"] else "->"
            return f"({grouped(ctx.arg('object'))}{arrow}{shown})"
        owner = self.static_owner(ctx)
        if member == "static":
            return f"{owner}::${shown}"
        if key is None:
            return f"{owner}::{shown}"
        value = f"{owner}::class" if self.class_operand(ctx, "object") else owner
        return f"__const({value} . '::' . {key})"

    def expr_PropSet(self, node, ctx):
        name = node.attrs["name"]
        key = ctx.arg("key")
        member = node.attrs["member"]
        op, value = node.attrs["op"], ctx.arg("value")
        if self.map_operand(node, ctx):
            return self.store(f"{ctx.arg('object')}[{string(name) if key is None else key}]", op, value)
        if member == "const":
            return value
        shown = self.member_name(name) if key is None else f"{{{key}}}"
        if member == "static" or self.class_operand(ctx, "object") is not None:
            return self.store(f"{self.static_owner(ctx)}::${shown}", op, value)
        if not VARIABLE.match(ctx.arg("object")):
            field = string(shown) if key is None else key
            return f"__prop_store({ctx.arg('object')}, {field}, {value})"
        return self.store(f"{ctx.arg('object')}->{shown}", op, value)

    def finish_used(self, ctx, text, value="null"):
        parts = [text] if text else []
        if ctx.used:
            parts.append(f"{ctx.name} = {value};")
        return "\n".join(parts)

    def emit_Destructure(self, node, ctx):
        source = ctx.arg("source")
        targets = ctx.args("targets")
        keys = [integer(k) if isinstance(k, int) else string(k) for k in node.attrs["keys"]]
        lines = []
        value = source if node.origin == "php" else f"__fields({source})"
        if node.attrs["rest"]:
            lines.append(f"$__source = __fields({source});")
            value = "$__source"
        if keys:
            pairs = ", ".join(f"{k} => {t}" for k, t in zip(keys, targets))
            lines.append(f"[{pairs}] = {value};")
        if node.attrs["rest"]:
            rest = "(\\is_array($__source) ? $__source : \\iterator_to_array(new \\IteratorIterator(" \
                   "$__source instanceof \\Traversable ? $__source : new \\EmptyIterator())))"
            if all(isinstance(k, int) for k in node.attrs["keys"]):
                picked = f"\\array_slice({rest}, {len(keys)})"
            else:
                picked = f"\\array_diff_key({rest}, [{', '.join(f'{k} => 1' for k in keys)}])"
            lines.append(f"{targets[-1]} = {picked};")
        return self.finish_used(ctx, "\n".join(lines), source)

    def expr_Spread(self, node, ctx):
        value = ctx.arg("value")
        return f"...{value}" if node.origin == "php" else f"...__iter({value})"

    def emit_Unset(self, node, ctx):
        place = ctx.arg("target") + "".join(f"[{k}]" for k in ctx.args("keys"))
        if node.attrs["name"] is not None:
            place += f"->{self.member_name(node.attrs['name'])}"
        return self.finish_used(ctx, f"unset({place});")

    def emit_Print(self, node, ctx):
        values = [self.shown(node, v) for v in ctx.args("values")]
        if node.attrs["newline"]:
            values.append('"\\n"')
        return self.finish_used(ctx, f"echo {', '.join(values)};" if values else "")

    def close(self, node, ctx):
        return "}"

    close_If = close_ElseIf = close_Else = close_While = close_ForEach = close_Switch = close
    close_For = close_Try = close_Catch = close_Func = close_Class = close

    def open_If(self, node, ctx):
        return f"if ({ctx.cond().expr}) {{"

    def open_ElseIf(self, node, ctx):
        return f"elseif ({ctx.cond().expr}) {{"

    def open_Else(self, node, ctx):
        return "else {"

    def guard(self, ctx):
        cond = ctx.cond()
        test = "" if cond.expr is None else f"if (!{cond.expr}) {{\n{self.indent}break;\n}}"
        return "\n".join(p for p in (cond.pre, test) if p)

    def flagged(self, node, ctx, repeated, always=""):
        flag = f"$__again{node.nid}"
        lines = [f"if ({flag}) {{", ctx.indent(repeated), "}", f"{flag} = true;", always]
        return f"{flag} = false;\nwhile (true) {{\n" + ctx.indent("\n".join(p for p in lines if p))

    def open_While(self, node, ctx):
        if not ctx.cond().pre:
            return f"while ({ctx.cond().expr}) {{"
        return "while (true) {\n" + ctx.indent(self.guard(ctx))

    def open_DoWhile(self, node, ctx):
        return self.flagged(node, ctx, self.guard(ctx)) if ctx.cond().pre else "do {"

    def close_DoWhile(self, node, ctx):
        return "}" if ctx.cond().pre else f"}} while ({ctx.cond().expr});"

    def open_For(self, node, ctx):
        step = ctx.step()
        cond = ctx.cond()
        if step.exprs is None:
            return self.flagged(node, ctx, step.stmts, self.guard(ctx))
        head = f"for (; {'' if cond.pre else cond.expr or ''}; {', '.join(step.exprs)}) {{"
        return head + "\n" + ctx.indent(self.guard(ctx)) if cond.pre else head

    def open_ForEach(self, node, ctx):
        params = ctx.params()
        key = next((p for p in params if p.role == "key"), None)
        values = [p for p in params if p is not key]
        by_ref = node.attrs["by_ref"] or any(p.by_ref for p in values[:1])
        iterable = ctx.arg("iterable")
        if node.origin != "php" and not by_ref:
            iterable = f"__iter({iterable})"
        target = values[0].name if values else "$__item"
        head = f"{key.name} => " if key is not None else ""
        lines = [f"foreach ({iterable} as {head}{'&' if by_ref else ''}{target}) {{"]
        lines.extend(ctx.indent(f"{p.name} = null;") for p in values[1:])
        return "\n".join(lines)

    def open_Switch(self, node, ctx):
        return f"switch ({ctx.arg('subject')}) {{"

    def open_Case(self, node, ctx):
        return f"case {ctx.arg('test')}:"

    def close_Case(self, node, ctx):
        return ""

    def open_Default(self, node, ctx):
        return "default:"

    close_Default = close_Case

    def open_Try(self, node, ctx):
        return "try {"

    def catch_type(self, node, ctx, name):
        name = str(name)
        known = self.layout(ctx).known("Class", name, node.origin)
        if known is None and name.lower() in ("self", "static", "parent"):
            return f"{name}_"
        if known is None and node.origin != "php" and name in FOREIGN_CATCHES:
            return FOREIGN_CATCHES[name]
        return self.class_text(ctx, name, node.origin)

    def open_Catch(self, node, ctx):
        types = list(dict.fromkeys(self.catch_type(node, ctx, t) for t in node.attrs["types"])) or ["\\Throwable"]
        params = ctx.params()
        name = f" {params[0].name}" if params else ""
        lines = [f"catch ({'|'.join(types)}{name}) {{"]
        if params and node.origin != "php" and params[0].used:
            lines.append(ctx.indent(f"{params[0].name} = __caught({params[0].name});"))
        lines.extend(ctx.indent(f"{p.name} = null;") for p in params[1:])
        return "\n".join(lines)

    def open_Finally(self, node, ctx):
        return "finally {"

    def close_Finally(self, node, ctx):
        lines = ["}"]
        layout = self.layout(ctx)
        for word, flag, level in self._pending.pop(node.nid, ()):
            seq = layout.parent_seq[id(ctx._lifter.bodies[node.nid])]
            jump = self.leave(layout, seq, word, level, node.nid)
            lines.append(f"if (!empty({flag})) {{\n{ctx.indent(f'{flag} = null;')}\n{ctx.indent(jump)}\n}}")
        return "\n".join(lines)

    def leave(self, layout, seq, word, level, source):
        crossed = layout.crossed_finally(seq, level)
        if crossed is None:
            return f"{word} {level};" if level > 1 else f"{word};"
        outer, inside = crossed
        flag = f"$__leave{source}"
        entry = (word, flag, level - inside)
        waiting = self._pending.setdefault(outer.head, [])
        if entry not in waiting:
            waiting.append(entry)
        if not inside:
            return f"{flag} = true;"
        return f"{flag} = true;\nbreak{f' {inside}' if inside > 1 else ''};"

    def signature(self, node, params, relaxed=False, typed=True):
        layout = self._layout
        seen = set()
        shown = []
        tail = []
        rest = None
        for p in params:
            name = p.name if p.name not in seen else f"{p.name}_{p.node.nid}"
            seen.add(name)
            if rest is not None:
                tail.append((p, name))
                continue
            kind = layout.type_of(p.node) if typed and not relaxed else None
            text = (f"{kind} " if kind else "") + ("&" if p.by_ref and not relaxed else "")
            if p.role in ("rest", "keyword_rest"):
                rest = name
                shown.append(f"{text}...{name}")
                continue
            default = p.default
            if default is None and typed and (relaxed or p.node.origin != "php" or p.role == "block"):
                default = "null"
            shown.append(f"{text}{name}" + (f" = {default}" if default is not None else ""))
        if relaxed and rest is None:
            shown.append("...$__rest")
        order = [t for t in tail if t[0].role != "positional"]
        order += reversed([t for t in tail if t[0].role == "positional"])
        return ", ".join(shown), [self.late_param(p, name, rest) for p, name in order]

    def late_param(self, p, name, rest):
        default = p.default or "null"
        if p.role == "keyword":
            key = string(p.name[1:])
            return f"{name} = {rest}[{key}] ?? {default};\nunset({rest}[{key}]);"
        if p.role == "keyword_rest":
            return f"{name} = \\array_filter({rest}, 'is_string', ARRAY_FILTER_USE_KEY);\n" \
                   f"{rest} = \\array_filter({rest}, 'is_int', ARRAY_FILTER_USE_KEY);"
        if p.role == "block":
            return f"{name} = \\end({rest}) instanceof \\Closure ? \\array_pop({rest}) : null;"
        if p.role == "rest":
            return f"{name} = [];"
        return f"{name} = \\array_pop({rest}) ?? {default};"

    def function(self, node, ctx, head, tail="", relaxed=False, typed=True):
        self.layout(ctx)
        params = self.constants(ctx.params)
        shown, lines = self.signature(node, params, relaxed, typed)
        if node.attrs["generator"]:
            lines = lines + [f"if (false) {{\n{self.indent}yield;\n}}"]
        return "\n".join([f"{head}({shown}){tail} {{"] + [ctx.indent(line) for line in lines])

    def reference_mark(self, node, ctx):
        plain = not node.attrs["generator"] or not self.layout(ctx).delegates
        return "&" if node.attrs["by_ref"] and plain else ""

    def open_Func(self, node, ctx):
        return self.function(node, ctx, f"function {self.reference_mark(node, ctx)}{ctx.def_name()}")

    def open_Closure(self, node, ctx):
        owned = {p.name for p in ctx.params()}
        captures = [f"&{name}" for name in ctx.captures if name not in owned]
        uses = f" use ({', '.join(captures)})" if captures else ""
        return self.function(node, ctx, f"{ctx.name} = function {self.reference_mark(node, ctx)}", uses)

    def close_Closure(self, node, ctx):
        return "};"

    def open_Class(self, node, ctx):
        layout = self.layout(ctx)
        parent = layout.parent_text.get(node.nid)
        interfaces = layout.implemented(node.nid)
        inherited = node.nid in layout.parent_node.values()
        word = "abstract " if node.attrs["abstract"] \
            else "final " if node.attrs["final"] and not inherited else ""
        lines = [] if node.origin == "php" else ["#[\\AllowDynamicProperties]"]
        lines.append(f"{word}class {ctx.def_name()}" + (f" extends {parent}" if parent else "")
                     + (f" implements {', '.join(interfaces)}" if interfaces else "") + " {")
        for index, prop in enumerate(self.constants(ctx.props, node)):
            shape = layout.prop_shapes.get((node.nid, index))
            if shape is None:
                continue
            name, member, visibility = shape
            if member == "const":
                lines.append(ctx.indent(f"{visibility} const {name} = {prop.default or 'null'};"))
                continue
            static = "static " if member == "static" else ""
            default = f" = {prop.default}" if prop.default is not None else ""
            lines.append(ctx.indent(f"{visibility} {static}${name}{default};"))
        return "\n".join(lines)

    def open_Method(self, node, ctx):
        shape = self.layout(ctx).shapes[node.nid]
        words = f"{shape.visibility} {'static ' if shape.static else ''}function {shape.name}"
        typed = shape.name.lower() not in MAGIC_ARITY
        returns = f": {shape.returns}" if shape.returns else ""
        if shape.abstract:
            shown, _ = self.signature(node, self.constants(ctx.params), shape.relaxed, typed)
            return f"abstract {words}({shown}){returns};"
        return self.function(node, ctx, words, returns, relaxed=shape.relaxed, typed=typed)

    def close_Method(self, node, ctx):
        return "" if self.layout(ctx).shapes[node.nid].abstract else "}"

    def emit_Return(self, node, ctx):
        value = ctx.arg("value")
        frame = ctx._lifter.frame
        if frame.kind == "Method" and self.layout(ctx).shapes[frame.node.nid].returns == "void":
            return "return;"
        return f"return {'null' if value is None else value};"

    def jump(self, word, node, ctx):
        layout = self.layout(ctx)
        seq = layout.owner_seq.get(node.nid)
        return self.leave(layout, seq, word, ctx.level, node.nid)

    def emit_Break(self, node, ctx):
        return self.jump("break", node, ctx)

    def emit_Continue(self, node, ctx):
        return self.jump("continue", node, ctx)

    def emit_Throw(self, node, ctx):
        return f"throw __throwable({ctx.arg('value')});"

    def emit_Opaque(self, node, ctx):
        text = node.attrs["text"].strip()
        body = self.opaque_body(node, ctx, text)
        if body is None:
            return self.finish_used(ctx, "")
        pairs = [(local_variable(n), v) for n, v in zip(node.attrs["names"], ctx.args("uses"))
                 if n.lstrip("$") not in ("this", "GLOBALS")]
        lines = [f"{inner} = {outer};" for inner, outer in pairs]
        lines.append(body)
        lines.extend(f"{outer} = {inner} ?? null;" for inner, outer in pairs)
        if ctx.used and not node.attrs["is_expr"]:
            lines.append(f"{ctx.name} = null;")
        return "\n".join(line for line in lines if line)

    def opaque_body(self, node, ctx, text):
        expression = node.attrs["is_expr"]
        if not text.rstrip(";"):
            return None if expression else ""
        text = text.rstrip(";")
        bare = skeleton(text)
        if bare is not None:
            bare = without_inner_scopes(bare)
        encodable = not any(0xd800 <= ord(c) < 0xe000 for c in text)
        end = "\n" if "//" in text or "#" in text else ""
        if bare is not None and (APPEND_VALUE.search(bare) if expression else UNREADABLE.search(bare)):
            return None
        safe = bare is not None and encodable and not MISPLACED.search(bare) \
            and not DECLARES.search(bare)
        frame = ctx._lifter.frame
        if safe and not INNER_SCOPE.search(bare):
            if YIELDS.search(bare) and not (frame.node is not None and frame.node.attrs.get("generator")):
                return None
            scope = self.scope_class(ctx)
            for found in SCOPED.finditer(bare):
                word = (found.group(1) or found.group(2)).lower()
                if scope is None or word == "parent" \
                        and self.layout(ctx).parent_text.get(scope.nid) is None:
                    return None
        elif safe and (YIELDS.search(bare) or SCOPED.search(bare)):
            safe = False
        if safe and STATIC_VARIABLE.search(bare) and self.layout(ctx).static_texts > 1:
            safe = False
        if safe and frame.kind == "Method" and re.search(r"\breturn\b", bare) and (
                self.layout(ctx).shapes[frame.node.nid].returns == "void" or re.search(r"\breturn\s*;", bare)):
            safe = False
        if safe and expression:
            return f"{ctx.name} = ({text}{end});"
        if safe:
            return f"{text}{end};"
        if expression:
            return f"{ctx.name} = eval({string(f'return ({text}{end});')});"
        evaluated = f"eval({string(f'{text}{end};')});"
        if bare is not None and DECLARES.search(bare):
            flag = f"$GLOBALS['__declared{node.nid}']"
            return f"if (empty({flag})) {{\n{self.indent}{flag} = true;\n{self.indent}{evaluated}\n}}"
        return evaluated

    def expr_VarVar(self, node, ctx):
        name, value = ctx.arg("name"), ctx.arg("value")
        place = f"${{{name if VARIABLE.match(name) else f'__str({name})'}}}"
        return f"({place} = {value})" if value is not None else f"({place} ?? null)"

    def emit_RefAssign(self, node, ctx):
        return f"{ctx.name} = &{ctx.arg('source')};"

    def expr_ErrorSuppress(self, node, ctx):
        return f"(@{ctx.arg('value')})"

    def expr_Isset(self, node, ctx):
        texts = [ctx.arg("first")] + ctx.args("rest")
        names = [t for t in texts if VARIABLE.match(t)]
        tests = [f"isset({', '.join(names)})"] if names else []
        tests.extend(f"({t}) !== null" for t in texts if not VARIABLE.match(t))
        return f"({' && '.join(tests)})"

    def expr_Empty(self, node, ctx):
        return f"empty({ctx.arg('value')})"

    def expr_MagicConst(self, node, ctx):
        return node.attrs["name"]

    def expr_Superglobal(self, node, ctx):
        return f"${node.attrs['name']}"

    def expr_GenYield(self, node, ctx):
        value, key = ctx.arg("value"), ctx.arg("key")
        if node.attrs["delegate"]:
            if value is None:
                value = "[]"
            elif node.origin != "php":
                value = f"__iter({value})"
            return f"(yield from {value})"
        if value is None:
            return "(yield)"
        return f"(yield {value})" if key is None else f"(yield {key} => {value})"


def lift_program(program, pool=None, resolver=None):
    return base.lift(program, "php", Emitter(), pool, resolver)


def main(argv):
    if len(argv) != 1:
        print("usage: python3 -m lifting.php <program.json>", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(lift_program(Program.load(argv[0])).encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
