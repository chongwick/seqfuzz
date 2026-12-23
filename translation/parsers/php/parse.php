<?php
require __DIR__ . '/vendor/autoload.php';

use PhpParser\Error;
use PhpParser\Node;
use PhpParser\ParserFactory;

function export_value($value)
{
    if ($value instanceof Node) {
        $out = [
            'nodeType' => $value->getType(),
            'start' => $value->getStartFilePos(),
            'end' => $value->getEndFilePos(),
        ];
        foreach ($value->getSubNodeNames() as $name) {
            $out[$name] = export_value($value->$name);
        }
        return $out;
    }
    if (is_array($value)) {
        return array_map('export_value', $value);
    }
    if (is_string($value) && !mb_check_encoding($value, 'UTF-8')) {
        return ['base64' => base64_encode($value)];
    }
    if (is_float($value) && !is_finite($value)) {
        return ['float' => is_nan($value) ? 'nan' : ($value > 0 ? 'inf' : '-inf')];
    }
    return $value;
}

function fail(string $message): void
{
    fwrite(STDERR, $message . "\n");
    exit(1);
}

if ($argc !== 2) {
    fail('usage: parse.php <file>');
}
$source = file_get_contents($argv[1]);
if ($source === false) {
    fail('cannot read ' . $argv[1]);
}
try {
    $statements = (new ParserFactory())->createForNewestSupportedVersion()->parse($source);
} catch (Error $error) {
    fail($error->getMessage());
}
$flags = JSON_PRESERVE_ZERO_FRACTION | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR;
echo json_encode(export_value($statements), $flags, 1000000);
