import test from 'node:test';
import assert from 'node:assert/strict';
import type {MissionProfile, SavedRun} from '../../services/project-api/store';
import {
  NOMINAL, designModes, duplicateModeNames, embedMission, findMode, missionStale, namedModes, phasesUsing, effectiveTree, embedProfile, missionElements, missionIssues, missionLength, modeIssues, modeOptions, modesOf, newMode, newPhase,
  profileChoices, profileStale, pruneModes, putMode, removeMode, requirementLabel, requirementOf, setMode, setRequirement, setState, stateChoices, stateIssue, stateOf,
  unitFactor, upgradeDraft, convertSpares, mixedSpares, type Mission, type Phase,
} from '../../web/analysis/mission';
import {findNode, type SystemNode} from '../../web/analysis/systemTree';

const tree: SystemNode = {id: 'root', kind: 'series', name: 'Spacecraft', children: [
  {id: 'pumps', kind: 'parallel', name: 'Pumps', children: [
    {id: 'a', kind: 'part', name: 'Pump A', part_id: 'p', state_models: {warm: {estimate: 0.5, basis: 'Judgment'}}},
    {id: 'b', kind: 'part', name: 'Pump B', part_id: 'p'},
  ]},
  {id: 'loop', kind: 'subsystem', name: 'Loop', system_id: 'loop', source: 'design', reference: {run_id: 'd'}},
  {id: 'box', kind: 'subsystem', name: 'Radio', system_id: 'radio', source: 'model', reference: {run_id: 'f', model: 'Weibull'}},
]};

test('elements are parts and subsystems, and a state needs its model', () => {
  const elements = missionElements(tree);
  assert.deepEqual(elements.map(e => [e.id, e.kind]), [['a', 'part'], ['b', 'part'], ['loop', 'design'], ['box', 'model']]);
  assert.equal(stateIssue(elements[0], 'warm'), undefined);
  assert.match(stateIssue(elements[0], 'cold')!, /Pump A has no cold model/);
  assert.equal(stateIssue(elements[1], 'on'), undefined);
  assert.match(stateIssue(elements[3], 'warm')!, /on its System/);
  assert.match(stateIssue(elements[1], 'off')!, /Pump B has no off model/);
  assert.equal(stateIssue({...elements[1], node: {...elements[1].node, state_models: {off: {estimate: 0, basis: 'Unpowered'}}}}, 'off'), undefined);
  assert.equal(stateIssue(elements[2], 'cold'), undefined);
});

test('Nominal always exists and is stored only when it changes something', () => {
  assert.deepEqual(modesOf(tree).map(mode => [mode.id, mode.name]), [[NOMINAL, 'Nominal']]);
  const nominal = setState(modesOf(tree)[0], 'a', 'warm');
  const withNominal = putMode(tree, nominal);
  assert.deepEqual(withNominal.modes, [{...nominal}]);
  assert.equal(putMode(withNominal, setState(nominal, 'a', 'on')).modes, undefined);
  const cruise = {...newMode('Cruise'), id: 'cruise'};
  const both = putMode(withNominal, cruise);
  assert.deepEqual(modesOf(both).map(mode => mode.id), [NOMINAL, 'cruise']);
  assert.equal(removeMode(both, NOMINAL), both);
  assert.deepEqual(modesOf(removeMode(both, 'cruise')).map(mode => mode.id), [NOMINAL]);
});

test('states, subsystem modes and requirements stay sparse', () => {
  let mode = newMode('Cruise');
  mode = setState(mode, 'a', 'warm');
  mode = setState(mode, 'b', 'on');
  mode = setMode(mode, 'loop', 'all:cold');
  assert.deepEqual(mode.states, {a: 'warm'});
  assert.deepEqual(mode.modes, {loop: 'all:cold'});
  assert.equal(stateOf(mode, 'b'), 'on');
  // An explicit Nominal is kept; only the default (the subsystem's mode of the same name) is implicit.
  assert.deepEqual(setMode(mode, 'loop', NOMINAL).modes, {loop: NOMINAL});
  assert.deepEqual(setMode(mode, 'loop', '').modes, {});
  assert.deepEqual(setRequirement(setRequirement(mode, 'pumps', {k: 2}), 'pumps', undefined).requirements, {});
});

test('a mode applies its requirements and otherwise follows Nominal', () => {
  const nominal = setRequirement(modesOf(tree)[0], 'box', {required: false});
  const cruise = setRequirement({...newMode('Cruise'), id: 'cruise'}, 'pumps', {k: 2});
  const design = putMode(putMode(tree, nominal), cruise);
  const view = effectiveTree(design, modesOf(design)[1]);
  assert.equal(findNode(view, 'pumps')!.kind, 'series');
  assert.equal(requirementLabel(findNode(view, 'pumps')!), 'All required');
  assert.equal(findNode(view, 'box')!.required, false);
  assert.deepEqual(requirementOf(design, modesOf(design)[1], 'box'), {required: false});
  // As designed overrides what Nominal says.
  const designed = putMode(design, setRequirement(modesOf(design)[1], 'box', {required: true}));
  assert.equal(findNode(effectiveTree(designed, modesOf(designed)[1]), 'box')!.required, undefined);
  assert.equal(requirementLabel(findNode(effectiveTree(design, modesOf(design)[0]), 'pumps')!), 'Any 1 of 2');
  // K that the design no longer allows.
  assert.deepEqual(modeIssues(tree, cruise), []);
  assert.deepEqual(modeIssues(tree, setRequirement(cruise, 'pumps', {k: 3})), ['Cruise: Pumps needs K between 1 and 2.']);
});

test('requirements belong to groups and top-level elements, and Off states that defeat them are flagged', () => {
  const warm = {estimate: 0.5, basis: 'x'};
  const design: SystemNode = {...tree, children: tree.children!.map(child => child.id === 'pumps'
    ? {...child, children: child.children!.map(pump => ({...pump, state_models: {off: warm}}))} : child.id === 'box' ? {...child, state_models: {off: warm}} : child)};
  // A pump inside the parallel group follows the group; its own requirement is pruned.
  const nested = putMode(design, setRequirement(setRequirement(newMode('M'), 'a', {required: false}), 'pumps', {k: 2}));
  assert.deepEqual(pruneModes(nested).modes![0].requirements, {pumps: {k: 2}});
  // One pump Off: the parallel group still works. Both Off, or the radio Off, defeats the system.
  const one = setState(newMode('Cruise'), 'a', 'off');
  assert.deepEqual(modeIssues(design, one), []);
  const both = setState(one, 'b', 'off');
  assert.deepEqual(modeIssues(design, both), ['Cruise: the system cannot succeed while Pump A, Pump B are Off. Make the group or element that needs them Not required, or change the state.']);
  assert.deepEqual(modeIssues(design, setRequirement(both, 'pumps', {required: false})), []);
  assert.match(modeIssues(design, setState(newMode('Cruise'), 'box', 'off'))[0], /while Radio is Off/);
  assert.match(modeIssues(design, setMode(newMode('Cruise'), 'loop', 'all:off'))[0], /while Loop is Off/);
});

test('mission length converts units and issues name what to fix', () => {
  assert.equal(unitFactor('days', 'hours'), 24);
  assert.equal(unitFactor('cycles', 'hours'), undefined);
  const spare = setState({...newMode('Spare'), id: 'spare'}, 'b', 'cold');
  const design = putMode(tree, spare);
  const mission: Mission = {phases: [newPhase('Launch', 2, 'days'), newPhase('Cruise', 1, 'years')]};
  assert.equal(mission.phases[0].mode, NOMINAL);
  assert.equal(missionLength(mission, 'hours'), 48 + 8766);
  assert.deepEqual(missionIssues(mission, design, 'hours'), []);
  mission.phases[0] = {...mission.phases[0], name: '', duration: 0, mode: 'spare'};
  // A mode name the design has not defined runs as Nominal, so it is not a problem.
  mission.phases[1] = {...mission.phases[1], unit: 'cycles', mode: 'Gone'};
  assert.equal(missionLength(mission, 'hours'), undefined);
  assert.deepEqual(missionIssues(mission, design, 'hours'), [
    'Phase 1 needs a name.',
    'Phase 1: enter a duration greater than zero.',
    'Spare: Pump B has no cold model. Set one on its Part and update the block.',
    'Spare: Pumps: Pump B is Cold beside working members, but a parallel group does not switch spares in. Use a standby group.',
    'Cruise: cycles cannot be converted to the system\'s hours.',
  ]);
});

test('profiles are offered at their newest saved revision and embedded by value', () => {
  const profile = (revision: number, draft = false): MissionProfile => ({id: 'orbit', revision, name: 'Orbit', unit: 'hours', channels: [], rows: [{Block: 'Sunlit', Duration: 1, Duty: 1}], owner_id: 's', draft, save_command: 'x'});
  const profiles = [profile(1), profile(2), profile(3, true)];
  assert.deepEqual(profileChoices(profiles).map(p => p.revision), [2]);
  const embedded = embedProfile(profiles[0]);
  assert.deepEqual(Object.keys(embedded).sort(), ['channels', 'id', 'name', 'revision', 'rows', 'unit']);
  assert.notEqual(embedded.rows, profiles[0].rows);
  const phase = {...newPhase('Orbit', 1, 'hours'), profile: embedded};
  assert.equal(profileStale(phase, profiles)?.revision, 2);
  assert.equal(profileStale({...phase, profile: embedProfile(profiles[1])}, profiles), undefined);
});

test('a subsystem design offers Nominal and its named modes, and missing ones are reported', () => {
  const design = {id: 'd', project_id: 'p', created_at: '2026-11-01', analysis_id: 'a', owner: {kind: 'system', id: 'loop'}, workspace: 'system', input_revision: 1,
    settings: {tree: {id: 'r', kind: 'series', children: [], modes: [{id: 'safe', name: 'Safe mode', states: {}, requirements: {}, modes: {}}]}}, result: {fits: {}, notices: [], build_provenance: null}} as unknown as SavedRun;
  const loop = missionElements(tree).find(element => element.id === 'loop')!.node;
  assert.deepEqual(designModes(loop, [design]).map(mode => mode.name), ['Nominal', 'Safe mode']);
  assert.deepEqual(modeOptions(loop, [design]).map(option => option.value), ['', 'all:on', 'all:warm', 'all:cold', 'all:off', NOMINAL, 'safe']);
  assert.deepEqual(modeOptions(loop, [design]).map(option => option.label), ['Same name · Nominal', 'On', 'Warm', 'Cold', 'Off', 'Nominal', 'Safe mode']);
  // By default a subsystem runs its mode of the parent mode's name, ignoring case.
  assert.equal(modeOptions(loop, [design], 'safe MODE')[0].label, 'Same name · Safe mode');
  assert.equal(modeOptions(loop, [design], 'Cruise')[0].label, 'Same name · Nominal');
  assert.deepEqual(modeIssues(tree, setMode(newMode('Cruise'), 'loop', 'safe'), [design]), []);
  assert.deepEqual(modeIssues(tree, setMode(newMode('Cruise'), 'loop', 'gone'), [design]), ['Cruise: the mode chosen for Loop is not in its pinned design.']);
});

test('modes are pruned with the design, and old phase states become modes', () => {
  const spare = setRequirement(setState(newMode('Spare'), 'b', 'warm'), 'pumps', {k: 2});
  const design = putMode(tree, spare);
  const pruned = pruneModes({...design, children: design.children!.slice(1)});
  assert.deepEqual([pruned.modes![0].states, pruned.modes![0].requirements], [{}, {}]);

  const old = {phases: [
    {id: '1', name: 'Launch', duration: 1, unit: 'hours', states: {}, modes: {}},
    {id: '2', name: 'Cruise', duration: 1, unit: 'hours', states: {b: 'warm'}, modes: {loop: 'all:on'}},
    {id: '3', name: 'Return', duration: 1, unit: 'hours', states: {b: 'warm'}, modes: {loop: 'all:on'}},
  ]} as unknown as Mission;
  const upgraded = upgradeDraft({...tree, modes: [{id: 'm', name: 'Old', states: {}, modes: {}} as never]}, old)!;
  const phases = upgraded.mission!.phases as (Phase & {states?: unknown})[];
  assert.equal(phases[0].mode, NOMINAL);
  assert.equal(phases[1].mode, phases[2].mode);
  assert.equal(phases[1].states, undefined);
  const made = modesOf(upgraded.tree).find(mode => mode.id === phases[1].mode)!;
  assert.deepEqual([made.name, made.states, made.modes], ['Cruise', {b: 'warm'}, {}]);
  assert.deepEqual(modesOf(upgraded.tree).find(mode => mode.id === 'm')!.requirements, {});
  assert.equal(upgraded.removedCombinations, false);
  assert.equal(upgradeDraft(upgraded.tree, upgraded.mission), undefined);
  // Coupled combinations are no longer supported: groups fall back to their group type.
  const legacy = {...tree, operating_states: [{pumps: 1}], modes: [{id: 'm', name: 'M', states: {}, modes: {}, requirements: {root: {operating_states: []}, pumps: {k: 2}}}]} as unknown as SystemNode;
  const cleaned = upgradeDraft(legacy, undefined)!;
  assert.equal(cleaned.removedCombinations, true);
  assert.equal('operating_states' in cleaned.tree, false);
  assert.deepEqual(cleaned.tree.modes![0].requirements, {pumps: {k: 2}});
});

test('phases find modes by name; names a design lacks run as its Nominal', () => {
  const nominal = setState(modesOf(tree)[0], 'b', 'warm');
  const launch = setState({...newMode('Launch'), id: 'launch'}, 'b', 'off');
  const design = putMode(putMode(tree, nominal), launch);
  assert.equal(findMode(design, 'launch').id, 'launch');
  assert.equal(findMode(design, ' LAUNCH ').id, 'launch');
  const cruise = findMode(design, 'Cruise');
  assert.deepEqual([cruise.virtual, cruise.name, cruise.states, cruise.requirements], [true, 'Cruise', {b: 'warm'}, {}]);
  const missions = [
    {id: 'm1', name: 'LEO', number: '', revision: '', version: 3, phases: [
      {id: 'p1', name: 'Launch', duration: 1, unit: 'days', profile_id: null},
      {id: 'p2', name: 'Cruise', duration: 1, unit: 'years', profile_id: 'orbit'},
      {id: 'p3', name: 'Return', duration: 1, unit: 'days', profile_id: null, mode: 'launch'},
    ]},
    {id: 'm2', name: 'Old', number: '', revision: '', version: 1, archived: true, phases: [{id: 'p4', name: 'Retired', duration: 1, unit: 'days', profile_id: null}]},
  ];
  assert.deepEqual(namedModes(design, missions).map(mode => mode.name), ['Nominal', 'Launch', 'Cruise']);
  assert.deepEqual(phasesUsing(missions, 'Launch').map(({phase}) => phase.name), ['Launch', 'Return']);
  assert.deepEqual(duplicateModeNames(putMode(design, {...newMode('launch'), id: 'again'})), ['launch']);
  const profiles: MissionProfile[] = [{id: 'orbit', revision: 1, name: 'Orbit', unit: 'hours', channels: [], rows: [{Block: 'Sunlit', Duration: 1, Duty: 1}]}];
  const embedded = embedMission(missions[0], profiles);
  assert.deepEqual(embedded.phases.map(phase => [phase.mode, phase.profile?.revision ?? null]), [['Launch', null], ['Cruise', 1], ['launch', null]]);
  assert.deepEqual([embedded.id, embedded.version, missionStale(embedded, missions, profiles)], ['m1', 3, false]);
  assert.equal(missionStale(embedded, [{...missions[0], version: 4}], profiles), true);
  assert.equal(missionStale(embedded, missions, [...profiles, {...profiles[0], revision: 2}]), true);
});

test('standby members and deployment items have their own states and requirements', () => {
  const off = {estimate: 0, basis: 'Unpowered'};
  const design: SystemNode = {id: 'root', kind: 'series', name: 'Craft', children: [
    {id: 'g', kind: 'standby', name: 'Pumps', switch: {kind: 'specified', value: 0.99, basis: 'Vendor'}, children: [
      {id: 'a', kind: 'part', name: 'Pump A', state_models: {off}},
      {id: 'b', kind: 'part', name: 'Pump B', state_models: {off}},
    ]},
    {id: 'd', kind: 'part', name: 'Antenna release', deployment: {demand: {kind: 'specified', value: 0.95, basis: 'Pyro data'}}, reference: {run_id: 'r', model: 'Weibull'}},
  ]};
  const elements = missionElements(design);
  assert.deepEqual(elements.map(e => [e.id, e.role]), [['a', 'active'], ['b', 'spare'], ['d', 'deployment']]);
  assert.deepEqual(stateChoices(elements[1]).map(c => c.label), ['Hot spare', 'Warm spare', 'Cold spare', 'Off spare']);
  assert.deepEqual(stateChoices(elements[2]).map(c => c.value), ['undeployed', 'deployed']);
  // A deployment item is Un-deployed unless a mode deploys it; it ages by its Off model in storage.
  const mode = newMode('Ops');
  assert.equal(stateOf(mode, 'd', elements[2]), 'undeployed');
  assert.deepEqual(setState(setState(mode, 'd', 'deployed', elements[2]), 'd', 'undeployed', elements[2]).states, {});
  assert.match(stateIssue(elements[2], 'undeployed')!, /no off model/);
  assert.equal(stateIssue(elements[2], 'deployed'), undefined);
  assert.match(stateIssue(elements[2], 'on')!, /Un-deployed or Deployed/);
  assert.match(stateIssue(elements[0], 'deployed')!, /Only a deployment item/);
  // An Off spare is still a spare; an Off active unit takes the group out.
  const deployed = setState(mode, 'd', 'deployed', elements[2]);
  assert.deepEqual(modeIssues(design, setState(deployed, 'b', 'off')), []);
  assert.match(modeIssues(design, setState(deployed, 'a', 'off'))[0], /while Pump A is Off/);
  // Standby groups take no working-count requirement.
  assert.match(modeIssues(design, setRequirement(deployed, 'g', {k: 1}))[0], /required as designed or not required/);
  assert.equal(findNode(effectiveTree(design, setRequirement(deployed, 'g', {k: 1})), 'g')!.kind, 'standby');
});

test('a dormant member beside working ones is reported, and earlier spares become standby groups', () => {
  const cold = {cold: {estimate: 0.1, basis: 'Vendor'}};
  const pump = (id: string): SystemNode => ({id, kind: 'part', name: 'Pump ' + id.toUpperCase(), part_id: 'p', state_models: cold, reference: {run_id: 'r', model: 'Weibull'}});
  const pair: SystemNode = {id: 'root', kind: 'series', name: 'Loop', children: [{id: 'g', kind: 'parallel', name: 'Pump pair', children: [pump('a'), pump('b'), pump('c')]}],
    modes: [{id: NOMINAL, name: 'Nominal', states: {a: 'cold'}, requirements: {}, modes: {}}, {id: 'k', name: 'Both', states: {}, requirements: {g: {k: 2}}, modes: {}}]};
  const nominal = modesOf(pair)[0];
  assert.deepEqual(mixedSpares(pair, nominal), ['Pump pair: Pump A is Cold beside working members, but a parallel group does not switch spares in. Use a standby group.']);
  // The whole group dormant, a dormant member in series, or Off members are not spares.
  assert.deepEqual(mixedSpares(pair, setState(setState(nominal, 'b', 'cold'), 'c', 'cold')), []);
  assert.deepEqual(mixedSpares({...pair, children: [{...pair.children![0], kind: 'series'}]}, nominal), []);
  assert.deepEqual(mixedSpares(pair, {...nominal, states: {a: 'cold', b: 'off', c: 'off'}}), []);
  assert.ok(modeIssues(pair, nominal).some(issue => issue.startsWith('Nominal: Pump pair: Pump A is Cold')));

  // The first member On in Nominal becomes the active unit; the others are spares in order, and K requirements go.
  const converted = convertSpares(pair)!;
  assert.deepEqual(converted.converted, ['Pump pair']);
  const group = findNode(converted.tree, 'g')!;
  assert.equal(group.kind, 'standby');
  assert.deepEqual(group.children!.map(child => child.id), ['b', 'a', 'c']);
  assert.deepEqual(group.switch, {kind: 'specified', value: 1, basis: 'Converted from a parallel group'});
  assert.deepEqual(modesOf(converted.tree)[1].requirements, {});
  assert.deepEqual(mixedSpares(converted.tree, modesOf(converted.tree)[0]), []);
  assert.equal(convertSpares(converted.tree), undefined);
  // Groups a standby group cannot hold are left for the issue to report.
  const five = {...pair, children: [{...pair.children![0], children: ['a', 'b', 'c', 'd', 'e'].map(pump)}]};
  assert.equal(convertSpares(five), undefined);
  const nested = {...pair, children: [{...pair.children![0], children: [pump('a'), {id: 's', kind: 'series', name: 'String', children: [pump('b')]}]}]};
  assert.equal(convertSpares(nested), undefined);
  assert.equal(mixedSpares(nested, modesOf(nested)[0]).length, 1);
});
