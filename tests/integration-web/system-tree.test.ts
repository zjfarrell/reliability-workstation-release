import test from 'node:test';
import assert from 'node:assert/strict';
import {addInSeries, addRedundancy, clearStates, demandIssue, demandLabel, duplicateNode, logicLabel, standbyIssue, emptySystem, findNode, groupNode, groupSiblings, groupableSiblings, insertNode, wrapInGroup, moveNode, normalize, parentOf, partNode, removeNode, setLogic, shiftNode, ungroup, walk, type PartInfo, type SystemNode} from '../../web/analysis/systemTree';

const pump: PartInfo = {id: 'pump', name: 'Coolant pump', model: {run_id: 'run-1', model: 'Weibull'}};
const valve: PartInfo = {id: 'valve', name: 'Isolation valve', model: null};
const sensor: PartInfo = {id: 'sensor', name: 'Flow sensor'};
const shape = (node: SystemNode): unknown => node.kind === 'part' ? node.part_id : {[node.kind + (node.kind === 'koon' ? node.k : '')]: (node.children || []).map(shape)};

function series(...parts: PartInfo[]) {
  let tree = emptySystem();
  for (const part of parts) tree = insertNode(tree, tree.id, 99, partNode(part));
  return tree;
}

test('part blocks carry the part identity and its selected model only when one is pinned', () => {
  assert.deepEqual(partNode(pump).reference, {run_id: 'run-1', model: 'Weibull'});
  assert.equal(partNode(valve).reference, undefined);
  assert.equal(partNode(pump).name, 'Coolant pump');
  assert.notEqual(partNode(pump).id, partNode(pump).id);
});

test('inserting places blocks in order inside the chosen group', () => {
  let tree = series(pump, sensor);
  tree = insertNode(tree, tree.id, 1, partNode(valve));
  assert.deepEqual(shape(tree), {series: ['pump', 'valve', 'sensor']});
});

test('adding redundancy wraps a series member in a parallel group, then extends that group', () => {
  let tree = series(pump, sensor);
  const first = tree.children![0].id;
  tree = addRedundancy(tree, first, partNode(pump));
  assert.deepEqual(shape(tree), {series: [{parallel: ['pump', 'pump']}, 'sensor']});
  const member = tree.children![0].children![1].id;
  tree = addRedundancy(tree, member, partNode(pump));
  assert.deepEqual(shape(tree), {series: [{parallel: ['pump', 'pump', 'pump']}, 'sensor']});
});

test('groups stay as made when members are removed; only explicit actions change structure', () => {
  let tree = series(pump, sensor);
  tree = addRedundancy(tree, tree.children![0].id, partNode(valve));
  const group = tree.children![0];
  tree = removeNode(tree, group.children![1].id);
  assert.deepEqual(shape(tree), {series: [{parallel: ['pump']}, 'sensor']});
  tree = removeNode(tree, findNode(tree, group.id)!.children![0].id);
  assert.deepEqual(shape(tree), {series: [{parallel: []}, 'sensor']}, 'an emptied group stays so it can be refilled');
  tree = removeNode(tree, group.id);
  assert.deepEqual(shape(tree), {series: ['sensor']});
  assert.equal(removeNode(tree, tree.id), tree, 'the root is never removed');
});

test('a new group can be placed empty and filled one block at a time', () => {
  let tree = series(sensor);
  const group = groupNode('parallel');
  tree = insertNode(tree, tree.id, 0, group);
  assert.equal(findNode(tree, group.id)!.name, 'Parallel group');
  tree = insertNode(tree, group.id, 0, partNode(pump));
  assert.deepEqual(shape(tree), {series: [{parallel: ['pump']}, 'sensor']}, 'a one-member group is kept while it is being built');
  tree = insertNode(tree, group.id, 1, partNode(pump));
  assert.deepEqual(shape(tree), {series: [{parallel: ['pump', 'pump']}, 'sensor']});
  const koon = groupNode('koon');
  assert.equal(koon.k, 2);
  tree = insertNode(tree, tree.id, 2, koon);
  assert.equal(findNode(tree, koon.id)!.k, 1, 'K is clamped to the members present');
});

test('selected siblings can be grouped in place; other selections are refused', () => {
  let tree = series(pump, valve, sensor, pump);
  const [a, b, c, d] = tree.children!;
  assert.equal(groupableSiblings(tree, [a.id]), undefined, 'one block is not a group');
  const result = groupSiblings(tree, [c.id, b.id], 'parallel');
  tree = result.tree;
  assert.deepEqual(shape(tree), {series: ['pump', {parallel: ['valve', 'sensor']}, 'pump']}, 'members keep diagram order at the first position');
  assert.equal(findNode(tree, result.groupId!)!.name, 'Parallel group');
  const nested = findNode(tree, b.id)!;
  assert.equal(groupableSiblings(tree, [nested.id, d.id]), undefined, 'blocks in different groups cannot be grouped');
  const koon = groupSiblings(tree, [a.id, result.groupId!, d.id], 'koon');
  assert.deepEqual(shape(koon.tree), {series: [{koon2: ['pump', {parallel: ['valve', 'sensor']}, 'pump']}]}, 'K defaults to N - 1');
});

test('moving a block re-parents it and adjusts for its old position', () => {
  let tree = series(pump, valve, sensor);
  const [a, , c] = tree.children!;
  tree = moveNode(tree, a.id, tree.id, 3);
  assert.deepEqual(shape(tree), {series: ['valve', 'sensor', 'pump']});
  tree = addRedundancy(tree, findNode(tree, c.id)!.id, partNode(valve));
  const group = parentOf(tree, c.id)!;
  tree = moveNode(tree, a.id, group.id, 0);
  assert.deepEqual(shape(tree), {series: ['valve', {parallel: ['pump', 'sensor', 'valve']}]});
  assert.equal(moveNode(tree, group.id, group.id, 0), tree, 'a group cannot move into itself');
});

test('K of N stays within 1..N as members change', () => {
  let tree = series(pump);
  tree = addRedundancy(tree, tree.children![0].id, partNode(pump));
  tree = addRedundancy(tree, tree.children![0].children![0].id, partNode(pump));
  const group = tree.children![0];
  tree = setLogic(tree, group.id, 'koon', 5);
  assert.equal(findNode(tree, group.id)!.k, 3);
  tree = removeNode(tree, findNode(tree, group.id)!.children![2].id);
  assert.equal(findNode(tree, group.id)!.k, 2);
  tree = setLogic(tree, group.id, 'series');
  assert.deepEqual(shape(tree), {series: [{series: ['pump', 'pump']}]});
});

test('ungrouping, duplicating and shifting keep every other block in place', () => {
  let tree = series(pump, sensor);
  tree = addRedundancy(tree, tree.children![0].id, partNode(valve));
  tree = ungroup(tree, tree.children![0].id);
  assert.deepEqual(shape(tree), {series: ['pump', 'valve', 'sensor']});
  tree = duplicateNode(tree, tree.children![2].id);
  assert.deepEqual(shape(tree), {series: ['pump', 'valve', 'sensor', 'sensor']});
  assert.equal(new Set(walk(tree).map(node => node.id)).size, walk(tree).length, 'duplicates get new ids');
  tree = shiftNode(tree, tree.children![0].id, 1);
  assert.deepEqual(shape(tree), {series: ['valve', 'pump', 'sensor', 'sensor']});
  assert.equal(shiftNode(tree, tree.children![0].id, -1), tree);
});

test('normalizing an imported tree keeps empty groups and clamps K', () => {
  const tree = normalize({id: 'root', kind: 'koon', k: 9, children: [{id: 'g', kind: 'series', children: []}, {id: 'p', kind: 'part', part_id: 'pump'}]});
  assert.equal(tree.id, 'root');
  assert.equal(tree.k, 2);
  assert.deepEqual(shape(tree), {koon2: [{series: []}, 'pump']});
});

test('wrapping puts one block inside a new group in its place', () => {
  let tree = series(pump, sensor);
  const result = wrapInGroup(tree, tree.children![1].id, 'series');
  tree = result.tree;
  assert.deepEqual(shape(tree), {series: ['pump', {series: ['sensor']}]});
  assert.equal(wrapInGroup(tree, tree.id, 'parallel').tree, tree, 'the root cannot be wrapped');
});

test('adding in series works beside a series member and turns a parallel branch into a series', () => {
  let tree = series(pump, sensor);
  tree = addInSeries(tree, tree.children![0].id, partNode(valve));
  assert.deepEqual(shape(tree), {series: ['pump', 'valve', 'sensor']}, 'beside a series member');
  tree = addRedundancy(tree, tree.children![0].id, partNode(pump));
  const branch = tree.children![0].children![1];
  tree = addInSeries(tree, branch.id, partNode(sensor));
  assert.deepEqual(shape(tree), {series: [{parallel: ['pump', {series: ['pump', 'sensor']}]}, 'valve', 'sensor']}, 'a single branch member is wrapped in a series group');
  const seriesBranch = tree.children![0].children![1];
  tree = addInSeries(tree, seriesBranch.id, partNode(valve), 'before');
  assert.deepEqual(shape(tree), {series: [{parallel: ['pump', {series: ['valve', 'pump', 'sensor']}]}, 'valve', 'sensor']}, 'an existing series branch gains the block');
});

test('a standby group holds one active unit and up to three spares, with a switch', () => {
  const unit = (id: string): SystemNode => ({id, kind: 'part', name: id});
  const group: SystemNode = {...groupNode('standby'), name: 'Pumps', children: [unit('a'), unit('b')]};
  assert.equal(logicLabel(group), '1 active + 1 spare');
  assert.equal(logicLabel({...group, children: [unit('a'), unit('b'), unit('c')]}), '1 active + 2 spares');
  assert.match(standbyIssue(group)!, /switch's probability/);
  const switched = {...group, switch: {kind: 'specified' as const, value: 0.99, basis: 'Vendor'}};
  assert.equal(standbyIssue(switched), undefined);
  assert.match(standbyIssue({...switched, children: [unit('a')]})!, /1 to 3 spares/);
  assert.match(standbyIssue({...switched, children: [unit('a'), {...group, id: 'inner'}]})!, /parts or subsystems/);
  assert.equal(demandLabel({kind: 'test', trials: 22, failures: 0, confidence: 90}), '22 of 22 passed · 90% lower bound');
  assert.match(demandIssue({kind: 'test', trials: 3, failures: 3, confidence: 90}, 'Switch')!, /fewer failures/);
  assert.match(demandIssue({kind: 'specified', value: 0, basis: ''}, 'Switch')!, /above 0/);
  // A K requirement does not apply: changing logic to standby resets K.
  const tree: SystemNode = {id: 'root', kind: 'series', children: [{...groupNode('koon'), id: 'k', k: 2, children: [unit('a'), unit('b')]}]};
  assert.equal(findNode(setLogic(tree, 'k', 'standby'), 'k')!.k, 1);
});

test('leaving standby drops the switch, and a deployment toggle clears that element\'s states', () => {
  const tree: SystemNode = {id: 'root', kind: 'series', children: [{id: 'g', kind: 'standby', switch: {kind: 'specified', value: 0.9, basis: ''}, children: []}],
    modes: [{id: 'm', name: 'Ops', states: {d: 'deployed', a: 'off'}, requirements: {}, modes: {}}]};
  assert.equal(findNode(setLogic(tree, 'g', 'parallel'), 'g')!.switch, undefined);
  assert.deepEqual(clearStates(tree, 'd').modes![0].states, {a: 'off'});
  assert.equal(clearStates(tree, 'x'), tree);
});
