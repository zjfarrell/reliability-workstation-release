import {useState, type ReactNode} from 'react';
import {Plus, Trash2} from 'lucide-react';
import type {ProjectMission, SavedRun} from '../../services/project-api/store';
import {Badge, Banner, Field, IconButton, Select, Tabs, TextInput} from '../ui';
import {
  MAX_MODES, NOMINAL, STATE_LABELS, UNIFORM_MODES, designModes, duplicateModeNames, effectiveTree, missionElements, modeIssues, modeOptions, nameKey,
  namedModes, newMode, offElements, phasesUsing, putMode, removeMode, requirementLabel, requirementOf, setMode, setRequirement, setState, stateChoices,
  stateIssue, stateOf, type ElementState, type MissionElement, type NamedMode,
} from './mission';
import {isGroup, logicLabel, parentOf, walk, type DesignMode, type Requirement, type SystemNode} from './systemTree';

/** The design's modes and the one being edited on the diagram, Nominal by default. */
export function useDesignMode(tree: SystemNode, missions: ProjectMission[]) {
  const modes = namedModes(tree, missions);
  const [selected, select] = useState(NOMINAL);
  const mode = modes.find(entry => entry.id === selected) || modes.find(entry => nameKey(entry.name) === nameKey(selected.replace(/^named:/, ''))) || modes[0];
  return {modes, mode, select};
}
export type ModeEditing = ReturnType<typeof useDesignMode> & {commit: (tree: SystemNode) => void};

/** Saves a change to a mode. A mode a mission names but the design lacks is stored the first time it changes. */
function save(tree: SystemNode, {mode, select, commit}: ModeEditing, next: DesignMode) {
  if (!mode.virtual) return commit(putMode(tree, next));
  const {virtual: _, ...stored} = {...next, id: crypto.randomUUID(), name: mode.name} as NamedMode;
  commit(putMode(tree, stored)); select(stored.id);
}

const issueList = (issues: string[]) => <ul className="ms-issues">{issues.slice(0, 6).map(issue => <li key={issue}>{issue}</li>)}{issues.length > 6 && <li>and {issues.length - 6} more.</li>}</ul>;

/** Mode tabs above the diagram, with adding, renaming and removing, the phases using the mode and its issues. */
export function ModeBar({tree, editing, runs, missions}: {tree: SystemNode; editing: ModeEditing; runs: SavedRun[]; missions: ProjectMission[]}) {
  const {modes, mode, select, commit} = editing, nominal = mode.id === NOMINAL;
  const issues = [...modeIssues(tree, mode, runs), ...duplicateModeNames(tree).filter(name => nameKey(name) === nameKey(mode.name)).map(name => `${name}: another mode has this name. Phases find modes by name, so give each a distinct one.`)];
  const usedBy = phasesUsing(missions, mode.name).map(({mission, phase}) => `${mission.name} · ${phase.name}`);
  const add = () => {
    let n = modes.length, name = `Mode ${n}`;
    while (modes.some(entry => nameKey(entry.name) === nameKey(name))) name = `Mode ${++n}`;
    const created = {...newMode(name), states: {...mode.states}, modes: {...mode.modes}, requirements: nominal ? {} : structuredClone(mode.requirements)};
    commit(putMode(tree, created)); select(created.id);
  };
  return <div className="sd-modes">
    <div className="sd-modes-row">
      <Tabs size="sm" label="Modes" value={mode.id} onChange={select} items={modes.map(entry => ({id: entry.id, label: entry.name || 'Unnamed mode'}))}/>
      <IconButton label="Add mode" icon={<Plus size={14} aria-hidden/>} disabled={modes.length >= MAX_MODES} onClick={add}/>
      {!nominal && !mode.virtual && <>
        <TextInput aria-label="Mode name" maxLength={100} value={mode.name} onChange={event => save(tree, editing, {...mode, name: event.target.value})}/>
        <IconButton label={`Remove ${mode.name || 'mode'}`} icon={<Trash2 size={14} aria-hidden/>} onClick={() => {commit(removeMode(tree, mode.id)); select(NOMINAL);}}/>
      </>}
      <span className="sd-hint">{mode.virtual ? 'As Nominal until changed · ' : ''}{usedBy.length ? usedBy.join(', ') : nominal ? 'Without a mission' : 'No phase uses this mode'}</span>
    </div>
    {issues.length > 0 && <Banner tone="warning" title="This mode cannot be calculated yet.">{issueList(issues)}</Banner>}
  </div>;
}

/** The requirement choice shown for a block in a mode. */
type Choice = 'inherit' | 'design' | 'k' | 'none';
function choiceOf(mode: DesignMode, node: SystemNode): Choice {
  const own = mode.requirements[node.id];
  if (mode.id === NOMINAL) return own && 'required' in own && !own.required ? 'none' : 'design';
  if (!own) return 'inherit';
  return 'required' in own ? (own.required ? 'design' : 'none') : 'k';
}
/** The fewest working members a group needs as the mode currently sees it. */
const workingNeeded = (node: SystemNode) => node.kind === 'series' ? node.children?.length || 1 : node.kind === 'koon' ? node.k || 1 : 1;
const elementOf = (tree: SystemNode, id: string) => missionElements(tree).find(element => element.id === id);
const spareLabel = (state: ElementState) => 'Waits ' + (state === 'on' ? 'hot' : STATE_LABELS[state].toLowerCase());

/** The selected block's state (or subsystem mode) and requirement in the mode being edited. */
export function ModeControls({tree, node, editing, runs}: {tree: SystemNode; node: SystemNode; editing: ModeEditing; runs: SavedRun[]}) {
  const {mode} = editing, nominal = mode.id === NOMINAL, element = elementOf(tree, node.id), parent = parentOf(tree, node.id);
  const name = node.name || 'Block', update = (next: DesignMode) => save(tree, editing, next);
  const controls: ReactNode[] = [];
  if (element?.kind === 'design') {
    const value = mode.modes[element.id] || '', options = modeOptions(element.node, runs, mode.name), missing = !options.some(option => option.value === value);
    controls.push(<Field key="mode" label="Mode" inline><Select aria-label={`${element.name} in ${mode.name}: subsystem mode`} aria-invalid={missing} value={value}
      onChange={event => update(setMode(mode, element.id, event.target.value))} options={[...options, ...(missing ? [{value, label: 'Missing mode'}] : [])]}/></Field>);
  } else if (element) {
    const state = stateOf(mode, element.id, element), options = stateChoices(element);
    controls.push(<Field key="state" label={element.role === 'spare' ? 'Waits' : 'State'} inline><Select aria-label={`${element.name} in ${mode.name}: state`} aria-invalid={!!stateIssue(element, state)} value={state}
      onChange={event => update(setState(mode, element.id, event.target.value as ElementState, element))}
      options={[...options, ...(options.some(option => option.value === state) ? [] : [{value: state, label: 'Not valid here'}])]}/></Field>);
  }
  // A part or subsystem inside a group counts toward that group's rule.
  if (isGroup(node) || !parent || parent.id === tree.id) {
    const choice = choiceOf(mode, node), group = isGroup(node), n = node.children?.length || 0, root = node.id === tree.id;
    const nominalView = walk(effectiveTree(tree, editing.modes[0])).find(entry => entry.id === node.id);
    const options: {value: Choice; label: string}[] = [
      ...(nominal ? [] : [{value: 'inherit' as const, label: `As in Nominal · ${requirementLabel(nominalView!)}`}]),
      {value: 'design', label: group ? `As designed · ${logicLabel(node)}` : 'Required'},
      ...(group && !nominal && node.kind !== 'standby' ? [{value: 'k' as const, label: 'At least K working'}] : []),
      ...(root ? [] : [{value: 'none' as const, label: 'Not required'}]),
    ];
    const own = requirementOf(tree, mode, node.id);
    const choose = (next: Choice) => {
      const requirement: Requirement | undefined = next === 'none' ? {required: false} : next === 'k' ? {k: workingNeeded(walk(effectiveTree(tree, mode)).find(entry => entry.id === node.id)!)}
        : next === 'design' && !nominal ? {required: true} : undefined;
      update(setRequirement(mode, node.id, requirement));
    };
    controls.push(<Field key="requirement" label="Requirement" inline><Select aria-label={`${name} requirement in ${mode.name}`} value={choice} onChange={event => choose(event.target.value as Choice)} options={options}/></Field>);
    if (choice === 'k' && own && 'k' in own) controls.push(<Field key="k" label={`K of ${n}`} inline><TextInput aria-label={`${name} K in ${mode.name}`} type="number" min={1} max={n} step={1}
      value={Number.isFinite(own.k) ? own.k : ''} onChange={event => update(setRequirement(mode, node.id, {k: event.target.value === '' ? NaN : Number(event.target.value)}))}/></Field>);
  }
  if (!controls.length) return null;
  return <><span className="sd-divider"/><span className="sd-count">In {mode.name || 'this mode'}</span>{controls}</>;
}

/**
 * How the mode being edited shows on each block: its state or subsystem mode when not the default, its
 * requirement when the mode sets one, and whether it is dimmed (not required, or Off).
 */
export function modeView(tree: SystemNode, mode: NamedMode, runs: SavedRun[]) {
  const elements = new Map<string, MissionElement>(missionElements(tree).map(element => [element.id, element]));
  const view = new Map(walk(effectiveTree(tree, mode)).map(node => [node.id, node]));
  const off = new Set(offElements(tree, mode).map(node => node.id));
  const dropped = new Set<string>();
  const visit = (node: SystemNode, out: boolean) => {
    const gone = out || view.get(node.id)?.required === false || off.has(node.id);
    // Only the outermost dropped block is dimmed; opacity carries to what it holds.
    if (gone && !out) dropped.add(node.id);
    node.children?.forEach(child => visit(child, gone));
  };
  visit(tree, false);
  return (node: SystemNode): {dim: boolean; tags: ReactNode} => {
    const element = elements.get(node.id), tags: ReactNode[] = [];
    if (element?.kind === 'design') {
      const choice = mode.modes[node.id];
      if (choice) tags.push(<Badge key="m" tone="info">{UNIFORM_MODES[choice] || designModes(node, runs).find(entry => entry.id === choice)?.name || 'Missing mode'}</Badge>);
    } else if (element) {
      const state = stateOf(mode, node.id, element), issue = stateIssue(element, state);
      const label = element.role === 'spare' ? spareLabel(state) : element.role === 'deployment' ? (state === 'deployed' ? 'Deployed' : '') : state === 'on' ? '' : STATE_LABELS[state];
      if (issue) tags.push(<span key="s" title={issue}><Badge tone="danger">{label || STATE_LABELS[state]}</Badge></span>);
      else if (label) tags.push(<Badge key="s" tone={state === 'off' ? 'neutral' : 'info'}>{label}</Badge>);
    }
    if (mode.requirements[node.id] && view.get(node.id)) tags.push(<Badge key="r" tone="warning">{requirementLabel(view.get(node.id)!)}</Badge>);
    return {dim: dropped.has(node.id), tags: tags.length ? <span className="sd-mode-tags">{tags}</span> : null};
  };
}
