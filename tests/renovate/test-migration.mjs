import assert from 'node:assert/strict';
import { copyFile, mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { applyYarnTarMigration, digest, installedDependencies, migration, planFileMigration } from './migrate-native-dependencies.mjs';

// Run immediately after npm ci, before loading or patching the installed Yarn code.
const { yarnRoot } = installedDependencies();
const files = [...migration.files.map((item) => item.path), ...Object.keys(migration.unchanged_contract_files)];
const preimages = new Map(await Promise.all(files.map(async (path) => [path, await readFile(join(yarnRoot, path))])));
for (const declaration of migration.files) {
  assert.equal(digest(preimages.get(declaration.path)), declaration.upstream_sha256, 'Migration tests require a fresh npm ci installation');
}

async function fixture(context) {
  const path = await mkdtemp(join(tmpdir(), 'ctw-yarn-migration-'));
  context.after(() => rm(path, { recursive: true, force: true }));
  for (const relative of files) {
    const target = join(path, relative);
    await mkdir(dirname(target), { recursive: true });
    await copyFile(join(yarnRoot, relative), target);
  }
  return path;
}

test('the two-file migration is exact and idempotent', async (context) => {
  const root = await fixture(context);
  const first = await applyYarnTarMigration(root);
  assert.equal(first.files.filter((item) => item.changed).length, 2);
  const second = await applyYarnTarMigration(root);
  assert.equal(second.files.filter((item) => item.changed).length, 0);
  for (const declaration of migration.files) {
    assert.equal(digest(await readFile(join(root, declaration.path))), declaration.patched_sha256);
  }
});

test('an unrecognized upstream file prevents every patch write', async (context) => {
  const root = await fixture(context);
  const worker = join(root, 'lib/worker-zip/index.js');
  await writeFile(worker, Buffer.concat([await readFile(worker), Buffer.from('\n// altered input\n')]));
  await assert.rejects(applyYarnTarMigration(root), /Unrecognized upstream file/);
  assert.deepEqual(await readFile(join(root, 'lib/tgzUtils.js')), preimages.get('lib/tgzUtils.js'));
});

test('tampering with an already migrated file is rejected', async (context) => {
  const root = await fixture(context);
  await applyYarnTarMigration(root);
  const path = join(root, 'lib/tgzUtils.js');
  await writeFile(path, Buffer.concat([await readFile(path), Buffer.from('\n// altered result\n')]));
  await assert.rejects(applyYarnTarMigration(root), /Unrecognized upstream file/);
});

test('a changed planned output digest is rejected before installation', () => {
  const declaration = { ...migration.files[0], patched_sha256: '0'.repeat(64) };
  assert.throws(() => planFileMigration(preimages.get(declaration.path), declaration), /Planned migration digest differs/);
});

for (const relative of Object.keys(migration.unchanged_contract_files)) {
  test(`an unreviewed ${relative} worker contract prevents patching`, async (context) => {
    const root = await fixture(context);
    const path = join(root, relative);
    await writeFile(path, Buffer.concat([await readFile(path), Buffer.from('\n// changed contract\n')]));
    await assert.rejects(applyYarnTarMigration(root), /Unsupported worker contract/);
    assert.deepEqual(await readFile(join(root, 'lib/tgzUtils.js')), preimages.get('lib/tgzUtils.js'));
  });
}
