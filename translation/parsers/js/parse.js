'use strict';

const fs = require('fs');
const acorn = require('acorn');

function encode(key, value) {
  if (typeof value === 'bigint') return value.toString();
  if (value instanceof RegExp) return null;
  return value;
}

function main() {
  const source = fs.readFileSync(process.argv[2], 'utf8');
  const tree = acorn.parse(source, {
    ecmaVersion: 'latest',
    sourceType: 'script',
    ranges: true,
    allowReturnOutsideFunction: true,
    allowHashBang: true,
  });
  fs.writeFileSync(1, JSON.stringify(tree, encode));
}

try {
  main();
} catch (error) {
  process.stderr.write(`${error.message}\n`);
  process.exitCode = 1;
}
