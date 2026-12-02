/**
 * How a system design operates. Modes are the one place that says so: each element's state, each
 * block's requirement and each subsystem's mode. Nominal always exists and is used when there are no
 * phases. Missions are project items: timelines of phases, each with a duration, a profile from the
 * library that repeats to fill it, and the name of the mode a design runs in. A design without a mode
 * of that name runs its Nominal mode, and a subsystem follows its parent's mode by name. A result
 * embeds the mission and its profiles by value, so it keeps the exact versions it used.
 */
import type {MissionPhase, MissionProfile, ProjectMission, SavedRun} from '../../services/project-api/store';
import {MAX_STANDBY, isGroup, logicLabel, walk, type DesignMode, type Requirement, type SystemNode} from './systemTree';

/**
 * Spares count toward requirements; an element that is Off does not, though it still ages. A standby
 * spare's state is how it waits. A deployment item is Un-deployed until a phase deploys it.
 */
export type ElementState = 'on' | 'warm' | 'cold' | 'off' | 'undeployed' | 'deployed';
/** A subsystem's mode: one of its design's modes, or every element in one state. */
export type ModeChoice = string;
export type PhaseProfile = Pick<MissionProfile, 'id' | 'revision' | 'name' | 'unit' | 'channels' | 'rows'>;
export type Phase = {id: string; name: string; duration: number; unit: string; profile?: PhaseProfile | null; mode: string};
/** A mission as a calculation uses it: its phases with profiles embedded, and the mission version it came from. */
export type Mission = {id?: string; version?: number; name?: string; phases: Phase[]};

export const NOMINAL = 'nominal';
export const MAX_PHASES = 20;
export const MAX_MODES = 20;
export const UNITS = ['hours', 'days', 'months', 'years', 'cycles', 'minutes', 'seconds'];
export const STATE_LABELS: Record<ElementState, string> = {on: 'On', warm: 'Warm', cold: 'Cold', off: 'Off', undeployed: 'Un-deployed', deployed: 'Deployed'};
/** The states an element can take, by its role, with their labels. */
export function stateChoices(element: MissionElement): {value: ElementState; label: string}[] {
  if (element.role === 'deployment') return [{value: 'undeployed', label: 'Un-deployed'}, {value: 'deployed', label: 'Deployed'}];
  if (element.role === 'spare') return [{value: 'on', label: 'Hot spare'}, {value: 'warm', label: 'Warm spare'}, {value: 'cold', label: 'Cold spare'}, {value: 'off', label: 'Off spare'}];
  return (['on', 'warm', 'cold', 'off'] as const).map(value => ({value, label: STATE_LABELS[value]}));
}
/** A subsystem's whole-design states: every element in that state, with the design's Nominal requirements. */
export const UNIFORM_MODES: Record<string, string> = {'all:on': 'On', 'all:warm': 'Warm', 'all:cold': 'Cold', 'all:off': 'Off'};
const UNIFORM_STATES: Record<string, ElementState> = {'all:on': 'on', 'all:warm': 'warm', 'all:cold': 'cold', 'all:off': 'off'};
const HOURS: Record<string, number> = {hours: 1, days: 24, months: 365.25 * 24 / 12, years: 365.25 * 24, minutes: 1 / 60, seconds: 1 / 3600};

/** The factor that converts `from` to `to`, or undefined when they are not convertible (cycles). */
export function unitFactor(from: string, to: string): number | undefined {
  if (from === to) return 1;
  if (from in HOURS && to in HOURS) return HOURS[from] / HOURS[to];
}

export const newPhase = (name: string, duration: number, unit: string, mode = NOMINAL): Phase =>
  ({id: crypto.randomUUID(), name, duration, unit, profile: null, mode});

/** The mission's total length in the system unit, or undefined if a phase's unit cannot be converted. */
export function missionLength(mission: {phases: {duration: number; unit: string}[]}, unit: string): number | undefined {
  let total = 0;
  for (const phase of mission.phases) {
    const factor = unitFactor(phase.unit, unit);
    if (factor === undefined) return;
    total += phase.duration * factor;
  }
  return total;
}

/** A design element that a mode puts in a state: a part, a black-box subsystem, or a subsystem design (by mode). */
/** Its role: a standby group's active unit or a spare, or a deployment item. */
export type MissionElement = {id: string; name: string; kind: 'part' | 'model' | 'design'; node: SystemNode; role?: 'active' | 'spare' | 'deployment'};
export function missionElements(tree: SystemNode): MissionElement[] {
  const roles = new Map<string, MissionElement['role']>();
  for (const node of walk(tree)) if (node.kind === 'standby') node.children?.forEach((child, i) => roles.set(child.id, i ? 'spare' : 'active'));
  return walk(tree).flatMap((node): MissionElement[] => {
    const role = node.kind === 'part' && node.deployment ? 'deployment' as const : roles.get(node.id);
    if (node.kind === 'part') return [{id: node.id, name: node.name || 'Part', kind: 'part', node, ...(role ? {role} : {})}];
    if (node.kind === 'subsystem') return [{id: node.id, name: node.name || 'Subsystem', kind: node.source === 'model' ? 'model' : 'design', node, ...(role ? {role} : {})}];
    return [];
  });
}

/** Why an element cannot be in a state, if it cannot: it has no model for that state. */
export function stateIssue(element: MissionElement, state: ElementState): string | undefined {
  if (element.role === 'deployment') {
    if (state !== 'undeployed' && state !== 'deployed') return `${element.name} is a deployment item: set it Un-deployed or Deployed.`;
    if (state === 'undeployed' && element.node.reference && !element.node.state_models?.off)
      return `${element.name} has no off model. It ages by it while Un-deployed; set one on its Part and update the block.`;
    return;
  }
  if (state === 'undeployed' || state === 'deployed') return `Only a deployment item can be ${STATE_LABELS[state]}.`;
  if (state === 'on' || element.kind === 'design') return;
  const model = element.node.state_models?.[state];
  if (!model) return `${element.name} has no ${STATE_LABELS[state].toLowerCase()} model. Set one on its ${element.kind === 'part' ? 'Part' : 'System'} and update the block.`;
}

const blank = (id: string, name: string): DesignMode => ({id, name, states: {}, requirements: {}, modes: {}});
export const newMode = (name: string): DesignMode => blank(crypto.randomUUID(), name);

/** Mode names match ignoring case and repeated spaces. */
export const nameKey = (name: string) => name.trim().replace(/\s+/g, ' ').toLowerCase();
/** The mode name a mission phase runs in: its own name unless it names another. */
export const phaseMode = (phase: Pick<MissionPhase, 'name' | 'mode'>) => phase.mode?.trim() || phase.name.trim();
/** A mode a phase names that the design has not defined: its Nominal mode under that name. */
export type NamedMode = DesignMode & {virtual?: boolean};
/** A design's mode by ID or name. A name the design has no mode for is its Nominal mode, marked virtual. */
export function findMode(tree: SystemNode, ref: string): NamedMode {
  const modes = modesOf(tree);
  const found = modes.find(mode => mode.id === ref) || modes.find(mode => nameKey(mode.name) === nameKey(ref));
  if (found) return found;
  // Requirements stay unset so they follow Nominal's; states and subsystem modes are Nominal's.
  return {...modes[0], id: 'named:' + ref, name: ref, requirements: {}, virtual: true};
}
/** The design's modes, then one virtual mode for each phase mode name it has not defined. */
export function namedModes(tree: SystemNode, missions: ProjectMission[]): NamedMode[] {
  const modes: NamedMode[] = modesOf(tree);
  for (const name of missionModeNames(missions)) if (!modes.some(mode => nameKey(mode.name) === nameKey(name))) modes.push(findMode(tree, name));
  return modes;
}
/** Every mode name the project's active missions use, in order of first use. */
export function missionModeNames(missions: ProjectMission[]): string[] {
  const names = new Map<string, string>();
  for (const mission of missions) if (!mission.archived) for (const phase of mission.phases) {
    const name = phaseMode(phase);
    if (name && !names.has(nameKey(name))) names.set(nameKey(name), name);
  }
  return [...names.values()];
}
/** The phases, across active missions, that run in a mode of this name. */
export const phasesUsing = (missions: ProjectMission[], name: string) => missions.filter(mission => !mission.archived)
  .flatMap(mission => mission.phases.filter(phase => nameKey(phaseMode(phase)) === nameKey(name)).map(phase => ({mission, phase})));
/** Names that two modes of the design share. Phases find modes by name, so names must be distinct. */
export function duplicateModeNames(tree: SystemNode): string[] {
  const seen = new Set<string>(), out = new Set<string>();
  for (const mode of modesOf(tree)) {const key = nameKey(mode.name); if (seen.has(key)) out.add(mode.name); seen.add(key);}
  return [...out];
}

/** The design's modes, Nominal first. Nominal exists even when nothing is stored for it. */
export function modesOf(tree: SystemNode): DesignMode[] {
  const modes = tree.modes || [];
  const nominal = modes.find(mode => mode.id === NOMINAL);
  return [{...blank(NOMINAL, 'Nominal'), ...nominal, name: 'Nominal'},
    ...modes.filter(mode => mode.id !== NOMINAL).map(mode => ({...blank(mode.id, mode.name), ...mode}))];
}
const empty = (mode: DesignMode) => !Object.keys(mode.states).length && !Object.keys(mode.requirements).length && !Object.keys(mode.modes).length;
function withModes(tree: SystemNode, modes: DesignMode[]): SystemNode {
  const {modes: _, ...rest} = tree;
  const kept = modes.filter(mode => mode.id !== NOMINAL || !empty(mode));
  return kept.length ? {...rest, modes: kept} : rest;
}
/** The design with one mode added or replaced. Nothing is stored for a Nominal mode that changes nothing. */
export function putMode(tree: SystemNode, mode: DesignMode): SystemNode {
  const modes = modesOf(tree);
  const index = modes.findIndex(entry => entry.id === mode.id);
  return withModes(tree, index < 0 ? [...modes, mode] : modes.map((entry, i) => i === index ? mode : entry));
}
export const removeMode = (tree: SystemNode, id: string) => id === NOMINAL ? tree : withModes(tree, modesOf(tree).filter(mode => mode.id !== id));

/** The state an element left out of a mode is in: On, or Un-deployed for a deployment item. */
const defaultState = (element?: Pick<MissionElement, 'role'>): ElementState => element?.role === 'deployment' ? 'undeployed' : 'on';
/** An element's state in a mode; elements left out are in their default state. */
export const stateOf = (mode: DesignMode, id: string, element?: Pick<MissionElement, 'role'>): ElementState => mode.states[id] || defaultState(element);
/** Sets one element's state, keeping the default implicit. */
export function setState(mode: DesignMode, id: string, state: ElementState, element?: Pick<MissionElement, 'role'>): DesignMode {
  const states = {...mode.states};
  if (state === defaultState(element)) delete states[id]; else states[id] = state;
  return {...mode, states};
}
/** Sets a subsystem design's mode. An empty choice is the default: its own mode of the same name. */
export function setMode(mode: DesignMode, id: string, choice: ModeChoice): DesignMode {
  const modes = {...mode.modes};
  if (!choice) delete modes[id]; else modes[id] = choice;
  return {...mode, modes};
}
/** Sets a block's requirement in a mode; undefined means as in Nominal (or, for Nominal, as designed). */
export function setRequirement(mode: DesignMode, id: string, requirement: Requirement | undefined): DesignMode {
  const requirements = {...mode.requirements};
  if (requirement) requirements[id] = requirement; else delete requirements[id];
  return {...mode, requirements};
}

/** A block as one mode evaluates it: its requirement applied, and whether it is required at all. */
export type EffectiveNode = SystemNode;
function apply(node: SystemNode, requirement: Requirement | undefined): EffectiveNode {
  const {children: _, ...out}: EffectiveNode = node;
  if (!requirement) return out;
  if ('required' in requirement) return requirement.required ? out : {...out, required: false};
  if (!isGroup(node) || node.kind === 'standby') return out;
  const n = node.children?.length || 0, k = requirement.k;
  return {...out, kind: k === n ? 'series' : k === 1 ? 'parallel' : 'koon', k};
}
/** A block's requirement in a mode: the mode's own, or Nominal's when it leaves it unset. */
export function requirementOf(tree: SystemNode, mode: DesignMode, id: string): Requirement | undefined {
  return mode.requirements[id] ?? (mode.id === NOMINAL ? undefined : modesOf(tree)[0].requirements[id]);
}
/** The design's own blocks with one mode's requirements applied. Subsystem designs are blocks here. */
export function effectiveTree(tree: SystemNode, mode: DesignMode): EffectiveNode {
  const visit = (node: SystemNode): EffectiveNode => {
    const out = apply(node, requirementOf(tree, mode, node.id));
    return node.children ? {...out, children: node.children.map(visit)} : out;
  };
  return visit(tree);
}
export const requirementLabel = (node: EffectiveNode) =>
  node.required === false ? 'Not required' : isGroup(node) ? logicLabel(node) : 'Required';

/** The modes a subsystem block's pinned design offers, Nominal first. */
export function designModes(node: SystemNode, runs: SavedRun[]): DesignMode[] {
  if (node.kind !== 'subsystem' || node.source !== 'design' || !node.reference) return [];
  const run = runs.find(entry => entry.id === node.reference!.run_id);
  const tree = (run?.settings as {tree?: SystemNode} | undefined)?.tree;
  return tree ? modesOf(tree) : [];
}
/** The subsystem mode a parent mode runs by default: the subsystem's mode of the same name, else its Nominal. */
export function defaultSubsystemMode(node: SystemNode, runs: SavedRun[], parentMode: string): string {
  const modes = designModes(node, runs);
  return modes.find(mode => nameKey(mode.name) === nameKey(parentMode))?.name || 'Nominal';
}
/** The choices for a subsystem design: the default (by name), the element states for the whole design, then its own modes. */
export const modeOptions = (node: SystemNode, runs: SavedRun[], parentMode = 'Nominal') => {
  const modes = designModes(node, runs);
  return [
    {value: '', label: `Same name · ${defaultSubsystemMode(node, runs, parentMode)}`},
    ...Object.entries(UNIFORM_MODES).map(([value, label]) => ({value, label})),
    ...(modes.length ? modes : [blank(NOMINAL, 'Nominal')]).map(mode => ({value: mode.id, label: mode.name})),
  ];
};

/** Whether a block works ('on'), is dormant (every element Warm or Cold) or neither in a mode. Off and deployment items are neither. */
function activity(node: EffectiveNode, mode: DesignMode, elements: Map<string, MissionElement>): 'on' | 'dormant' | undefined {
  const element = elements.get(node.id);
  if (element) {
    const state = element.kind === 'design' ? UNIFORM_STATES[mode.modes[node.id]] || 'on' : stateOf(mode, node.id, element);
    return state === 'on' ? 'on' : state === 'warm' || state === 'cold' ? 'dormant' : undefined;
  }
  if (node.kind === 'standby') return node.children?.length ? activity(node.children[0], mode, elements) : undefined;
  const found = new Set((node.children || []).filter(child => child.required !== false).map(child => activity(child, mode, elements)).filter(Boolean));
  return found.size === 1 ? [...found][0] : undefined;
}
/**
 * Parallel and K of N groups holding a dormant member beside working ones. Nothing switches such a
 * spare in, so it would count as working while aging at its dormant rate; spares belong in standby groups.
 */
export function mixedSpares(tree: SystemNode, mode: DesignMode): string[] {
  return spareGroups(tree, mode).map(({group, spare, state}) =>
    `${group.name || 'A group'}: ${spare.name || 'a member'} is ${state} beside working members, but a parallel group does not switch spares in. Use a standby group.`);
}
function spareGroups(tree: SystemNode, mode: DesignMode): {group: EffectiveNode; spare: EffectiveNode; state: string}[] {
  const elements = new Map(missionElements(tree).map(element => [element.id, element]));
  return walk(effectiveTree(tree, mode)).flatMap(group => {
    if (group.required === false || (group.kind !== 'parallel' && group.kind !== 'koon')) return [];
    const members = (group.children || []).filter(child => child.required !== false).map(child => ({child, activity: activity(child, mode, elements)}));
    const spare = members.find(member => member.activity === 'dormant')?.child;
    if (!spare || !members.some(member => member.activity === 'on')) return [];
    const element = elements.get(spare.id);
    return [{group, spare, state: element && element.kind !== 'design' ? STATE_LABELS[stateOf(mode, spare.id, element)] : 'dormant'}];
  });
}
/** Whether a group can become a standby group: 2 to 4 single, non-deployment members needing one working. */
const convertible = (node: SystemNode) => (node.kind === 'parallel' || (node.kind === 'koon' && node.k === 1))
  && (node.children?.length || 0) >= 2 && node.children!.length <= MAX_STANDBY
  && node.children!.every(child => (child.kind === 'part' && !child.deployment) || (child.kind === 'subsystem' && child.source === 'model'));
/**
 * Earlier designs put warm and cold spares in parallel groups, where nothing switched them in. Each such
 * group that can be one becomes a standby group with a perfect switch: the first member On in Nominal is
 * the active unit, the others are spares in their order (On ones hot), and modes keep their states.
 * Groups that cannot be converted are left for `mixedSpares` to report. Returns undefined when nothing changes.
 */
export function convertSpares(tree: SystemNode): {tree: SystemNode; converted: string[]} | undefined {
  const modes = modesOf(tree);
  const ids = new Set(modes.flatMap(mode => spareGroups(tree, mode).map(({group}) => group.id)));
  const groups = walk(tree).filter(node => ids.has(node.id) && convertible(node));
  if (!groups.length) return;
  const nominal = modes[0], elements = new Map(missionElements(tree).map(element => [element.id, element]));
  const convert = (node: SystemNode): SystemNode => {
    const children = node.children?.map(convert);
    if (!groups.some(group => group.id === node.id)) return children ? {...node, children} : node;
    const first = Math.max(0, children!.findIndex(child => stateOf(nominal, child.id, elements.get(child.id)) === 'on'));
    const {k: _, ...rest} = node;
    return {...rest, kind: 'standby', children: [children![first], ...children!.filter((_, i) => i !== first)],
      switch: {kind: 'specified', value: 1, basis: 'Converted from a parallel group'}};
  };
  const converted = convert(tree), changed = new Set(groups.map(group => group.id));
  // Standby groups take no working-count requirement.
  const next = converted.modes ? {...converted, modes: converted.modes.map(mode => ({...mode, requirements: Object.fromEntries(
    Object.entries(mode.requirements || {}).filter(([id, requirement]) => !(changed.has(id) && 'k' in requirement)))}))} : converted;
  return {tree: next, converted: groups.map(group => group.name || 'Parallel group')};
}

/** Problems that stop a mode being used: states without models, missing subsystem modes, invalid requirements. */
export function modeIssues(tree: SystemNode, mode: DesignMode, runs: SavedRun[] = []): string[] {
  const label = mode.name.trim() || 'A mode';
  const issues = missionElements(tree).flatMap(element => {
    if (element.kind === 'design') {
      const choice = mode.modes[element.id];
      return choice && !(choice in UNIFORM_MODES) && !designModes(element.node, runs).some(entry => entry.id === choice)
        ? [`${label}: the mode chosen for ${element.name} is not in its pinned design.`] : [];
    }
    const issue = stateIssue(element, stateOf(mode, element.id, element));
    return issue ? [`${label}: ${issue}`] : [];
  });
  const visit = (node: EffectiveNode, design: SystemNode) => {
    const requirement = requirementOf(tree, mode, node.id), n = design.children?.length || 0;
    if (requirement && 'k' in requirement && design.kind === 'standby') issues.push(`${label}: ${node.name || 'A standby group'} is required as designed or not required.`);
    else if (requirement && 'k' in requirement && !(Number.isInteger(requirement.k) && requirement.k >= 1 && requirement.k <= n))
      issues.push(`${label}: ${node.name || 'A group'} needs K between 1 and ${n}.`);
    node.children?.forEach((child, i) => visit(child, design.children![i]));
  };
  const effective = effectiveTree(tree, mode);
  visit(effective, tree);
  issues.push(...mixedSpares(tree, mode).map(issue => `${label}: ${issue}`));
  const off = offElements(tree, mode);
  if (off.length && !canSucceed(effective, new Set(off.map(node => node.id))))
    issues.push(`${label}: the system cannot succeed while ${off.map(node => node.name || 'an element').join(', ')} ${off.length === 1 ? 'is' : 'are'} Off. Make the group or element that needs ${off.length === 1 ? 'it' : 'them'} Not required, or change the state.`);
  return [...new Set(issues)];
}

/**
 * Elements that are Off in a mode: parts and black-box subsystems set Off, and subsystem designs set
 * all off. An Off spare is still a spare; an Off active unit takes its standby group out.
 */
export const offElements = (tree: SystemNode, mode: DesignMode) =>
  missionElements(tree).filter(element => element.role !== 'spare' && (element.kind === 'design' ? mode.modes[element.id] === 'all:off' : stateOf(mode, element.id, element) === 'off')).map(element => element.node);
/** Whether the mode's requirements can be met with every element working except those that are Off. */
function canSucceed(node: EffectiveNode, off: Set<string>): boolean {
  if (node.required === false) return true;
  if (!isGroup(node)) return !off.has(node.id);
  if (node.kind === 'standby') return !!node.children?.length && !off.has(node.children[0].id);
  const children = node.children || [], working = children.filter(child => canSucceed(child, off)).length;
  return working >= (node.kind === 'series' ? children.length : node.kind === 'koon' ? node.k || 1 : Math.min(1, children.length));
}

/** The design with modes pruned to the blocks it still has. */
export function pruneModes(tree: SystemNode): SystemNode {
  if (!tree.modes?.length) return tree;
  // Requirements apply to groups and to elements directly in the system; nested elements follow their group.
  const nodes = new Set(walk(tree).filter(node => node.id === tree.id || isGroup(node) || tree.children?.some(child => child.id === node.id)).map(node => node.id));
  const elements = new Set(missionElements(tree).map(element => element.id));
  const keep = <V,>(record: Record<string, V> | undefined, ids: Set<string>) => Object.fromEntries(Object.entries(record || {}).filter(([id]) => ids.has(id)));
  return withModes(tree, modesOf(tree).map(mode => ({...mode, states: keep(mode.states, elements), requirements: keep(mode.requirements, nodes), modes: keep(mode.modes, elements)})));
}

type LegacyPhase = Phase & {states?: Record<string, ElementState>; modes?: Record<string, ModeChoice>};
const coupled = (value: object | undefined) => !!value && 'operating_states' in value;
function withoutCombinations(node: SystemNode): SystemNode {
  const {operating_states: _, ...rest} = node as SystemNode & {operating_states?: unknown};
  return rest.children ? {...rest, children: rest.children.map(withoutCombinations)} : rest;
}
/**
 * Brings an earlier draft up to date. Phases that set states become modes named after the phase
 * (phases with the same states share one), stored modes gain requirements, and coupled combinations,
 * which are no longer supported, are removed so groups fall back to their group type.
 * Returns undefined when nothing changes.
 */
export function upgradeDraft(tree: SystemNode, mission: Mission | undefined): {tree: SystemNode; mission?: Mission; removedCombinations: boolean} | undefined {
  const phases = (mission?.phases || []) as LegacyPhase[];
  const removedCombinations = walk(tree).some(coupled) || (tree.modes || []).some(mode => Object.values(mode.requirements || {}).some(coupled));
  const stale = removedCombinations || (tree.modes || []).some(mode => !mode.requirements) || phases.some(phase => !phase.mode);
  if (!stale) return;
  let next = withoutCombinations(tree);
  if (next.modes) next = {...next, modes: next.modes.map(mode => ({...mode, requirements: Object.fromEntries(Object.entries(mode.requirements || {}).filter(([, requirement]) => !coupled(requirement)))}))};
  const made = new Map<string, string>();
  const upgraded = phases.map(({states = {}, modes = {}, ...phase}) => {
    if (phase.mode) return phase;
    if (!Object.keys(states).length && !Object.keys(modes).length) return {...phase, mode: NOMINAL};
    const key = JSON.stringify([states, modes]);
    if (!made.has(key)) {
      const mode = {...newMode(phase.name || 'Mode'), states, modes: Object.fromEntries(Object.entries(modes).filter(([, choice]) => choice !== 'all:on'))};
      next = putMode(next, mode);
      made.set(key, mode.id);
    }
    return {...phase, mode: made.get(key)!};
  });
  return {tree: next, ...(mission ? {mission: {phases: upgraded}} : {}), removedCombinations};
}

/** The newest saved revision of each mission profile, by name. */
export function profileChoices(profiles: MissionProfile[]): MissionProfile[] {
  const latest = new Map<string, MissionProfile>();
  for (const profile of profiles) {
    if (profile.draft) continue;
    const current = latest.get(profile.id);
    if (!current || profile.revision > current.revision) latest.set(profile.id, profile);
  }
  return [...latest.values()].sort((a, b) => a.name.localeCompare(b.name));
}

/** A profile embedded by value: only what the calculation reads. */
export const embedProfile = (profile: MissionProfile): PhaseProfile =>
  structuredClone({id: profile.id, revision: profile.revision, name: profile.name, unit: profile.unit, channels: profile.channels, rows: profile.rows});

/** Whether a phase uses an older revision than the newest saved one of its profile. */
export function profileStale(phase: Phase, profiles: MissionProfile[]): MissionProfile | undefined {
  if (!phase.profile) return;
  const latest = profileChoices(profiles).find(profile => profile.id === phase.profile!.id);
  return latest && latest.revision > phase.profile.revision ? latest : undefined;
}

/** Problems that stop the mission being calculated for this design, in the order the user should fix them. */
export function missionIssues(mission: Mission, tree: SystemNode, unit: string, runs: SavedRun[] = []): string[] {
  const issues: string[] = [];
  if (!mission.phases.length) issues.push('The mission has no phases.');
  mission.phases.forEach((phase, i) => {
    const label = phase.name.trim() || `Phase ${i + 1}`;
    if (!phase.name.trim()) issues.push(`Phase ${i + 1} needs a name.`);
    if (!(phase.duration > 0)) issues.push(`${label}: enter a duration greater than zero.`);
    if (unitFactor(phase.unit, unit) === undefined) issues.push(`${label}: ${phase.unit} cannot be converted to the system's ${unit}.`);
    issues.push(...modeIssues(tree, findMode(tree, phase.mode || NOMINAL), runs));
  });
  return [...new Set(issues)];
}

/** The newest saved version of a library profile. */
export const latestProfile = (profiles: MissionProfile[], id: string) => profileChoices(profiles).find(profile => profile.id === id);
/** A mission as a calculation uses it: phases with their mode names resolved and profiles embedded. */
export function embedMission(mission: ProjectMission, profiles: MissionProfile[]): Mission {
  return {id: mission.id, version: mission.version, name: mission.name, phases: mission.phases.map(phase => {
    const profile = phase.profile_id ? latestProfile(profiles, phase.profile_id) : undefined;
    return {id: phase.id, name: phase.name, duration: phase.duration, unit: phase.unit, profile: profile ? embedProfile(profile) : null, mode: phaseMode(phase)};
  })};
}
/** Whether an embedded mission is older than its mission or one of its profiles. */
export function missionStale(embedded: Mission, missions: ProjectMission[], profiles: MissionProfile[]): boolean {
  const current = missions.find(mission => mission.id === embedded.id);
  return !!current && (current.version !== embedded.version || embedded.phases.some(phase => !!profileStale(phase, profiles)));
}

/** System Reliability results calculated for a mission, oldest first. */
export const missionRuns = (runs: SavedRun[], missionId: string) =>
  runs.filter(run => run.workspace === 'system' && (run.dependencies as {mission?: Mission} | undefined)?.mission?.id === missionId);
/** The newest result for each System, keyed by System ID. */
export function latestByOwner(runs: SavedRun[]): Map<string, SavedRun> {
  const latest = new Map<string, SavedRun>();
  for (const run of runs) if (!latest.has(run.owner.id) || latest.get(run.owner.id)!.created_at < run.created_at) latest.set(run.owner.id, run);
  return latest;
}
/** The mission version a result was calculated for. */
export const runMissionVersion = (run: SavedRun) => (run.dependencies as {mission?: Mission} | undefined)?.mission?.version;
/** Whether a result meets the mission's requirement: undefined when either is missing. */
export function meetsRequirement(run: SavedRun | undefined, mission: ProjectMission): boolean | undefined {
  const reliability = run?.result.reliability, required = mission.requirement?.reliability;
  return typeof reliability === 'number' && typeof required === 'number' ? reliability >= required : undefined;
}
