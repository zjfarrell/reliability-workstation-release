import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { setTimeout } from 'node:timers/promises';
import { startServer } from '../../services/project-api/server';

test('HTTP edits merge independent fields, reject stale shared aliases and reject foreign origins', async () => {
  const directory = mkdtempSync(join(tmpdir(), 'rw-api-'));
  const app = await startServer({ directory, port: 0, ui: false });
  try {
    const state = app.store.workspace(), df = state.rows.find(r => r.id === 'DF-001')!;
    const sup = state.rows.find(r => r.kind === 'SupFMEA' && r.familyId === df.familyId)!;
    const post = (id: string, rowId: string, field: string, value: string, expectedVersion: number) => fetch(app.url + '/api/workspace', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id, type: 'edit', actor: 'Administrator', edits: [{ rowId, field, value, expectedVersion }] }) });
    const responses = await Promise.all([post('one', df.id, 'item', 'Reviewed pump', df.fieldVersions.item || 0), post('two', df.id, 'owner', 'Reviewer', df.fieldVersions.owner || 0)]);
    assert.ok(responses.every(r => r.status === 200));
    const conflict = await post('three', sup.id, 'item', 'Stale pump', sup.fieldVersions.item || 0);
    assert.equal(conflict.status, 409);
    assert.equal((await conflict.json()).detail.current, 'Reviewed pump');
    assert.equal(app.store.workspace().events.at(-1)!.author, 'Local user');
    assert.equal((await fetch(app.url + '/api/project', { headers: { Origin: 'https://foreign.example' } })).status, 403);
    assert.equal((await fetch(app.url + '/api/workspace?revision=3')).status, 200);
    assert.equal((await fetch(app.url + '/api/workspace?revision=1.5')).status, 404);
  } finally { await app.close(); rmSync(directory, { recursive: true, force: true }); }
});

test('background Life Data uses Python, preserves the request owner and saves once across retries', { timeout: 30000 }, async () => {
  const directory = mkdtempSync(join(tmpdir(), 'rw-api-life-'));
  const app = await startServer({ directory, port: 0, ui: false });
  try {
    const initial = app.store.workspace().revision;
    const input = { id: 'numerical-parity', part_id: app.store.project().parts[0].id,
      rows: [...[54,187,216,240,244,335,361,373,375,386].map(Time => ({ Time, Status: 'Failed', Count: 1 })), { Time: 500, Status: 'Censored', Count: 10 }],
      settings: { models: ['Weibull'], unit: 'Hours', confidence: 0.95 }, engineering_evidence: { origin: 'Synthetic', failure_criterion: 'Reference calculation only' } };
    const post = () => fetch(app.url + '/api/calculations/life', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input) });
    assert.equal((await post()).status, 202);
    assert.equal((await fetch(app.url + '/api/workspace')).status, 200);
    let job;
    for (let i = 0; i < 100; i++) { job = await (await fetch(app.url + '/api/jobs/' + input.id)).json(); if (job.status !== 'running') break; await setTimeout(100); }
    assert.equal(job.status, 'complete', job.error);
    assert.ok(Math.abs(job.run.result.fits.Weibull.parameters.alpha - 606.5280) < 0.002);
    assert.equal(job.run.owner.id, input.part_id);
    assert.equal(job.run.input_revision, initial);
    assert.equal(app.store.runs().length, 1);
    assert.equal((await (await post()).json()).run.id, job.run.id);
    assert.equal(app.store.workspace().revision, initial + 1);
  } finally { await app.close(); rmSync(directory, { recursive: true, force: true }); }
});

test('Workstation tools save under their correct owners and reject unresolved sources', async () => {
  const directory = mkdtempSync(join(tmpdir(), 'rw-tools-'));
  const app = await startServer({ directory, port: 0, ui: false });
  try {
    const project = app.store.project(), revision = app.store.workspace().revision;
    const call = (tool: string, input: object) => fetch(app.url + '/api/calculations/' + tool, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input) });
    const catalog = await (await fetch(app.url + '/api/tools')).json();
    assert.equal(catalog.tools.length, 14);
    const planning = catalog.tools.find((t: {id: string}) => t.id === 'planning');
    const input = { id: 'test-plan', owner_id: project.parts[0].id, name: 'Pump demonstration', settings: planning.values, dependencies: {} };
    assert.equal((await call('system', input)).status, 400);
    assert.equal((await call('nonexistent', input)).status, 404);
    assert.equal((await call('mission', { ...input, dependencies: { source: { run_id: 'missing', model: 'Weibull' } } })).status, 400);
    assert.equal((await call('planning', input)).status, 202);
    let job;
    for (let i = 0; i < 300; i++) {
      job = await (await fetch(app.url + '/api/jobs/' + input.id)).json();
      if (job.status !== 'running') break;
      await setTimeout(100);
    }
    assert.equal(job.status, 'complete', job.error);
    assert.equal(job.run.result.units, 45);
    assert.equal(job.run.owner.id, project.parts[0].id);
    assert.equal(job.run.input_revision, revision);
    assert.equal(app.store.workspace().revision, revision + 1);
    assert.equal((await (await call('planning', input)).json()).run.id, job.run.id);
    assert.equal((await call('maintenance', input)).status, 409);
    const repairable = catalog.tools.find((t: {id: string}) => t.id === 'repairable');
    const systemInput = { id: 'repairable-test', owner_id: project.systems[0].id, settings: repairable.values, dependencies: {} };
    assert.equal((await call('repairable', systemInput)).status, 202);
    for (let i = 0; i < 300; i++) {
      job = await (await fetch(app.url + '/api/jobs/' + systemInput.id)).json();
      if (job.status !== 'running') break;
      await setTimeout(100);
    }
    assert.equal(job.status, 'complete', job.error);
    assert.equal(job.run.owner.kind, 'system');
    assert.equal(app.store.runs().length, 2);
    assert.equal(app.store.runs(revision).length, 0);
  } finally { await app.close(); rmSync(directory, { recursive: true, force: true }); }
});

test('Explorer previews do not write history; explicit save pins the exact preview once', async () => {
  const directory = mkdtempSync(join(tmpdir(), 'rw-explorer-'));
  const app = await startServer({ directory, port: 0, ui: false });
  try {
    const revision=app.store.workspace().revision;
    const catalog=await (await fetch(app.url+'/api/tools')).json();
    const explorer=catalog.tools.find((t:{id:string})=>t.id==='explorer');
    assert.equal(explorer.explorer.models.length,13);
    const input={id:'normal-preview',preview:true,owner_id:app.store.project().parts[0].id,settings:{...explorer.values,e_model:'Normal',compare_enabled:true,c_model:'Gamma'},dependencies:{}};
    const post=()=>fetch(app.url+'/api/calculations/explorer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(input)});
    assert.equal((await post()).status,202);
    let job;
    for(let i=0;i<150;i++){job=await(await fetch(app.url+'/api/jobs/'+input.id)).json();if(job.status!=='running')break;await setTimeout(100);}
    assert.equal(job.status,'complete',job.error);
    assert.equal(app.store.workspace().revision,revision);
    assert.equal(app.store.runs().length,0);
    assert.deepEqual(job.run.result.scenarios.map((s:{model:string})=>s.model),['Normal','Gamma']);
    assert.equal(Object.keys(job.run.plot.views).length,5);
    const saved=await(await fetch(app.url+'/api/jobs/'+input.id+'/save',{method:'POST'})).json();
    assert.deepEqual(saved.run,job.run);
    assert.equal(app.store.workspace().revision,revision+1);
    assert.equal(app.store.runs().length,1);
    await fetch(app.url+'/api/jobs/'+input.id+'/save',{method:'POST'});
    assert.equal(app.store.workspace().revision,revision+1);
    input.id='abandoned-preview';
    assert.equal((await post()).status,202);
    await fetch(app.url+'/api/jobs/'+input.id,{method:'DELETE'});
    assert.equal((await fetch(app.url+'/api/jobs/'+input.id+'/save',{method:'POST'})).status,404);
    assert.equal(app.store.runs().length,1);
    input.id='invalid-preview';input.settings.e_model='Unknown';
    assert.equal((await post()).status,202);
    for(let i=0;i<150;i++){job=await(await fetch(app.url+'/api/jobs/'+input.id)).json();if(job.status!=='running')break;await setTimeout(100);}
    assert.equal(job.status,'failed');
    assert.equal((await fetch(app.url+'/api/jobs/'+input.id+'/save',{method:'POST'})).status,409);
    assert.equal(app.store.workspace().revision,revision+1);
  } finally { await app.close(); rmSync(directory,{recursive:true,force:true}); }
});

test('planning previews expose non-default modes and download frozen reports without saving history', async()=>{
  const directory=mkdtempSync(join(tmpdir(),'rw-planning-'));
  const app=await startServer({directory,port:0,ui:false});
  try{
    const before=app.store.workspace().revision;
    const {tools}=await(await fetch(app.url+'/api/tools')).json();
    const config=tools.find((t:{id:string})=>t.id==='planning').planning;
    assert.equal(config.modes.length,5);
    const input={id:'sequential-report',preview:true,owner_id:app.store.project().parts[0].id,settings:{...config.values,mode:'Sequential testing',seq_outcomes:'P, F, P'},dependencies:{}};
    assert.equal((await fetch(app.url+'/api/calculations/planning',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(input)})).status,202);
    let job;
    for(let i=0;i<150;i++){job=await(await fetch(app.url+'/api/jobs/'+input.id)).json();if(job.status!=='running')break;await setTimeout(100);}
    assert.equal(job.status,'complete',job.error);
    assert.equal(job.run.result.kind,'sequential');
    assert.equal(job.run.result.tested,3);
    const report=await fetch(app.url+'/api/jobs/'+input.id+'/artifact?format=pdf');
    assert.equal(report.status,200);
    assert.equal(report.headers.get('content-type'),'application/pdf');
    assert.equal(Buffer.from(await report.arrayBuffer()).subarray(0,5).toString(),'%PDF-');
    assert.equal(app.store.workspace().revision,before);
    assert.equal(app.store.runs().length,0);
    assert.equal((await fetch(app.url+'/api/jobs/'+input.id+'/artifact?format=bad')).status,400);
    assert.equal((await fetch(app.url+'/api/runs/missing/artifact')).status,404);
    await fetch(app.url+'/api/jobs/'+input.id+'/save',{method:'POST'});
    assert.equal((await fetch(app.url+'/api/runs/'+job.run.id+'/artifact?format=html')).status,200);
    assert.equal(app.store.workspace().revision,before+1);
  }finally{await app.close();rmSync(directory,{recursive:true,force:true});}
});
