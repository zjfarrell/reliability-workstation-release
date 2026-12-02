import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync, rmSync, writeFileSync, readFileSync, mkdirSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {Projects} from '../../services/project-api/projects';
import {backup, projectFiles, restore, verify} from '../../services/project-api/ops';

function library() {
  const root = mkdtempSync(join(tmpdir(), 'rw-ops-'));
  const projects = new Projects(join(root, 'data'));
  const created = projects.create('Pump study');
  return {root, data: join(root, 'data'), projects, created};
}

test('a backup taken while the server is running restores into a new directory', t => {
  const {root, data, projects, created} = library();
  t.after(() => { projects.close(); rmSync(root, {recursive: true, force: true}); });
  const primary = projects.primary.project();
  const manifest = backup(data, join(root, 'backup'));
  assert.deepEqual(manifest.projects.map(entry => entry.project_id).sort(), [created.id, primary.id].sort());
  assert.deepEqual(projectFiles(data).length, 2);
  assert.equal(verify(join(root, 'backup')).projects.length, 2);

  restore(join(root, 'backup'), join(root, 'restored'));
  const restored = new Projects(join(root, 'restored'));
  try {
    assert.deepEqual(restored.list().map(entry => entry.name).sort(), ['Pump study', primary.name].sort());
    assert.equal(restored.get(created.id).project().name, 'Pump study');
  } finally { restored.close(); }
});

test('a backup refuses tampered files and never restores over existing data', t => {
  const {root, data, projects} = library();
  t.after(() => { projects.close(); rmSync(root, {recursive: true, force: true}); });
  const target = join(root, 'backup');
  backup(data, target);
  assert.throws(() => backup(data, target), /not empty/);
  assert.throws(() => restore(target, data), /not empty/);

  const manifest = JSON.parse(readFileSync(join(target, 'manifest.json'), 'utf8'));
  const file = join(target, manifest.projects[0].path);
  const bytes = readFileSync(file); bytes[bytes.length - 1] ^= 0xff; writeFileSync(file, bytes);
  assert.throws(() => verify(target), /checksum/);

  manifest.projects[0].path = '../outside/project.xitdb';
  writeFileSync(join(target, 'manifest.json'), JSON.stringify(manifest));
  assert.throws(() => verify(target), /Unexpected file/);
});

test('an empty or foreign directory is not a backup', t => {
  const root = mkdtempSync(join(tmpdir(), 'rw-ops-'));
  t.after(() => rmSync(root, {recursive: true, force: true}));
  assert.throws(() => backup(root, join(root, 'backup')), /No workstation projects/);
  mkdirSync(join(root, 'other'));
  writeFileSync(join(root, 'other', 'manifest.json'), JSON.stringify({format: 2, projects: []}));
  assert.throws(() => verify(join(root, 'other')), /not a workstation backup/);
});
