import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { dirname, join, posix } from 'node:path';
import { after, test } from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { gunzipSync } from 'node:zlib';
import { digest, installedDependencies, migration } from './migrate-native-dependencies.mjs';

const directory = dirname(fileURLToPath(import.meta.url));
const require = createRequire(join(directory, 'package.json'));
const { yarnRoot, versions } = installedDependencies();
const sourceFiles = {};
// Require the exact reviewed installed state before loading any dependency code.
for (const declaration of migration.files) {
  sourceFiles[declaration.path] = digest(await readFile(join(yarnRoot, declaration.path)));
  assert.equal(sourceFiles[declaration.path], declaration.patched_sha256);
}
for (const [relative, expected] of Object.entries(migration.unchanged_contract_files)) {
  sourceFiles[relative] = digest(await readFile(join(yarnRoot, relative)));
  assert.equal(sourceFiles[relative], expected);
}
const renovateRoot = dirname(require.resolve('renovate/package.json'));
const renovateRequire = createRequire(join(renovateRoot, 'package.json'));
const yarnRequire = createRequire(join(yarnRoot, 'package.json'));
const { tgzUtils } = renovateRequire('@yarnpkg/core');
const { ZipFS } = yarnRequire('@yarnpkg/libzip');
const { constants } = yarnRequire('@yarnpkg/fslib');
const cache = renovateRequire('cacache');
const native = (relative) => import(pathToFileURL(join(renovateRoot, 'dist', relative)));
await (await native('logger/index.js')).init();
const { PackageCacheFile } = await native('util/cache/package/impl/file.js');
const archiveBytes = await readFile(join(directory, 'fixtures/ordinary-archive.json'));
const archiveFixture = JSON.parse(archiveBytes);
const gzip = Buffer.from(archiveFixture.gzip_bytes_hex, 'hex');
const raw = gunzipSync(gzip);
assert.equal(digest(gzip), archiveFixture.gzip_sha256);
assert.equal(digest(raw), archiveFixture.tar_sha256);
const observations = {
  schema_version: '1.0.0',
  kind: 'bounded_native_dependency_compatibility',
  source_revision: process.env.GITHUB_SHA ?? null,
  node: process.version,
  installed_versions: versions,
  installed_yarn_file_sha256: sourceFiles,
  archive_fixture_sha256: digest(archiveBytes),
  archive_cases: [],
};
after(async () => {
  observations.status = observations.archive_cases.length === 6 && observations.cache ? 'passed' : 'failed_or_incomplete';
  if (process.env.RENOVATE_COMPATIBILITY_EVIDENCE_PATH) {
    await writeFile(process.env.RENOVATE_COMPATIBILITY_EVIDENCE_PATH, JSON.stringify(observations, null, 2) + '\n');
  }
  assert.equal(observations.status, 'passed', 'Every archive and cache compatibility check must finish');
});

function snapshot(zip) {
  const entries = [];
  function visit(parent) {
    for (const name of zip.readdirSync(parent).sort()) {
      const path = posix.join(parent, name);
      const stats = zip.lstatSync(path);
      const entry = { path, mode: stats.mode & 0o777, mtime_ms: stats.mtimeMs };
      assert.equal(stats.mtimeMs, constants.SAFE_TIME * 1000);
      if (stats.isSymbolicLink()) entry.link = zip.readlinkSync(path);
      else if (stats.isDirectory()) entry.directory = true;
      else entry.content = zip.readFileSync(path).toString('base64');
      entries.push(entry);
      if (stats.isDirectory()) visit(path);
    }
  }
  visit('/projection');
  return entries;
}

for (const [format, bytes] of [['tar', raw], ['gzip', gzip]]) {
  for (const mode of ['direct', 'default-worker', 'async']) {
    test(`Yarn ${mode} preserves ordinary ${format} archive contents, paths and modes`, async () => {
      const options = { stripComponents: 1, prefixPath: '/projection', compressionLevel: 0 };
      let zip;
      if (mode === 'direct') {
        zip = new ZipFS(null, { level: 0 });
      } else {
        const configuration = {
          get: (key) => ({ taskPoolMode: 'async', taskPoolConcurrency: 2, compressionLevel: 0 })[key],
        };
        zip = await tgzUtils.convertToZip(bytes, mode === 'async' ? { ...options, configuration } : options);
      }
      let entries;
      try {
        if (mode === 'direct') await tgzUtils.extractArchiveTo(bytes, zip, options);
        entries = snapshot(zip);
        assert.deepEqual(entries, archiveFixture.expected_entries);
      } finally {
        zip.discardAndClose();
      }
      observations.archive_cases.push({ format, mode, input_sha256: digest(bytes), entries: entries.length });
    });
  }
}

test('Renovate reads the prior cache format and preserves cache expiry and garbage collection', async (context) => {
  const fixtureBytes = await readFile(join(directory, 'fixtures/cacache-20.json'));
  const fixture = JSON.parse(fixtureBytes);
  assert.equal(fixture.producer.cacache, '20.0.4');
  const data = Buffer.from(fixture.expected_value);
  const warmKey = `${fixture.namespace}-${fixture.key}`;
  const contentDigest = createHash('sha512').update(data).digest('hex');
  const contentPath = `content-v2/sha512/${contentDigest.slice(0, 2)}/${contentDigest.slice(2, 4)}/${contentDigest.slice(4)}`;
  const keyDigest = digest(warmKey);
  const indexPath = `index-v5/${keyDigest.slice(0, 2)}/${keyDigest.slice(2, 4)}/${keyDigest.slice(4)}`;
  assert.equal(fixture.files.length, 2);
  assert.deepEqual(new Set(fixture.files.map((file) => file.path)), new Set([contentPath, indexPath]));
  const temporary = await mkdtemp(join(tmpdir(), 'ctw-native-cache-'));
  context.after(async () => {
    try {
      await rm(temporary, { recursive: true, force: true });
    } catch (error) {
      delete observations.cache;
      throw error;
    }
  });
  const path = join(temporary, 'cache with spaces');
  for (const file of fixture.files) {
    assert.match(file.bytes_hex, /^(?:[0-9a-f]{2})+$/);
    const bytes = Buffer.from(file.bytes_hex, 'hex');
    if (file.path === contentPath) assert.deepEqual(bytes, data);
    else {
      const [checksum, json] = bytes.toString('utf8').trimStart().split('\t');
      assert.equal(checksum, createHash('sha1').update(json).digest('hex'));
      const record = JSON.parse(json);
      assert.equal(record.key, warmKey);
      assert.equal(record.size, data.length);
      assert.equal(record.integrity, `sha512-${Buffer.from(contentDigest, 'hex').toString('base64')}`);
      assert.equal(record.time, fixture.producer.clock_epoch_ms);
      assert.deepEqual(record.metadata, { expiry: 4102444800000 });
    }
    const target = join(path, file.path);
    await mkdir(dirname(target), { recursive: true });
    await writeFile(target, bytes);
  }
  const actual = new PackageCacheFile(path);
  assert.deepEqual(await actual.readRaw(fixture.namespace, fixture.key), data);
  assert.equal(await actual.readRaw('audit', 'absent'), undefined);
  await actual.writeRaw('audit', 'live', Buffer.from('live data'), 3600);
  assert.deepEqual(await actual.readRaw('audit', 'live'), Buffer.from('live data'));
  await actual.writeRaw('audit', 'expired', Buffer.from('expired data'), -60);
  assert.equal(await actual.readRaw('audit', 'expired'), undefined);
  await cache.put(path, 'audit-no-metadata', Buffer.from('ordinary cache data'));
  const contents = [];
  for await (const entry of cache.ls.stream(path)) contents.push(entry);
  assert.deepEqual(new Set(contents.map((entry) => entry.key)), new Set([warmKey, 'audit-live', 'audit-expired', 'audit-no-metadata']));
  assert.ok(contents.find((entry) => entry.key === 'audit-live').metadata.expiry > Date.now());
  assert.ok((await readFile(join(path, 'CACHEDIR.TAG'), 'utf8')).startsWith('Signature: 8a477f597d28d172789f06886806bc55'));
  await actual.destroy();
  assert.deepEqual(new Set(Object.keys(await cache.ls(path))), new Set([warmKey, 'audit-live']));
  assert.deepEqual(await actual.readRaw(fixture.namespace, fixture.key), data);
  await actual.rm('audit', 'live');
  assert.equal(await actual.readRaw('audit', 'live'), undefined);
  const stats = await cache.verify(path);
  assert.equal(stats.verifiedContent, 1);
  assert.equal(stats.keptSize, data.length);
  for (const field of ['reclaimedCount', 'reclaimedSize']) assert.equal(typeof stats[field], 'number');
  assert.equal(typeof stats.runTime.total, 'number');
  observations.cache = {
    fixture_sha256: digest(fixtureBytes),
    producer: fixture.producer,
    checks: ['actual Renovate PackageCacheFile', 'cacache20 warm read', 'missing key', 'write and read', 'expiry', 'ls.stream metadata', 'destroy garbage collection', 'CACHEDIR.TAG', 'explicit removal and verify', 'path with spaces'],
    verified_content: stats.verifiedContent,
  };
});
