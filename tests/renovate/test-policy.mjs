import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFile, readdir, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { after, test } from 'node:test';
import { pathToFileURL } from 'node:url';

// Use the official validator's own resolver, rule matcher and managers.
const require = createRequire(import.meta.url);
const root = dirname(require.resolve('renovate/package.json'));
const native = (path) => import(pathToFileURL(join(root, 'dist', path)));
const { init } = await native('logger/index.js');
await init();
const { GlobalConfig } = await native('config/global.js');
GlobalConfig.set({ localDir: process.cwd(), platform: 'github' });
const { getConfig } = await native('config/defaults.js');
const { resolveConfigPresets } = await native('config/presets/index.js');
const { mergeChildConfig } = await native('config/utils.js');
const { getManagerConfig } = await native('config/index.js');
const { getMatchingFiles } = await native('workers/repository/extract/file-match.js');
const { applyPackageRules } = await native('util/package-rules/index.js');
const { checkMinimumReleaseAge } = await native('util/minimum-release-age.js');
const actions = await native('modules/manager/github-actions/extract.js');
const pep621 = await native('modules/manager/pep621/extract.js');
const mise = await native('modules/manager/mise/extract.js');
const pyenv = await native('modules/manager/pyenv/extract.js');
const dockerfile = await native('modules/manager/dockerfile/extract.js');
const rustToolchain = await native('modules/manager/rust-toolchain/extract.js');
const npm = await native('modules/manager/npm/extract/index.js');
const { regexEngineStatus } = await native('util/regex.js');
const { PypiDatasource } = await native('modules/datasource/pypi/index.js');
const configText = await readFile('renovate.json', 'utf8');
const config = JSON.parse(configText);
const { config: resolved } = await resolveConfigPresets(config);
const effective = mergeChildConfig(getConfig(), resolved);
const observations = {
  kind: 'validation_observations_not_hosted_updater_acceptance',
  source_revision: process.env.GITHUB_SHA ?? null,
  renovate_version: require(join(root, 'package.json')).version,
  configuration_sha256: createHash('sha256').update(configText).digest('hex'),
  resolved_configuration_sha256: createHash('sha256').update(JSON.stringify(resolved)).digest('hex'),
  extends: config.extends,
};
after(async () => {
  if (process.env.RENOVATE_EVIDENCE_PATH) {
    await writeFile(process.env.RENOVATE_EVIDENCE_PATH, JSON.stringify(observations, null, 2) + '\n');
  }
});

const policyFor = (dependency) => applyPackageRules({
  ...effective,
  ...dependency,
  packageName: dependency.packageName ?? dependency.depName,
}, 'consumer-test');

test('native validation retains the RE2 regex engine', () => {
  assert.equal(regexEngineStatus.type, 'available', 'Do not accept less accurate RegExp fallback');
  observations.regex_engine = 're2';
});

test('the inherited schedule and all update types preserve explicit merge', async () => {
  assert.equal(effective.prHourlyLimit, 2);
  assert.equal(effective.prConcurrentLimit, 2);
  assert.equal(effective.rangeStrategy, 'auto');
  assert.equal(effective.vulnerabilityAlerts.enabled, true);
  const maintenance = await policyFor({ updateType: 'lockFileMaintenance' });
  assert.equal(maintenance.automerge, false);
  assert.equal(maintenance.platformAutomerge, false);
  for (const updateType of ['digest', 'pin', 'patch', 'minor', 'major', 'lockFileMaintenance']) {
    for (const dependency of [
      { manager: 'github-actions', datasource: 'github-tags', packageName: 'actions/checkout' },
      { manager: 'pep621', datasource: 'pypi', packageName: 'scipy' },
      { manager: 'dockerfile', datasource: 'docker', packageName: 'python' },
    ]) {
      const result = await policyFor({ ...dependency, updateType });
      assert.equal(result.automerge, false, `${dependency.manager}:${updateType}`);
      assert.equal(result.platformAutomerge, false, `${dependency.manager}:${updateType}`);
    }
  }
  observations.review_policy = 'all_update_types_require_explicit_merge';
});

test('Python release cooldown and security exception retain the central behavior', async () => {
  const dependency = { manager: 'pep621', datasource: 'pypi', packageName: 'scipy', updateType: 'patch' };
  const routine = await policyFor(dependency);
  const yesterday = new Date(Date.now() - 86400000).toISOString();
  assert.equal(checkMinimumReleaseAge(routine, yesterday).isPending, true);
  assert.equal(checkMinimumReleaseAge(routine, undefined).isPending, true);
  const security = await policyFor({ ...dependency, isVulnerabilityAlert: true, force: effective.vulnerabilityAlerts });
  assert.equal(checkMinimumReleaseAge(security, yesterday).isPending, false);
  assert.equal(security.automerge, false);
  assert.equal(security.platformAutomerge, false);
  observations.cooldown = 'native_central_rule_and_security_exception_verified';
});

test('native runtime extraction stays on Python 3.14 and Rust stable', async () => {
  const sources = [
    ['pep621', 'pyproject.toml', pep621],
    ['pyenv', '.python-version', pyenv],
    ['mise', 'mise.toml', mise],
    ['dockerfile', 'Dockerfile', dockerfile],
    ['dockerfile', 'containers/huggingface.Dockerfile', dockerfile],
    ['rust-toolchain', 'rust-toolchain.toml', rustToolchain],
    ...(await readdir('.github/workflows'))
      .filter((name) => /\.ya?ml$/.test(name))
      .map((name) => ['github-actions', join('.github/workflows', name), actions]),
  ];
  const python = [];
  const rust = [];
  for (const [manager, path, extractor] of sources) {
    const extracted = await extractor.extractPackageFile(await readFile(path, 'utf8'), path, {});
    for (const dependency of extracted?.deps ?? []) {
      const name = dependency.depName ?? dependency.packageName;
      if (!['python', 'rust'].includes(name)) continue;
      const result = await policyFor({ ...dependency, manager });
      const record = {
        file: path,
        manager,
        name,
        package_name: result.packageName,
        current_value: dependency.currentValue,
      };
      if (name === 'python') {
        assert.equal(result.allowedVersions, '/^3\\.14(?:\\.|-|$)/', `${path}: ${result.packageName}`);
        const allowed = new RegExp(result.allowedVersions.slice(1, -1));
        for (const value of ['3.14', '3.14.11', '3.14-slim']) assert.ok(allowed.test(value));
        for (const value of ['3.13', '3.15', '3.15.3', '3.15-slim', '3.140']) assert.ok(!allowed.test(value));
        python.push(record);
      } else {
        assert.equal(dependency.currentValue, 'stable', path);
        assert.equal(result.enabled, false, path);
        rust.push(record);
      }
    }
  }
  assert.deepEqual(new Set(python.map((dep) => dep.manager)), new Set(['pep621', 'pyenv', 'mise', 'github-actions', 'dockerfile']));
  assert.deepEqual(new Set(python.map((dep) => dep.package_name)), new Set(['python', 'python/cpython', 'actions/python-versions']));
  assert.deepEqual(new Set(rust.map((dep) => dep.manager)), new Set(['mise', 'rust-toolchain']));
  observations.runtime = { python_series: '3.14', rust_channel: 'stable', python, rust };
});

test('every external Action pin has native update coverage and remains grouped', async () => {
  const inventory = [];
  for (const file of (await readdir('.github/workflows')).filter((name) => /\.ya?ml$/.test(name))) {
    const path = join('.github/workflows', file);
    const content = await readFile(path, 'utf8');
    const extracted = await actions.extractPackageFile(content, path);
    const refs = [...content.matchAll(/^\s*(?:-\s+)?uses:\s*([^\s@]+)@([0-9a-f]{40})\b/gm)];
    const dependencies = (extracted?.deps ?? []).filter((dep) => ['action', 'workflow'].includes(dep.depType));
    assert.equal(dependencies.length, refs.length, path);
    for (const dependency of dependencies) {
      assert.match(dependency.currentDigest, /^[0-9a-f]{40}$/, path);
      assert.ok(dependency.currentValue, `${path}: ${dependency.depName} has no version comment`);
      assert.equal(dependency.skipReason, undefined, `${path}: ${dependency.depName}`);
      const rule = await policyFor({ ...dependency, manager: 'github-actions' });
      assert.equal(rule.pinDigests, true);
      assert.equal(rule.groupName, 'github-actions');
      inventory.push({ file: path, name: dependency.depName, ref: dependency.currentValue, digest: dependency.currentDigest });
    }
  }
  assert.ok(inventory.length > 0);
  observations.actions = inventory;
});

test('the reusable maintenance workflow has native branch-digest update coverage', async () => {
  const path = '.github/workflows/merge-conflict-reconcile.yml';
  const extracted = await actions.extractPackageFile(await readFile(path, 'utf8'), path);
  const dependencies = (extracted?.deps ?? []).filter((dep) => dep.depType === 'workflow');
  assert.equal(dependencies.length, 1);
  const dependency = dependencies[0];
  assert.equal(dependency.depName, 'edithatogo/repository-standards');
  assert.equal(dependency.currentValue, 'main');
  assert.match(dependency.currentDigest, /^[0-9a-f]{40}$/);
  assert.equal(dependency.datasource, 'github-digest');
  assert.equal(dependency.versioning, 'exact');
  assert.equal(dependency.skipReason, undefined);
  const rule = await policyFor({ ...dependency, manager: 'github-actions', updateType: 'digest' });
  assert.equal(rule.pinDigests, true);
  assert.equal(rule.groupName, 'github-actions');
  assert.equal(rule.automerge, false);
  assert.equal(rule.platformAutomerge, false);
  observations.reusable_workflow = {
    file: path, name: dependency.depName, ref: dependency.currentValue,
    digest: dependency.currentDigest, datasource: dependency.datasource,
    versioning: dependency.versioning,
  };
});

test('PEP 621 extraction includes SciPy, dedicated groups and the existing uv lock', async () => {
  const text = await readFile('pyproject.toml', 'utf8');
  const extracted = await pep621.extractPackageFile(text, 'pyproject.toml');
  assert.ok(extracted);
  assert.ok(extracted.lockFiles.includes('uv.lock'));
  assert.equal(extracted.extractedConstraints.python, '==3.14.*');
  const names = extracted.deps.map((dep) => dep.packageName ?? dep.depName);
  assert.ok(names.includes('scipy'));
  if (text.includes('pytest-gremlins')) assert.ok(names.includes('pytest-gremlins'));
  observations.python = { manifest: 'pyproject.toml', lockfiles: extracted.lockFiles, dependencies: names };
});

test('native npm discovery admits only the tracked validator manifest through inherited exclusions', () => {
  const manifest = 'tests/renovate/package.json';
  const manager = { ...getManagerConfig(effective, 'npm'), manager: 'npm' };
  const tracked = execFileSync('git', ['ls-files', '-z'], { encoding: 'utf8' })
    .split('\0').filter((path) => /(^|\/)package\.json$/.test(path)).sort();
  assert.deepEqual(manager.includePaths, [manifest]);
  assert.deepEqual(tracked, manager.includePaths,
    'A new tracked npm manifest requires an explicit discovery-scope review');
  assert.ok(effective.ignorePaths.includes('**/tests/**'));
  assert.deepEqual(manager.ignorePaths, effective.ignorePaths.filter((path) => path !== '**/tests/**'));
  assert.deepEqual(getManagerConfig(effective, 'pep621').ignorePaths, effective.ignorePaths);
  assert.deepEqual(getManagerConfig(effective, 'github-actions').ignorePaths, effective.ignorePaths);

  const excluded = [
    'package.json',
    'tests/package.json',
    'tests/other/package.json',
    'tests/renovate-extra/package.json',
    'tests/renovate/nested/package.json',
    'tests/renovate/fixtures/package.json',
    'tests/renovate/__fixtures__/package.json',
    'tests/renovate/node_modules/example/package.json',
    'other/tests/renovate/package.json',
    'node_modules/example/package.json',
    'bower_components/example/package.json',
    'vendor/example/package.json',
    'examples/example/package.json',
    '__tests__/example/package.json',
    'test/example/package.json',
    '__fixtures__/example/package.json',
    '.mise/locks/example/package.json',
    '.config/mise/locks/example/package.json',
  ];
  const candidates = [manifest, 'tests/renovate/package-lock.json', ...excluded];
  const matched = getMatchingFiles(manager, candidates);
  assert.deepEqual(matched, [manifest]);
  assert.deepEqual(getMatchingFiles({
    ...manager,
    includePaths: effective.includePaths,
    ignorePaths: effective.ignorePaths,
  }, [manifest]), [], 'The inherited test exclusion must be exercised, not bypassed');
  observations.npm_discovery = {
    tracked_manifests: tracked,
    include_paths: manager.includePaths,
    inherited_ignore_paths: effective.ignorePaths,
    manager_ignore_paths: manager.ignorePaths,
    matched,
    excluded,
    qualification: 'native_resolved_file_discovery_not_hosted_updater_acceptance',
  };
});

test('native npm extraction covers the validator and its integrity lock', async () => {
  const manifest = 'tests/renovate/package.json';
  const lockfile = 'tests/renovate/package-lock.json';
  const text = await readFile(manifest, 'utf8');
  const declared = JSON.parse(text);
  assert.equal(declared.private, true);
  assert.equal(Object.hasOwn(declared, 'dependencies'), false);
  assert.deepEqual(declared.devDependencies, { renovate: observations.renovate_version });
  const extracted = await npm.extractPackageFile(text, manifest, {});
  assert.ok(extracted);
  assert.equal(extracted.managerData.npmLock, lockfile);
  const dependency = extracted.deps.find((dep) => dep.depName === 'renovate');
  assert.ok(dependency);
  assert.equal(dependency.depType, 'devDependencies');
  assert.equal(extracted.deps.some((dep) => dep.depType === 'dependencies'), false);
  assert.equal(dependency.currentValue, observations.renovate_version);
  const overrides = extracted.deps.filter((dep) => dep.depType === 'overrides');
  assert.deepEqual(new Map(overrides.map((dep) => [dep.depName, dep.currentValue])), new Map([
    ['tar', '8.2.2'],
    ['cacache', '21.0.2'],
    ['minimatch', '11.0.31'],
    ['glob', '15.0.20'],
  ]));
  for (const record of [dependency, ...overrides]) {
    assert.equal(record.skipReason, undefined);
    const rule = await policyFor({ ...record, manager: 'npm', updateType: 'patch' });
    assert.equal(rule.automerge, false);
    assert.equal(rule.platformAutomerge, false);
  }
  const lockText = await readFile(lockfile, 'utf8');
  observations.npm = {
    manifest,
    lockfile,
    lockfile_sha256: createHash('sha256').update(lockText).digest('hex'),
    version: dependency.currentValue,
    dependency_scope: 'development',
    overrides: overrides.map(({ depName, currentValue }) => ({ name: depName, version: currentValue })),
  };
});

test('the official PyPI datasource resolves the previously failed SciPy lookup', async () => {
  const registryUrl = 'https://pypi.org/pypi/';
  const result = await new PypiDatasource().getReleases({ packageName: 'scipy', registryUrl });
  assert.ok(result?.releases?.length > 0, 'Do not retire coverage while SciPy lookup remains broken');
  observations.scipy = { registry_url: registryUrl, release_count: result.releases.length };
});
