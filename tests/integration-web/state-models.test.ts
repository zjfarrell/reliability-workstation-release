import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync, rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {startServer} from '../../services/project-api/server';
import {partNode, stateModelLabels, stateModelsDiffer} from '../../web/analysis/systemTree';

test('a part block pins the part state models and reports when they change', () => {
  const part = {id: 'p', name: 'Pump', model: {run_id: 'r', model: 'Weibull'}, state_models: {warm: {estimate: 0.5, basis: 'Vendor'}}};
  const node = partNode(part);
  assert.deepEqual(node.state_models, {warm: {estimate: 0.5, basis: 'Vendor'}});
  assert.notEqual(node.state_models, part.state_models);
  assert.deepEqual(stateModelLabels(node.state_models), ['Warm: estimate × 0.5', 'Cold: not set', 'Off: not set']);
  assert.equal(stateModelsDiffer(node, part), false);
  assert.equal(stateModelsDiffer(node, {...part, state_models: {}}), true);
  assert.equal(partNode({id: 'q', name: 'Valve'}).state_models, undefined);
});

test('state models are validated against the analysis data condition and used by phased missions', {timeout: 90000}, async () => {
  const directory = mkdtempSync(join(tmpdir(), 'rw-state-models-'));
  const app = await startServer({directory, port: 0, ui: false});
  const post = (path: string, value: object) => fetch(app.url + path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(value)});
  async function finish(response: Response) {
    assert.equal(response.status, 202);
    let job = await response.json();
    const deadline = Date.now() + 60000;
    while (job.status === 'running' && Date.now() < deadline) {
      await new Promise(resolve => setTimeout(resolve, 100));
      job = await (await fetch(app.url + '/api/jobs/' + job.id)).json();
    }
    assert.equal(job.status, 'complete', job.error);
    return job;
  }
  try {
    const part = app.store.project().parts[0];
    const asset = {id: 'dormant-study', name: 'Dormant storage', workspace: 'life', owner_id: part.id, revision: 0, condition: 'cold'};
    assert.equal((await post('/api/assets/analyses', {id: 'bad-condition', asset: {...asset, condition: 'hot'}, expected_version: 0})).status, 400);
    const first = await (await post('/api/assets/analyses', {id: 'save-dormant', asset, expected_version: 0})).json();
    // Editors that do not show the condition keep it.
    const {condition: _, ...without} = first.asset;
    const second = await (await post('/api/assets/analyses', {id: 'resave-dormant', asset: {...without, name: 'Dormant storage tests'}, expected_version: 1})).json();
    assert.equal(second.asset.condition, 'cold');

    const config = await (await fetch(app.url + '/api/life-config')).json();
    const job = await finish(await post('/api/calculations/life', {id: 'dormant-fit', preview: true, owner_id: part.id, analysis_id: asset.id, name: 'Dormant storage',
      settings: {...config.values, models: ['Weibull'], selected: 'Weibull', rows: [100, 400, 900, 1600].map((Time, i) => ({Time: Time * 10, Status: i < 3 ? 'Failed' : 'Censored', Count: 1}))}}));
    assert.equal((await post('/api/jobs/' + job.id + '/save', {})).status, 200);
    const catalog = await (await fetch(app.url + '/api/models')).json();
    assert.equal(catalog.sources.find((s: {run_id: string}) => s.run_id === job.run.id).condition, 'cold');

    const set = (state: string, value: unknown, id: string) => post('/api/models/state', {id, part_id: part.id, state, value, expected_revision: app.store.workspace().revision});
    const reference = {run_id: job.run.id, model: 'Weibull'};
    assert.match((await (await set('warm', {reference}, 'warm-fit')).json()).error, /marked as warm/);
    assert.equal((await set('hot', {estimate: 0.5, basis: 'x'}, 'hot')).status, 400);
    assert.equal((await set('warm', {estimate: 1.5, basis: 'x'}, 'too-high')).status, 400);
    assert.equal((await set('warm', {estimate: 0.5, basis: ' '}, 'no-basis')).status, 400);
    assert.equal((await set('cold', {reference}, 'cold-fit')).status, 200);
    assert.equal((await set('warm', {estimate: 0.5, basis: 'Engineering judgment'}, 'warm-estimate')).status, 200);
    const saved = app.store.project().parts[0].state_models!;
    assert.deepEqual(saved, {cold: {reference}, warm: {estimate: 0.5, basis: 'Engineering judgment'}});

    const node = {...partNode({...app.store.project().parts[0], model: reference}), id: 'pump'};
    const modes = [
      {id: 'store', name: 'Storage', states: {pump: 'cold'}, requirements: {}, modes: {}},
      {id: 'standby', name: 'Standby', states: {pump: 'warm'}, requirements: {}, modes: {}},
    ];
    const phases = [
      {id: 'store', name: 'Storage', duration: 2000, unit: 'hours', mode: 'store'},
      {id: 'ops', name: 'Operations', duration: 500, unit: 'hours', mode: 'standby'},
    ];
    const system = await finish(await post('/api/calculations/system', {id: 'phased-system', preview: true, owner_id: app.store.project().systems[0].id, name: 'Phased',
      settings: {unit: 'hours'}, dependencies: {tree: {id: 'root', kind: 'series', name: 'System', children: [node], modes}, mission: {phases}}}));
    const result = system.run.result;
    assert.equal(result.target, 2500);
    assert.deepEqual(system.run.settings.tree.children[0].state_models.warm, {estimate: 0.5, basis: 'Engineering judgment'});
    assert.equal(system.run.settings.tree.children[0].state_models.cold.source.run_id, job.run.id);
    assert.ok(result.reliability > 0 && result.reliability < 1);

    assert.equal((await set('cold', null, 'clear-cold')).status, 200);
    assert.deepEqual(Object.keys(app.store.project().parts[0].state_models!), ['warm']);
    // Off has its own model, and fits for it come from analyses of off data.
    assert.match((await (await set('off', {reference}, 'off-fit')).json()).error, /marked as off data/);
    assert.equal((await set('off', {estimate: 0, basis: 'Unpowered storage'}, 'off-estimate')).status, 200);
    assert.deepEqual(app.store.project().parts[0].state_models!.off, {estimate: 0, basis: 'Unpowered storage'});
  } finally {await app.close(); rmSync(directory, {recursive: true, force: true});}
});
