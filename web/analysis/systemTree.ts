/**
 * Pure edits to a system reliability block diagram. Groups stay exactly as the user made them, so a
 * group can be created empty and filled afterwards; Ungroup and Remove are explicit. The only
 * automatic adjustment keeps K within 1..N. The root keeps its identity and is never removed.
 */
/** A pinned saved result. Part models and system-level models name a fit; a pinned design does not. */
export type SystemRef = {run_id: string; model?: string};
export type SubsystemSource = 'design' | 'model';
/** A pinned warm or cold state model: an estimate on the operating rate, or a fit to data taken in that state. */
export type StateModel = {estimate: number; basis: string} | {reference: SystemRef & {model: string}};
export type StateModels = Partial<Record<'warm' | 'cold' | 'off', StateModel>>;
/**
 * A Part's change to one library profile: each column scaled then offset, or another profile run in its
 * place. A saved design holds the replacement embedded as it was calculated.
 */
export type NodeProfile = {profile_id: string; adjust?: Record<string, {scale: number; offset: number}>; replace?: string | {id: string; revision: number; name: string}};
/**
 * A block's requirement in a mode: at least K members working, or not required. `{required: true}` is
 * the block as designed, overriding a requirement the mode would inherit from Nominal.
 */
export type Requirement = {k: number} | {required: boolean};
/**
 * How a design operates: each element's state, each block's requirement and each subsystem's mode.
 * Mission phases choose one; Nominal (ID "nominal") always exists and is used without phases.
 */
export type DesignMode = {id: string; name: string; states: Record<string, 'on' | 'warm' | 'cold' | 'off' | 'undeployed' | 'deployed'>; requirements: Record<string, Requirement>; modes: Record<string, string>};
/**
 * A probability of success on demand: a stated value with its basis, or a pass/fail test whose exact
 * one-sided lower confidence bound the calculation uses.
 */
export type DemandSource = {kind: 'specified'; value: number; basis: string} | {kind: 'test'; trials: number; failures: number; confidence: number};
export type SystemNode = {id: string; kind: string; name?: string; k?: number; part_id?: string; system_id?: string; source?: SubsystemSource; reference?: SystemRef; state_models?: StateModels; profiles?: NodeProfile[]; modes?: DesignMode[]; children?: SystemNode[];
  /** A standby group's switch: its probability of success at each switchover. */
  switch?: DemandSource;
  /** A one-shot item that is stored until it deploys, with its probability of deploying. */
  deployment?: {demand: DemandSource};
  /** Only in a mode's view of the design: a block that mode does not require, or an element that is Off. */
  required?: boolean; off?: boolean};
export type GroupKind = 'series' | 'parallel' | 'koon' | 'standby';
export type PartInfo = {id: string; name: string; model?: Record<string, unknown> | null; state_models?: StateModels; profiles?: NodeProfile[]};

const newId = () => crypto.randomUUID();
/** Series, parallel, K-of-N and standby groups. Parts and subsystem blocks are single blocks. */
export const isGroup = (node: SystemNode) => ['series', 'parallel', 'koon', 'standby'].includes(node.kind);
/** Standby groups hold one active unit and up to three spares. */
export const MAX_STANDBY = 4;
export const emptySystem = (): SystemNode => ({id: newId(), kind: 'series', name: 'System', children: []});

/** Nodes in the server's order: each node, then its children. */
export function walk(node: SystemNode): SystemNode[] {
  return [node, ...(node.children || []).flatMap(walk)];
}
export const findNode = (tree: SystemNode, id: string) => walk(tree).find(node => node.id === id);
export function parentOf(tree: SystemNode, id: string): SystemNode | undefined {
  return walk(tree).find(node => node.children?.some(child => child.id === id));
}
const contains = (node: SystemNode, id: string) => walk(node).some(entry => entry.id === id);

/** A part block that pins the part's selected model, its warm, cold and off state models and its profile changes, when it has them. */
export function partNode(part: PartInfo): SystemNode {
  const model = part.model as {run_id?: unknown; model?: unknown} | null | undefined;
  const states = part.state_models;
  return {id: newId(), kind: 'part', part_id: part.id, name: part.name,
    ...(model?.run_id && model?.model ? {reference: {run_id: String(model.run_id), model: String(model.model)}} : {}),
    ...(states && Object.keys(states).length ? {state_models: structuredClone(states)} : {}),
    ...(part.profiles?.length ? {profiles: structuredClone(part.profiles)} : {})};
}
/** A block's profile changes as its Part states them: an embedded replacement counts as its profile's ID. */
const profileKey = (profiles: NodeProfile[] | undefined) =>
  JSON.stringify((profiles || []).map(entry => typeof entry.replace === 'object' ? {...entry, replace: entry.replace.id} : entry));
/** Whether a block's pinned profile changes differ from its Part's current ones. */
export const profilesDiffer = (node: SystemNode, part: PartInfo | undefined) => profileKey(node.profiles) !== profileKey(part?.profiles);
const STATE_NAMES = {warm: 'Warm', cold: 'Cold', off: 'Off'} as const;
/** One line per pinned state model, e.g. "Warm: estimate × 0.5". */
export function stateModelLabels(models: StateModels | undefined): string[] {
  return (['warm', 'cold', 'off'] as const).map(state => {
    const model = models?.[state];
    return STATE_NAMES[state] + ': ' + (!model ? 'not set' : 'estimate' in model ? `estimate × ${model.estimate}` : `fit · ${model.reference.model}`);
  });
}
/** Whether a block's pinned state models differ from its Part's current ones. */
export const stateModelsDiffer = (node: SystemNode, part: PartInfo | undefined) =>
  JSON.stringify(node.state_models || {}) !== JSON.stringify(part?.state_models || {});
const copy = (node: SystemNode): SystemNode => {
  const children = node.children?.map(copy);
  return {...structuredClone(node), id: newId(), children};
};

function map(tree: SystemNode, visit: (node: SystemNode) => SystemNode): SystemNode {
  const next = visit(tree);
  return next.children ? {...next, children: next.children.map(child => map(child, visit))} : next;
}

/** Keeps K within 1..N for every K-of-N group. */
export function normalize(tree: SystemNode): SystemNode {
  if (!isGroup(tree)) return tree;
  const children = (tree.children || []).map(normalize);
  const node = {...tree, children};
  if (node.kind === 'koon') node.k = Math.min(Math.max(1, Math.round(node.k || 1)), Math.max(1, children.length));
  return node;
}

export const groupNames: Record<GroupKind, string> = {series: 'Series group', parallel: 'Parallel group', koon: 'K of N group', standby: 'Standby group'};
/** A new, empty group of the given kind. */
export function groupNode(kind: GroupKind): SystemNode {
  return {id: newId(), kind, name: groupNames[kind], k: kind === 'koon' ? 2 : 1, children: []};
}

/** Siblings that can be grouped together: two or more members of the same group, in diagram order. */
export function groupableSiblings(tree: SystemNode, ids: string[]): SystemNode[] | undefined {
  const parents = new Set(ids.map(id => parentOf(tree, id)?.id));
  if (ids.length < 2 || parents.size !== 1 || parents.has(undefined)) return;
  const parent = parentOf(tree, ids[0])!;
  return parent.children!.filter(child => ids.includes(child.id));
}

/** Replaces the given siblings with a new group containing them, at the position of the first. */
export function groupSiblings(tree: SystemNode, ids: string[], kind: GroupKind): {tree: SystemNode; groupId?: string} {
  const members = groupableSiblings(tree, ids);
  if (!members) return {tree};
  const parent = parentOf(tree, members[0].id)!;
  const group = {...groupNode(kind), children: members, k: kind === 'koon' ? Math.max(1, members.length - 1) : 1};
  const next = map(tree, entry => {
    if (entry.id !== parent.id) return entry;
    const first = entry.children!.findIndex(child => ids.includes(child.id));
    const rest = entry.children!.filter(child => !ids.includes(child.id));
    rest.splice(first, 0, group);
    return {...entry, children: rest};
  });
  return {tree: normalize(next), groupId: group.id};
}

export function updateNode(tree: SystemNode, id: string, patch: Partial<SystemNode>): SystemNode {
  return normalize(map(tree, node => node.id === id ? {...node, ...patch} : node));
}

export function insertNode(tree: SystemNode, groupId: string, index: number, node: SystemNode): SystemNode {
  return normalize(map(tree, entry => {
    if (entry.id !== groupId || !isGroup(entry)) return entry;
    const children = [...(entry.children || [])];
    children.splice(Math.max(0, Math.min(index, children.length)), 0, node);
    return {...entry, children};
  }));
}

export function removeNode(tree: SystemNode, id: string): SystemNode {
  if (tree.id === id) return tree;
  return normalize(map(tree, node => node.children ? {...node, children: node.children.filter(child => child.id !== id)} : node));
}

/** Moves a node to a position in a group. Moving a group into itself is ignored. */
export function moveNode(tree: SystemNode, id: string, groupId: string, index: number): SystemNode {
  const node = findNode(tree, id), source = parentOf(tree, id);
  if (!node || !source || contains(node, groupId)) return tree;
  const from = source.children!.findIndex(child => child.id === id);
  const target = source.id === groupId && from < index ? index - 1 : index;
  const without = map(tree, entry => entry.id === source.id ? {...entry, children: entry.children!.filter(child => child.id !== id)} : entry);
  return insertNode(without, groupId, target, node);
}

/**
 * Puts `node` in parallel with `targetId`. If the target is already a member of a parallel or K-of-N
 * group, the node joins that group; otherwise the target is replaced by a new parallel group.
 */
export function addRedundancy(tree: SystemNode, targetId: string, node: SystemNode): SystemNode {
  const target = findNode(tree, targetId), parent = parentOf(tree, targetId);
  if (!target) return tree;
  if (parent && parent.kind !== 'series') {
    const index = parent.children!.findIndex(child => child.id === targetId);
    return insertNode(tree, parent.id, index + 1, node);
  }
  if (!parent) return insertNode(tree, tree.id, (tree.children || []).length, node);
  // Replace the target within its parent's list, so the walk does not revisit it inside the new group.
  const group: SystemNode = {id: newId(), kind: 'parallel', name: 'Redundancy group', children: [target, node]};
  return normalize(map(tree, entry => entry.id === parent.id ? {...entry, children: entry.children!.map(child => child.id === targetId ? group : child)} : entry));
}

/** Adds a copy of a block (with new ids) directly after it. */
export function duplicateNode(tree: SystemNode, id: string): SystemNode {
  const node = findNode(tree, id), parent = parentOf(tree, id);
  if (!node || !parent) return tree;
  return insertNode(tree, parent.id, parent.children!.findIndex(child => child.id === id) + 1, copy(node));
}

/** Changes a group's success logic. */
export function setLogic(tree: SystemNode, id: string, kind: GroupKind, k?: number): SystemNode {
  return updateNode(tree, id, {kind, ...(kind === 'koon' ? {k: k ?? 1} : {k: 1}), ...(kind === 'standby' ? {} : {switch: undefined})});
}
/** Clears one element's state in every mode, e.g. when it becomes or stops being a deployment item. */
export function clearStates(tree: SystemNode, id: string): SystemNode {
  if (!tree.modes?.some(mode => id in mode.states)) return tree;
  return {...tree, modes: tree.modes.map(mode => {const {[id]: _, ...states} = mode.states; return {...mode, states};})};
}

/** Replaces a group with its members, in place. The root cannot be ungrouped. */
export function ungroup(tree: SystemNode, id: string): SystemNode {
  const parent = parentOf(tree, id), node = findNode(tree, id);
  if (!parent || !node || !isGroup(node)) return tree;
  return normalize(map(tree, entry => entry.id === parent.id ? {...entry, children: entry.children!.flatMap(child => child.id === id ? child.children || [] : [child])} : entry));
}

/** Moves a node one place earlier or later among its siblings. */
export function shiftNode(tree: SystemNode, id: string, delta: -1 | 1): SystemNode {
  const parent = parentOf(tree, id);
  if (!parent) return tree;
  const index = parent.children!.findIndex(child => child.id === id), next = index + delta;
  if (next < 0 || next >= parent.children!.length) return tree;
  return map(tree, entry => {
    if (entry.id !== parent.id) return entry;
    const children = [...entry.children!];
    [children[index], children[next]] = [children[next], children[index]];
    return {...entry, children};
  });
}

export function logicLabel(node: SystemNode) {
  const n = node.children?.length || 0;
  if (node.kind === 'standby') return `1 active + ${Math.max(0, n - 1)} spare${n === 2 ? '' : 's'}`;
  return node.kind === 'parallel' ? `Any 1 of ${n}` : node.kind === 'koon' ? `${node.k || 1} of ${n} required` : 'All required';
}

/** Why a standby group cannot be calculated yet, if it cannot. */
export function standbyIssue(node: SystemNode): string | undefined {
  const members = node.children || [], name = node.name || 'A standby group';
  if (members.length < 2 || members.length > MAX_STANDBY) return `${name}: use one active unit and 1 to 3 spares.`;
  if (members.some(member => member.kind !== 'part' && !(member.kind === 'subsystem' && member.source === 'model')))
    return `${name}: members must be parts or subsystems used as models.`;
  if (!node.switch) return `${name}: enter the switch's probability of success.`;
  return demandIssue(node.switch, name + ' switch');
}
/** Why a demand reliability is incomplete, if it is. */
export function demandIssue(source: DemandSource, label: string): string | undefined {
  if (source.kind === 'specified') return source.value > 0 && source.value <= 1 ? undefined : `${label}: enter a probability above 0 and at most 1.`;
  if (!(Number.isInteger(source.trials) && source.trials >= 1)) return `${label}: enter the number of trials.`;
  if (!(Number.isInteger(source.failures) && source.failures >= 0 && source.failures < source.trials)) return `${label}: enter fewer failures than trials.`;
  if (!(source.confidence >= 50 && source.confidence < 100)) return `${label}: choose a confidence of at least 50% and below 100%.`;
}
/** A demand reliability in words, e.g. "0.99 stated" or "22 of 22 passed · 90% lower bound". */
export const demandLabel = (source: DemandSource) => source.kind === 'specified' ? `${source.value} stated`
  : `${source.trials - source.failures} of ${source.trials} passed · ${source.confidence}% lower bound`;

/** Puts one block inside a new group of the given kind, in its place. The root cannot be wrapped. */
export function wrapInGroup(tree: SystemNode, id: string, kind: GroupKind): {tree: SystemNode; groupId?: string} {
  const parent = parentOf(tree, id), node = findNode(tree, id);
  if (!parent || !node) return {tree};
  const group = {...groupNode(kind), children: [node], k: 1};
  return {tree: normalize(map(tree, entry => entry.id === parent.id ? {...entry, children: entry.children!.map(child => child.id === id ? group : child)} : entry)), groupId: group.id};
}

/**
 * Puts `node` in series with `targetId`, before or after it. In a series group the node is inserted
 * beside the target. Inside a parallel or K-of-N group the target's branch becomes a series: an existing
 * series group gains the node at its start or end, and a single block is wrapped in a new series group.
 */
export function addInSeries(tree: SystemNode, targetId: string, node: SystemNode, position: 'before' | 'after' = 'after'): SystemNode {
  const target = findNode(tree, targetId), parent = parentOf(tree, targetId);
  if (!target) return tree;
  if (!parent) return insertNode(tree, tree.id, position === 'before' ? 0 : (tree.children || []).length, node);
  if (parent.kind === 'series') {
    const index = parent.children!.findIndex(child => child.id === targetId);
    return insertNode(tree, parent.id, position === 'before' ? index : index + 1, node);
  }
  if (target.kind === 'series') return insertNode(tree, target.id, position === 'before' ? 0 : (target.children || []).length, node);
  const branch: SystemNode = {id: newId(), kind: 'series', name: 'Series group', k: 1, children: position === 'before' ? [node, target] : [target, node]};
  return normalize(map(tree, entry => entry.id === parent.id ? {...entry, children: entry.children!.map(child => child.id === targetId ? branch : child)} : entry));
}

