import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';

// Read the native artifact's expected hash from its integrity-locked npm package
// before loading executable native code. Reject missing hashes and local fallbacks.
const require = createRequire(import.meta.url);
const renovateRequire = createRequire(require.resolve('renovate/package.json'));
const packagePath = renovateRequire.resolve('re2/package.json');
const metadata = JSON.parse(await readFile(packagePath, 'utf8'));
let platform = process.platform;
if (platform === 'linux' && !process.report.getReport().header.glibcVersionRuntime) {
  platform = 'linux-musl';
}
const target = `${platform}-${process.arch}-${process.versions.modules}`;
const expected = metadata.artifactHashes?.[target];
assert.match(expected ?? '', /^sha256:[0-9a-f]{64}$/, `No pinned RE2 binary for ${target}`);
const binary = await readFile(join(dirname(packagePath), 'build/Release/re2.node'));
const actual = `sha256:${createHash('sha256').update(binary).digest('hex')}`;
assert.equal(actual, expected, 'RE2 binary does not match its locked package metadata');
console.log(`RE2 ${metadata.version} ${target} verified against ${expected}`);
