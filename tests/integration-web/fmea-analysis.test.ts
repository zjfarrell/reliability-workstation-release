import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync, rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {ProjectStore, type Asset, type SavedRun} from '../../services/project-api/store';
import {startServer} from '../../services/project-api/server';
import {evidenceScope, scopeChanged} from '../../packages/fmea-domain/analysis-context';
import {analysisStudies} from '../../web/analysis-studies';

function fixtureRun(store: ProjectStore, id: string, workspace = 'physics'): SavedRun {
  return {
    id, project_id: store.project().id, created_at: '2026-11-04T12:00:00Z', analysis_id: 'fatigue-study',
    owner: {kind: 'part', id: store.project().fmea.family_parts['ENTRY-DF-010']},
    input_revision: store.workspace().revision, workspace, analysis_name: 'Bracket fatigue',
    settings: {unit: 'cycles', models: [], confidence: 95}, result: {fits: {}, notices: [], build_provenance: {}, life: 10000},
  };
}

test('FMEA studies retain the exact origin, validate scope and retry creation safely', () => {
  const directory = mkdtempSync(join(tmpdir(), 'rw-fmea-study-'));
  const store = new ProjectStore(directory);
  try {
    const row = store.workspace().rows.find(row => row.id === 'SUP-001')!;
    const input = {id: 'supportability-study', tool: 'life', name: 'Pump life', rowId: row.id, rowRevision: row.revision};
    const asset = store.startFmeaAnalysis(input);
    assert.equal(asset.fmea_origin?.rowId, 'SUP-001');
    assert.equal(asset.owner_id, store.project().fmea.family_parts[row.familyId!]);
    assert.deepEqual(asset.fmea_origin?.scope, evidenceScope(row));
    assert.deepEqual(store.startFmeaAnalysis(input), asset);
    assert.equal(store.project().analyses?.length, 1);
    assert.throws(() => store.startFmeaAnalysis({...input, rowId: 'DF-003'}), /different work/);
    assert.throws(() => store.startFmeaAnalysis({...input, id: 'stale', rowRevision: -1}), /changed/);
    const {fmea_origin: omitted, ...withoutOrigin} = asset;
    const updated = store.saveAsset('analyses', {...withoutOrigin, inputs: {mission: 1000}}, asset.revision, 'save-inputs');
    assert.deepEqual(updated.fmea_origin, omitted);
    assert.throws(() => store.saveAsset('analyses', {...updated, owner_id: store.project().parts[2].id}, updated.revision, 'wrong-owner'), /scope/);
    assert.equal(scopeChanged(asset.fmea_origin!.scope, {...row, values: {...row.values, operatingMode: 'Changed mission'}}), true);
  } finally {store.close(); rmSync(directory, {recursive: true, force: true});}
});

test('non-Life Data evidence is pinned, scoped and duplicate-safe across retries', () => {
  const directory = mkdtempSync(join(tmpdir(), 'rw-fmea-evidence-'));
  const store = new ProjectStore(directory);
  try {
    const original = store.workspace().rows.find(row => row.id === 'DF-010')!;
    const run = fixtureRun(store, 'fatigue-result');
    store.saveRun(run, 'save-fatigue', 'local', 'Test');
    const before = store.workspace().revision;
    const command = {id: 'attach-fatigue', runId: run.id, rowId: original.id, expectedRevision: before, rationale: 'Selected load spectrum and material data apply to this bracket.'};
    assert.throws(() => store.linkRun({...command, rowId: 'DF-003'}), /different Part/);
    assert.throws(() => store.linkRun({...command, model: 'invented'}), /model/);
    const linked = store.linkRun(command);
    const evidence = linked.evidence.at(-1)!;
    assert.equal(evidence.source?.workspace, 'physics');
    assert.deepEqual(evidence.source?.scope, evidenceScope(original));
    assert.deepEqual(store.linkRun(command), linked);
    assert.throws(() => store.linkRun({...command, rationale: 'Different'}), /different evidence/);
    assert.equal(store.linkRun({...command, id: 'retry-new-id', expectedRevision: linked.revision}).revision, linked.revision);
    assert.equal(store.workspace(before).evidence.some(item => item.id === evidence.id), false);
    assert.deepEqual(linked.rows.find(row => row.id === original.id)!.values, original.values);
    store.saveRun({...run, id: 'new-fatigue-result'}, 'save-new-fatigue', 'local', 'Test');
    assert.equal(store.workspace().evidence.at(-1)!.source?.runId, run.id);
  } finally {store.close(); rmSync(directory, {recursive: true, force: true});}
});

test('study library includes legacy runs and separates different owners and ad-hoc names', () => {
  const directory = mkdtempSync(join(tmpdir(), 'rw-study-library-'));
  const store = new ProjectStore(directory);
  try {
    const first = fixtureRun(store, 'first');
    const second = {...first, id: 'second', created_at: '2026-11-04T13:00:00Z'};
    const alternative = {...first, id: 'alternative', analysis_name: 'Revised bracket'};
    const otherOwner = {...first, id: 'other', owner: {...first.owner, id: 'other-part'}};
    const legacy = analysisStudies([], [first, second, alternative, otherOwner]);
    assert.equal(legacy.length, 3);
    assert.equal(legacy[0].runs[0].id, second.id);
    assert.equal(legacy.flatMap(study => study.runs).length, 4);
    const asset: Asset = {id: first.analysis_id, name: 'Named study', owner_id: first.owner.id, workspace: 'physics', revision: 1};
    const studies = analysisStudies([asset], [first, second]);
    assert.equal(studies.length, 1);
    assert.equal(studies[0].runs.length, 2);
    assert.equal(studies[0].draft?.id, asset.id);
  } finally {store.close(); rmSync(directory, {recursive: true, force: true});}
});

test('HTTP round trip preserves supportability origin through calculation, save and evidence', {timeout: 60000}, async () => {
  const directory = mkdtempSync(join(tmpdir(), 'rw-fmea-roundtrip-'));
  const app = await startServer({directory, port: 0, ui: false});
  const post = (path: string, body: object) => fetch(app.url + path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  try {
    const row = app.store.workspace().rows.find(row => row.id === 'SUP-001')!;
    const created = await post('/api/fmea/analyses', {id: 'roundtrip-study', tool: 'life', rowId: row.id, rowRevision: row.revision});
    assert.equal(created.status, 200);
    const {asset} = await created.json();
    const config = await (await fetch(app.url + '/api/life-config')).json();
    const response = await post('/api/calculations/life', {
      id: 'roundtrip-job', preview: true, owner_id: asset.owner_id, analysis_id: asset.id,
      name: 'Pump supportability review', settings: {...config.values, models: ['Weibull'], selected: 'Weibull',
        rows: [{Time: 100, Status: 'Failed', Count: 1}, {Time: 200, Status: 'Failed', Count: 1}, {Time: 350, Status: 'Failed', Count: 1}, {Time: 500, Status: 'Censored', Count: 1}]},
    });
    assert.equal(response.status, 202);
    let job = await response.json();
    const deadline = Date.now() + 45000;
    while (job.status === 'running' && Date.now() < deadline) {
      await new Promise(resolve => setTimeout(resolve, 100));
      job = await (await fetch(app.url + '/api/jobs/' + job.id)).json();
    }
    assert.equal(job.status, 'complete', job.error);
    assert.equal(job.run.fmea_origin.rowId, 'SUP-001');
    assert.equal((await post('/api/jobs/' + job.id + '/save', {})).status, 200);
    const attached = await post('/api/evidence', {id: 'roundtrip-attach', rowId: row.id, runId: job.run.id, model: 'Weibull', expectedRevision: app.store.workspace().revision, rationale: 'Synthetic workflow verification using pump endurance observations.'});
    assert.equal(attached.status, 200);
    assert.equal((await attached.json()).evidence.at(-1).source.rowId, 'SUP-001');
    assert.equal(app.store.runs()[0].fmea_origin?.rowId, 'SUP-001');
  } finally {await app.close(); rmSync(directory, {recursive: true, force: true});}
});
