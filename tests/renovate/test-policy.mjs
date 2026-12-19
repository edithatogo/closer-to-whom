import assert from 'node:assert/strict';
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
const { applyPackageRules } = await native('util/package-rules/index.js');
const { checkMinimumReleaseAge } = await native('util/minimum-release-age.js');
const actions = await native('modules/manager/github-actions/extract.js');
const pep621 = await native('modules/manager/pep621/extract.js');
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

const policyFor = (dependency) => applyPackageRules({ ...effective, ...dependency }, 'consumer-test');

test('the inherited schedule and all update types preserve explicit merge', async () => {
  assert.equal(effective.prHourlyLimit, 2);
  assert.equal(effective.prConcurrentLimit, 5);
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

test('runtime candidates stay on Python 3.14 and Rust stable', async () => {
  for (const manager of ['pep621', 'pyenv', 'mise', 'github-actions', 'dockerfile']) {
    const result = await policyFor({ manager, packageName: 'python' });
    const allowed = new RegExp(result.allowedVersions.slice(1, -1));
    for (const value of ['3.14', '3.14.11', '3.14-slim']) assert.ok(allowed.test(value));
    for (const value of ['3.13', '3.15', '3.15-slim', '3.140']) assert.ok(!allowed.test(value));
  }
  for (const manager of ['mise', 'rust-toolchain']) {
    assert.equal((await policyFor({ manager, packageName: 'rust', currentValue: 'stable' })).enabled, false);
  }
  observations.runtime = { python_series: '3.14', rust_channel: 'stable' };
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

test('the official PyPI datasource resolves the previously failed SciPy lookup', async () => {
  const registryUrl = 'https://pypi.org/pypi/';
  const result = await new PypiDatasource().getReleases({ packageName: 'scipy', registryUrl });
  assert.ok(result?.releases?.length > 0, 'Do not retire coverage while SciPy lookup remains broken');
  observations.scipy = { registry_url: registryUrl, release_count: result.releases.length };
});
