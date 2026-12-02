import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { CoreBufferedFile, Database, Hasher, WriteArrayList, WriteHashMap, Bytes } from 'xitdb';
import { ProjectStore, type SavedRun } from '../../services/project-api/store';
import { CommandError } from '../../packages/fmea-domain/commands';
import { seedWorkspace } from '../../packages/fmea-domain/seed';
import { writeWorkspace } from '../../packages/fmea-domain/xit-store';

const temporary = () => mkdtempSync(join(tmpdir(), 'rw-integration-test-'));
test('restart resumes unfinished seed upgrades without replacing the original revision', () => {
  const directory = temporary(), original = seedWorkspace();
  const core = new CoreBufferedFile(join(directory, 'project.xitdb'));
  const history = new WriteArrayList(new Database(core, new Hasher('SHA-256')).rootCursor());
  history.appendContext(null, cursor => {
    const root = new WriteHashMap(cursor);
    writeWorkspace(root.putCursor('fmea'), original);
    root.put('project', new Bytes(JSON.stringify({ id: 'threadline-thermal-management', name: 'Thermal management', parts: [], systems: [], fmea: { id: 'fmea-threadline-tm200', system_id: 'system-threadline-tm200', family_parts: {} }, source: 'Synthetic fixture' })));
    root.put('runIds', new Bytes('[]'));
    new WriteHashMap(root.putCursor('runs'));
  });
  core[Symbol.dispose]();
  const store = new ProjectStore(directory);
  try {
    assert.deepEqual(store.workspace(0), original);
    assert.equal(store.workspace().softwareExampleVersion, 1);
    assert.equal(store.workspace().revision, 3);
    assert.equal(store.project().parts.length, 12);
  } finally { store.close(); rmSync(directory, { recursive: true, force: true }); }
});
test('file-backed revisions retain history, Parts and accepted concurrent edits after reopening', () => {
  const directory = temporary(); let store = new ProjectStore(directory);
  try {
    const before = store.workspace(), project = store.project();
    const row = before.rows.find(r => r.id === 'DF-001')!;
    const cmd = { id: 'field-a', type: 'edit' as const, edits: [{ rowId: row.id, field: 'cause', value: 'Reviewed bearing mechanism', expectedVersion: row.fieldVersions.cause || 0 }] };
    store.commit(cmd, 'editor-a', 'Alice');
    store.commit({ id: 'field-b', type: 'edit', edits: [{ rowId: row.id, field: 'owner', value: 'Bob', expectedVersion: row.fieldVersions.owner || 0 }] }, 'editor-b', 'Bob');
    assert.equal(store.commit(cmd, 'editor-a', 'Alice').revision, before.revision + 2);
    assert.deepEqual(store.workspace(before.revision), before);
    assert.equal(store.project().parts[0].id, project.parts[0].id);
    store.close(); store = new ProjectStore(directory);
    assert.equal(store.workspace().rows.find(r => r.id === row.id)!.values.owner, 'Bob');
    assert.equal(store.workspace().rows.find(r => r.id === row.id)!.values.cause, 'Reviewed bearing mechanism');
    assert.throws(() => store.commit({ ...cmd, id: 'stale', edits: [{ ...cmd.edits[0], value: 'Stale change' }] }, 'c', 'C'), CommandError);
    assert.equal(store.workspace().revision, before.revision + 2);
  } finally { store.close(); rmSync(directory, { recursive: true, force: true }); }
});

test('an overlapping writer is rejected and a failed batch publishes no revision', () => {
  const directory = temporary(), store = new ProjectStore(directory);
  try {
    assert.throws(() => new ProjectStore(directory), /already open/);
    const before = store.exportBytes();
    assert.throws(() => store.commit({ id: 'invalid', type: 'edit', edits: [
      { rowId: 'DF-001', field: 'cause', value: 'Must not survive', expectedVersion: store.workspace().rows[0].fieldVersions.cause || 0 },
      { rowId: 'DF-001', field: 'severity', value: '999', expectedVersion: 0 },
    ] }, 'u', 'U'));
    assert.deepEqual(store.exportBytes(), before);
  } finally { store.close(); rmSync(directory, { recursive: true, force: true }); }
});

test('saved results and exported history are immutable and preserve owner references', () => {
  const directory = temporary(), restored = temporary(), store = new ProjectStore(directory);
  try {
    const before = store.workspace().revision;
    const part = store.project().parts[0];
    const run: SavedRun = { id: 'fixture-run', created_at: new Date().toISOString(), project_id: store.project().id,
      analysis_id: 'fixture-analysis', owner: { kind: 'part', id: part.id }, input_revision: before,
      settings: { models: ['Weibull'], unit: 'hours', confidence: 95 }, result: { fits: {}, notices: [], build_provenance: {} } };
    store.saveRun(run, 'save-run', 'u', 'U');
    assert.equal(store.runs(before).length, 0);
    assert.equal(store.runs().length, 1);
    assert.equal(store.saveRun(run, 'save-run', 'u', 'U').revision, before + 1);
    assert.throws(() => store.saveRun(run, 'overwrite', 'u', 'U'), /cannot be overwritten/);
    assert.throws(() => store.saveRun({ ...run, id: 'bad-owner', owner: { kind: 'part', id: 'foreign' } }, 'bad', 'u', 'U'), /owner/);
    writeFileSync(join(restored, 'project.xitdb'), store.exportBytes());
    const copy = new ProjectStore(restored);
    try { assert.deepEqual(copy.workspace(), store.workspace()); assert.deepEqual(copy.runs(), store.runs()); assert.deepEqual(copy.project(), store.project()); }
    finally { copy.close(); }
  } finally { store.close(); rmSync(directory, { recursive: true, force: true }); rmSync(restored, { recursive: true, force: true }); }
});

test('evidence pins the chosen run without changing ratings or following a later fit', () => {
  const directory = temporary(), store = new ProjectStore(directory);
  try {
    const part = store.project().parts[0], original = store.workspace().rows.find(r => r.id === 'DF-001')!;
    const run: SavedRun = { id: 'evidence-run-1', created_at: new Date().toISOString(), project_id: store.project().id,
      analysis_id: 'fixture-analysis', owner: { kind: 'part', id: part.id }, input_revision: store.workspace().revision,
      settings: { models: ['Weibull'], unit: 'hours', confidence: 95 },
      result: { fits: { Weibull: { parameters: { alpha: 100 }, quantiles: { columns: [], data: [] } } }, notices: [], build_provenance: {} } };
    store.saveRun(run, 'save-evidence-run', 'u', 'U');
    const before = store.workspace().revision;
    const command = { id: 'attach', runId: run.id, model: 'Weibull', rowId: original.id, expectedRevision: before, rationale: 'Synthetic verification of the evidence connection.' };
    assert.throws(() => store.linkRun({ ...command, rowId: 'DF-003' }), /different Part/);
    assert.throws(() => store.linkRun({ ...command, expectedRevision: 0 }), /analysis changed/);
    const linked = store.linkRun(command), evidenceId = linked.rows.find(r => r.id === original.id)!.evidenceIds.at(-1)!;
    assert.equal(store.linkRun(command).revision, linked.revision);
    assert.equal(store.workspace(before).rows.find(r => r.id === original.id)!.evidenceIds.includes(evidenceId), false);
    store.saveRun({ ...run, id: 'evidence-run-2', input_revision: linked.revision }, 'second-fit', 'u', 'U');
    const current = store.workspace();
    assert.equal(current.evidence.find(e => e.id === evidenceId)!.source!.runId, run.id);
    assert.deepEqual(current.rows.find(r => r.id === original.id)!.values, original.values);
    assert.equal(store.runs().length, 2);
  } finally { store.close(); rmSync(directory, { recursive: true, force: true }); }
});

test('blanking an editable item label preserves the Part identity and its references', () => {
  const directory = temporary(), store = new ProjectStore(directory);
  try {
    const project = store.project(), row = store.workspace().rows.find(r => r.id === 'DF-001')!;
    const partId = project.fmea.family_parts[row.familyId!];
    store.commit({ id: 'clear-label', type: 'edit', edits: [{ rowId: row.id, field: 'item', value: '', expectedVersion: row.fieldVersions.item || 0 }] }, 'u', 'U');
    assert.equal(store.project().parts.length, project.parts.length);
    assert.equal(store.project().fmea.family_parts[row.familyId!], partId);
    assert.ok(store.project().parts.some(p => p.id === partId));
  } finally { store.close(); rmSync(directory, { recursive: true, force: true }); }
});

test('a process killed during an uncommitted append recovers its last published revision', { timeout: 15000 }, async () => {
  const directory = temporary();
  const fixture = new URL('./writer-crash.fixture.ts', import.meta.url);
  const child = spawn(process.execPath, ['--import', 'tsx', fixture.pathname, directory], { stdio: ['ignore', 'pipe', 'pipe'] });
  try {
    const ready = await Promise.race([
      once(child.stdout, 'data').then(([data]) => data.toString()),
      once(child, 'exit').then(([code]) => { throw new Error('Crash fixture exited early: ' + code); }),
    ]);
    assert.match(ready, /ready/);
    const exit = once(child, 'exit'); child.kill('SIGKILL'); await exit;
    const recovered = new ProjectStore(directory);
    try {
      assert.equal(recovered.workspace().revision, 4);
      assert.equal(recovered.workspace().rows.find(r => r.id === 'DF-001')!.values.owner, 'Committed owner');
      assert.equal(recovered.workspace(3).revision, 3);
      recovered.commit({ id: 'after-crash', type: 'baseline', name: 'Recovered' }, 'u', 'U');
      assert.equal(recovered.workspace().revision, 5);
    } finally { recovered.close(); }
  } finally { child.kill('SIGKILL'); rmSync(directory, { recursive: true, force: true }); }
});
