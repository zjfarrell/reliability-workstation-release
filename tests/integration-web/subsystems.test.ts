import test from 'node:test';
import assert from 'node:assert/strict';
import type {SavedRun} from '../../services/project-api/store';
import {designContains, latestReference, startingDesign, pinStatus, placementIssue, readTrail, stalePins, subsystemNode, updateAllPins, type ModelSource} from '../../web/analysis/subsystems';
import {emptySystem, insertNode, isGroup, type SystemNode} from '../../web/analysis/systemTree';

const loop = {id: 'loop', name: 'Cooling loop', number: 'CL-2', revision: 'B'};
const top = {id: 'top', name: 'Spacecraft', number: 'SC-1', revision: 'A'};

/** A saved System Reliability design; `contains` lists Systems inserted as subsystems. */
function design(id: string, owner: string, created: string, contains: string[] = []): SavedRun {
  const children = contains.map(system => ({id: system, kind: 'series', name: system, children: [], subsystem: {system_id: system, system_name: system, source: 'design'}}));
  return {id, project_id: 'p', created_at: created, analysis_id: 'design-' + owner, analysis_name: 'Rev ' + id, owner: {kind: 'system', id: owner}, workspace: 'system',
    input_revision: 1, settings: {unit: 'hours', models: [], confidence: 95, tree: {id: 'root', kind: 'series', name: owner, children}}, result: {fits: {}, notices: [], build_provenance: null}};
}
function fit(id: string, owner: string, created: string, analysis = 'fit-' + owner): SavedRun {
  return {id, project_id: 'p', created_at: created, analysis_id: analysis, analysis_name: 'Field returns', owner: {kind: 'system', id: owner}, workspace: 'life',
    input_revision: 1, settings: {unit: 'hours', models: ['Weibull'], confidence: 95}, result: {fits: {Weibull: {parameters: {}, quantiles: {columns: [], data: []}}}, notices: [], build_provenance: null}};
}
const source = (run: SavedRun): ModelSource => ({run_id: run.id, model: 'Weibull', kind: 'life', owner_id: run.owner.id, name: run.analysis_name!});

test('subsystem blocks are single blocks, not groups', () => {
  const block: SystemNode = {id: 'b', kind: 'subsystem', system_id: 'loop'};
  assert.equal(isGroup(block), false);
});

test('a new block pins the newest design, else the newest system-level model, else nothing', () => {
  const older = design('d1', 'loop', '2026-11-01'), newer = design('d2', 'loop', '2026-11-10');
  const node = subsystemNode(loop, [older, newer], [], 'top');
  assert.deepEqual([node.kind, node.system_id, node.source, node.reference], ['subsystem', 'loop', 'design', {run_id: 'd2'}]);
  assert.equal(node.name, 'Cooling loop');
  const model = fit('f1', 'loop', '2026-11-05');
  assert.deepEqual(subsystemNode(loop, [model], [source(model)], 'top').reference, {run_id: 'f1', model: 'Weibull'});
  const empty = subsystemNode(loop, [], [], 'top');
  assert.equal(empty.reference, undefined);
  assert.equal(pinStatus(empty, []).label, 'Not pinned');
});

test('designs that contain the owner are never offered, so a System cannot contain itself', () => {
  const circular = design('d3', 'loop', '2026-11-12', ['top']);
  assert.equal(designContains(circular, 'top'), true);
  assert.match(placementIssue(loop, 'top', [circular])!, /already contains this System/);
  assert.match(placementIssue(top, 'top', [])!, /being designed/);
  assert.equal(placementIssue(loop, 'top', [design('d1', 'loop', '2026-11-01')]), undefined);
  // An older design without the owner is still usable.
  const node = subsystemNode(loop, [design('d1', 'loop', '2026-11-01'), circular], [], 'top');
  assert.deepEqual(node.reference, {run_id: 'd1'});
});

test('stale pins are flagged per kind and updated explicitly', () => {
  const runs = [design('d1', 'loop', '2026-11-01'), design('d2', 'loop', '2026-11-10'), fit('f1', 'loop', '2026-11-02'), fit('f2', 'loop', '2026-11-09'), fit('other', 'loop', '2026-11-20', 'another-analysis')];
  const pinnedDesign: SystemNode = {id: 'a', kind: 'subsystem', system_id: 'loop', source: 'design', reference: {run_id: 'd1'}};
  const pinnedModel: SystemNode = {id: 'b', kind: 'subsystem', system_id: 'loop', source: 'model', reference: {run_id: 'f1', model: 'Weibull'}};
  const current: SystemNode = {id: 'c', kind: 'subsystem', system_id: 'loop', source: 'design', reference: {run_id: 'd2'}};
  const status = pinStatus(pinnedDesign, runs, 'top');
  assert.equal(status.stale, true);
  assert.equal(status.latest?.id, 'd2');
  assert.match(status.label, /^Design · Rev d1 · saved /);
  // A model is stale only against refits of the same analysis.
  assert.deepEqual(latestReference(pinnedModel, runs, 'top'), {run_id: 'f2', model: 'Weibull'});
  assert.equal(pinStatus(current, runs, 'top').stale, false);
  let tree = emptySystem();
  for (const node of [pinnedDesign, pinnedModel, current]) tree = insertNode(tree, tree.id, 9, node);
  assert.deepEqual(stalePins(tree, runs, 'top').map(node => node.id), ['a', 'b']);
  const updated = updateAllPins(tree, runs, 'top');
  assert.deepEqual(updated.children!.map(node => node.reference), [{run_id: 'd2'}, {run_id: 'f2', model: 'Weibull'}, {run_id: 'd2'}]);
  assert.equal(stalePins(updated, runs, 'top').length, 0);
  assert.equal(pinStatus({...pinnedDesign, reference: {run_id: 'gone'}}, runs).label, 'Pinned result unavailable');
});

test('the breadcrumb trail is read from the URL', () => {
  assert.deepEqual(readTrail('?view=tools&trail=top,loop'), ['top', 'loop']);
  assert.deepEqual(readTrail('?view=tools'), []);
});

test('a new design or allocation starts from the System\'s latest saved design', () => {
  const tree = {id: 'root', kind: 'parallel', name: 'Loop', children: [{id: 'a', kind: 'part', part_id: 'pump'}], modes: [{id: 'spare', name: 'Spare', states: {a: 'warm' as const}, requirements: {}, modes: {}}]};
  const mission = {phases: [{id: 'p1', name: 'Cruise', duration: 1, unit: 'hours', mode: 'spare'}]};
  const older = {...design('old', 'loop', '2026-01-01'), dependencies: {tree: {...tree, name: 'Old loop'}}};
  const latest = {...design('new', 'loop', '2026-02-01'), dependencies: {tree, mission}} as unknown as SavedRun;
  const runs = [older as unknown as SavedRun, latest];
  assert.deepEqual(startingDesign(runs, 'loop'), {tree, mission}, 'a design keeps the modes and phases');
  const allocation = startingDesign(runs, 'loop', true);
  assert.deepEqual(allocation, {tree: {id: 'root', kind: 'parallel', name: 'Loop', children: tree.children}}, 'an allocation takes the structure only');
  allocation.tree.children!.push({id: 'b', kind: 'part', part_id: 'pump'});
  assert.equal(tree.children.length, 1, 'the saved design is copied, not shared');
  const empty = startingDesign(runs, 'top').tree;
  assert.equal(empty.kind, 'series');
  assert.deepEqual(empty.children, []);
});
