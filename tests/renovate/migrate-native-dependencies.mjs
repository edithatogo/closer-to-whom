import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { lstat, readFile, realpath, rename, rm, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const directory = dirname(fileURLToPath(import.meta.url));
const require = createRequire(join(directory, 'package.json'));
export const migration = JSON.parse(await readFile(join(directory, 'yarn-tar8-migration.json'), 'utf8'));
export const digest = (value) => createHash('sha256').update(value).digest('hex');

// Resolving package metadata does not load any Yarn or Renovate implementation.
export function installedDependencies() {
  const renovateRoot = dirname(require.resolve('renovate/package.json'));
  const renovateRequire = createRequire(join(renovateRoot, 'package.json'));
  const yarnRoot = dirname(renovateRequire.resolve('@yarnpkg/core/package.json'));
  const yarnRequire = createRequire(join(yarnRoot, 'package.json'));
  const versions = {
    renovate: require('renovate/package.json').version,
    yarn_core: renovateRequire('@yarnpkg/core/package.json').version,
    tar: yarnRequire('tar/package.json').version,
    cacache: renovateRequire('cacache/package.json').version,
  };
  for (const [name, version] of Object.entries(versions)) {
    assert.equal(version, migration[`${name}_version`], `Unreviewed dependency version: ${name}`);
  }
  return { yarnRoot, versions };
}

export function planFileMigration(source, declaration) {
  const observed = digest(source);
  if (observed === declaration.patched_sha256) return { changed: false, source, observed };
  assert.equal(observed, declaration.upstream_sha256, `Unrecognized upstream file: ${declaration.path}`);
  let patched;
  if (declaration.path === 'lib/tgzUtils.js') {
    const text = source.toString('utf8');
    const start = text.indexOf('async function* parseTar(tgz) {');
    const end = text.indexOf('\nasync function extractArchiveTo', start);
    assert.ok(start >= 0 && end > start, 'Missing reviewed archive adapter boundaries');
    const parser = [
      'async function* parseTar(tgz) {',
      '    for await (const entry of tar.entries(tgz)) {',
      '        yield entry;',
      '    }',
      '}',
    ].join('\n');
    const originalBody = 'await miscUtils.bufferStream(entry)';
    const replacementBody = 'await miscUtils.bufferStream(stream_1.Readable.fromWeb(entry.body))';
    const next = text.slice(0, start) + parser + text.slice(end);
    assert.equal(next.split(originalBody).length, 2, 'Expected exactly one reviewed entry reader');
    patched = Buffer.from(next.replace(originalBody, replacementBody));
  } else if (declaration.path === 'lib/worker-zip/index.js') {
    // Use Yarn's actual worker and WorkerPool, without its old bundled archive parser.
    patched = Buffer.from([
      '// Local validator migration: use the unbundled, integrity-checked Yarn worker.',
      '"use strict";',
      'module.exports.getContent = () =>',
      '    `require(${JSON.stringify(require.resolve("./Worker.js"))});`;',
      '',
    ].join('\n'));
  } else {
    throw new Error(`Unsupported migration target: ${declaration.path}`);
  }
  assert.equal(digest(patched), declaration.patched_sha256, `Planned migration digest differs: ${declaration.path}`);
  return { changed: true, source: patched, observed };
}

async function readRegularFile(path) {
  assert.equal((await lstat(path)).isFile(), true, `Migration target must be a regular file: ${path}`);
  return readFile(path);
}

export async function applyYarnTarMigration(yarnRoot) {
  const canonicalRoot = await realpath(yarnRoot);
  assert.deepEqual(migration.files.map((item) => item.path), ['lib/tgzUtils.js', 'lib/worker-zip/index.js']);
  assert.deepEqual(Object.keys(migration.unchanged_contract_files), ['lib/worker-zip/Worker.js', 'lib/TaskPool.js']);
  const targetPath = async (relative) => {
    const path = join(canonicalRoot, relative);
    assert.equal(await realpath(path), path, `Migration path must remain inside its resolved install without symlinks: ${relative}`);
    return path;
  };
  // Validate every source and worker contract before changing any installed byte.
  for (const [relative, expected] of Object.entries(migration.unchanged_contract_files)) {
    assert.equal(digest(await readRegularFile(await targetPath(relative))), expected, `Unsupported worker contract: ${relative}`);
  }
  const plans = [];
  for (const declaration of migration.files) {
    const path = await targetPath(declaration.path);
    const plan = planFileMigration(await readRegularFile(path), declaration);
    plans.push({ declaration, path, ...plan });
  }
  for (const plan of plans) {
    if (!plan.changed) continue;
    const temporary = `${plan.path}.ctw-migration-${process.pid}.tmp`;
    await writeFile(temporary, plan.source, { flag: 'wx' });
    try {
      await rename(temporary, plan.path);
    } finally {
      await rm(temporary, { force: true });
    }
  }
  const files = [];
  for (const plan of plans) {
    const actual = digest(await readRegularFile(plan.path));
    assert.equal(actual, plan.declaration.patched_sha256, `Installed migration digest differs: ${plan.declaration.path}`);
    files.push({ ...plan.declaration, observed_before_sha256: plan.observed, observed_after_sha256: actual, changed: plan.changed });
  }
  return { status: 'passed', files };
}

async function main() {
  const { yarnRoot, versions } = installedDependencies();
  const result = await applyYarnTarMigration(yarnRoot);
  const manifest = JSON.parse(await readFile(join(directory, 'package.json'), 'utf8'));
  const evidence = {
    ...migration,
    ...result,
    source_revision: process.env.GITHUB_SHA ?? null,
    installed_versions: versions,
    overrides: manifest.overrides,
    package_lock_sha256: digest(await readFile(join(directory, 'package-lock.json'))),
    migration_declaration_sha256: digest(await readFile(join(directory, 'yarn-tar8-migration.json'))),
    migration_script_sha256: digest(await readFile(fileURLToPath(import.meta.url))),
    npm_lifecycle_scripts: 'disabled_except_explicit_RE2_rebuild',
  };
  if (process.env.RENOVATE_INSTALLATION_EVIDENCE_PATH) {
    await writeFile(process.env.RENOVATE_INSTALLATION_EVIDENCE_PATH, JSON.stringify(evidence, null, 2) + '\n');
  }
  console.log(`Verified local Yarn ${versions.yarn_core} archive migration to tar ${versions.tar}; cacache ${versions.cacache}.`);
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) await main();
