/**
 * Subsystem blocks against saved results: which design or fit a block pins, whether a newer one
 * exists, and which Systems may be placed without making a System contain itself.
 */
import type {Project, SavedRun} from '../../services/project-api/store';
import {emptySystem, walk, type SystemNode, type SystemRef} from './systemTree';
import type {Mission} from './mission';

/** A saved fit that can be pinned as a model: a Part's model or a System-level model. */
export type ModelSource = {run_id: string; model: string; kind: string; owner_id: string; name: string};
type SystemItem = Project['systems'][number];
/** A node of a saved, resolved design. Inserted subsystems carry their source in `subsystem`. */
type SavedNode = {kind: string; children?: SavedNode[]; subsystem?: {system_id: string}};

const savedTree = (run: SavedRun) => (run.settings as unknown as {tree?: SavedNode}).tree;
const savedNodes = (node: SavedNode): SavedNode[] => [node, ...(node.children || []).flatMap(savedNodes)];

/** Saved System Reliability designs of a System, newest first. */
export function designRuns(runs: SavedRun[], systemId: string): SavedRun[] {
  return runs.filter(run => run.owner.id === systemId && run.workspace === 'system' && savedTree(run))
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
}
export const latestDesignRun = (runs: SavedRun[], systemId: string): SavedRun | undefined => designRuns(runs, systemId)[0];

/**
 * Where a new design or allocation of a System starts: a copy of its latest saved design's diagram
 * (with its modes and phases for a design; structure only for an allocation), or an empty diagram.
 */
export function startingDesign(runs: SavedRun[], systemId: string, allocation = false): {tree: SystemNode; mission?: Mission} {
  const saved = latestDesignRun(runs, systemId)?.dependencies as {tree?: SystemNode; mission?: Mission} | undefined;
  if (!saved?.tree) return {tree: emptySystem()};
  const tree = structuredClone(saved.tree);
  if (allocation) {delete tree.modes; return {tree};}
  return {tree, ...(saved.mission ? {mission: structuredClone(saved.mission)} : {})};
}

/** Whether a saved design contains `systemId` anywhere in its inserted subsystems. */
export function designContains(run: SavedRun, systemId: string): boolean {
  const tree = savedTree(run);
  return !!tree && savedNodes(tree).some(node => node.subsystem?.system_id === systemId);
}

/**
 * Why `system` cannot be placed in `ownerId`'s design, if it cannot: it is the same System, or its
 * newest design already contains `ownerId`. Black-box models have no contents, but placing a System
 * inside itself is refused either way.
 */
export function placementIssue(system: SystemItem, ownerId: string, runs: SavedRun[]): string | undefined {
  if (system.id === ownerId) return 'This is the System being designed.';
  const latest = latestDesignRun(runs, system.id);
  if (latest && designContains(latest, ownerId)) return 'Its saved design already contains this System.';
}

/** A new block for a System: its newest usable design, else its newest system-level model, else unpinned. */
export function subsystemNode(system: SystemItem, runs: SavedRun[], sources: ModelSource[], ownerId: string): SystemNode {
  const design = designRuns(runs, system.id).find(run => !designContains(run, ownerId));
  const model = sources.find(source => source.owner_id === system.id);
  const pin: Partial<SystemNode> = design ? {source: 'design', reference: {run_id: design.id}}
    : model ? {source: 'model', reference: {run_id: model.run_id, model: model.model}} : {source: 'design'};
  return {id: crypto.randomUUID(), kind: 'subsystem', system_id: system.id, name: system.name, ...pin};
}

/** `label` names the pinned source in full; `brief` fits on a diagram block. */
export type PinStatus = {run?: SavedRun; latest?: SavedRun; stale: boolean; label: string; brief: string};
const day = (run: SavedRun) => new Date(run.created_at).toLocaleDateString();

/** The newest saved result of the same kind as the pin: the System's newest design, or a refit of the same analysis. */
function newestFor(node: SystemNode, run: SavedRun | undefined, runs: SavedRun[], ownerId?: string): SavedRun | undefined {
  if (node.source === 'model') {
    if (!run) return;
    const model = node.reference?.model || '';
    return runs.filter(other => other.owner.id === node.system_id && other.analysis_id === run.analysis_id && other.result.fits?.[model])
      .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  }
  return designRuns(runs, node.system_id || '').find(other => !ownerId || !designContains(other, ownerId));
}

/** What a subsystem block pins, and whether a newer saved source of the same kind exists. */
export function pinStatus(node: SystemNode, runs: SavedRun[], ownerId?: string): PinStatus {
  const run = node.reference ? runs.find(entry => entry.id === node.reference!.run_id) : undefined;
  const latest = newestFor(node, run, runs, ownerId);
  const stale = !!run && !!latest && latest.id !== run.id;
  const label = !node.reference ? 'Not pinned'
    : !run ? 'Pinned result unavailable'
    : node.source === 'model' ? `System-level model · ${node.reference.model} · saved ${day(run)}`
    : `Design · ${run.analysis_name || 'System reliability'} · saved ${day(run)}`;
  const brief = !node.reference || !run ? label : node.source === 'model' ? `Model · ${node.reference.model} · ${day(run)}` : `Design · ${day(run)}`;
  return {run, latest, stale, label, brief};
}

/** The reference that moves a stale block to its newest saved source, or undefined when none is newer. */
export function latestReference(node: SystemNode, runs: SavedRun[], ownerId?: string): SystemRef | undefined {
  const status = pinStatus(node, runs, ownerId);
  if (!status.stale || !status.latest) return;
  return node.source === 'model' ? {run_id: status.latest.id, model: node.reference!.model} : {run_id: status.latest.id};
}

/** Subsystem blocks in an editable design that pin an older source than the newest available. */
export const stalePins = (tree: SystemNode, runs: SavedRun[], ownerId?: string) =>
  walk(tree).filter(node => node.kind === 'subsystem' && pinStatus(node, runs, ownerId).stale);

/** Moves every stale subsystem block to its newest saved source. */
export function updateAllPins(tree: SystemNode, runs: SavedRun[], ownerId?: string): SystemNode {
  const visit = (node: SystemNode): SystemNode => {
    const reference = node.kind === 'subsystem' ? latestReference(node, runs, ownerId) : undefined;
    const next = reference ? {...node, reference} : node;
    return next.children ? {...next, children: next.children.map(visit)} : next;
  };
  return visit(tree);
}

/** The path of Systems the user opened to reach this design, from the URL's `trail` parameter. */
export function readTrail(search = window.location.search): string[] {
  return (new URLSearchParams(search).get('trail') || '').split(',').filter(Boolean).slice(0, 24);
}
