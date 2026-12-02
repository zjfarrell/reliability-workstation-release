import {useState, type DragEvent, type KeyboardEvent, type MouseEvent, type ReactNode} from 'react';
import {ArrowLeft, ArrowRight, Copy, ExternalLink, GitFork, Layers, Minus, Plus, Redo2, RefreshCw, Search, Trash2, Undo2} from 'lucide-react';
import type {Project, SavedRun} from '../../services/project-api/store';
import {designContains, designRuns, latestDesignRun, latestReference, pinStatus, placementIssue, subsystemNode, type ModelSource} from './subsystems';
import {Badge, Button, Checkbox, Field, IconButton, Select, TextInput} from '../ui';
import './designer.css';
import {profileChoices} from './mission';
import {profileChangeLabel} from './partProfiles';
import DemandEditor from './DemandEditor';
import {ModeBar, ModeControls, modeView, useDesignMode} from './DesignModes';
import {addInSeries, addRedundancy, clearStates, demandIssue, demandLabel, MAX_STANDBY, standbyIssue, duplicateNode, findNode, groupNames, groupNode, groupSiblings, groupableSiblings, insertNode, isGroup, logicLabel, moveNode, parentOf, partNode, removeNode, setLogic, shiftNode, profilesDiffer, stateModelLabels, stateModelsDiffer, ungroup, updateNode, walk, wrapInGroup, type GroupKind, type SystemNode} from './systemTree';

export type {ModelSource};
type Payload = {part?: string; node?: string; group?: GroupKind; system?: string};
/** Where a new or moved block goes: a position in a group, in series beside a block, or onto a block. */
type Target = {kind: 'insert'; group: string; index: number} | {kind: 'series'; target: string; position: 'before' | 'after'} | {kind: 'onto'; target: string};
const PART = 'application/x-rw-part', NODE = 'application/x-rw-node', GROUP = 'application/x-rw-group', SUBSYSTEM = 'application/x-rw-subsystem';
const groupKinds: {kind: GroupKind; hint: string}[] = [
  {kind: 'series', hint: 'All members required'},
  {kind: 'parallel', hint: 'Any one member succeeds'},
  {kind: 'koon', hint: 'K of N members required'},
  {kind: 'standby', hint: 'One active, spares switched in'},
];

function payload(event: DragEvent): Payload {
  return {part: event.dataTransfer.getData(PART) || undefined, node: event.dataTransfer.getData(NODE) || undefined, group: (event.dataTransfer.getData(GROUP) || undefined) as GroupKind | undefined, system: event.dataTransfer.getData(SUBSYSTEM) || undefined};
}
const carriesBlock = (event: DragEvent) => [PART, NODE, GROUP, SUBSYSTEM].some(type => event.dataTransfer.types.includes(type));
/** An armed palette item is a part id, "group:<kind>" or "system:<id>". */
const armedGroup = (armed: string) => armed.startsWith('group:') ? armed.slice(6) as GroupKind : undefined;
const armedSystem = (armed: string) => armed.startsWith('system:') ? armed.slice(7) : undefined;
const armedPart = (armed: string) => armed && !armedGroup(armed) && !armedSystem(armed) ? armed : undefined;
const additive = (event: MouseEvent | KeyboardEvent) => event.shiftKey || event.metaKey || event.ctrlKey;
/**
 * Props for a draggable element that acts as a button. Native <button>s cannot be dragged in Firefox
 * or Safari, so draggable items are elements with the button role and keyboard activation.
 */
function pressable(activate: (event: MouseEvent | KeyboardEvent) => void) {
  return {
    role: 'button', tabIndex: 0, draggable: true,
    onClick: (event: MouseEvent) => {event.stopPropagation(); activate(event);},
    onKeyDown: (event: KeyboardEvent) => {if (event.key === 'Enter' || event.key === ' ') {event.preventDefault(); event.stopPropagation(); activate(event);}},
  };
}

/**
 * Edits a reliability block diagram directly.
 * - A "+" on a line adds in series; the fork "+" under a parallel or K-of-N group adds a branch.
 * - Dropping a part on a block puts it in parallel with that block; dropping a group on a block puts
 *   the block inside the new group. Dropping on a group's background adds to the end of that group.
 * - Drag from the palette, or click an item and then click where it goes.
 * - Shift- or Cmd-click several side-by-side blocks to group them. Every edit is undoable.
 */
export default function SystemDesigner({tree, onChange, project, runs, ownerId, sources, allocation, selected, onSelect, onOpenSubsystem, values}: {
  tree: SystemNode; onChange: (tree: SystemNode) => void; project: Project; runs: SavedRun[]; ownerId: string; sources: ModelSource[]; allocation: boolean;
  selected: string; onSelect: (id: string) => void; onOpenSubsystem: (node: SystemNode) => void; values?: Record<string, number>;
}) {
  const [past, setPast] = useState<SystemNode[]>([]), [future, setFuture] = useState<SystemNode[]>([]);
  const [armed, setArmed] = useState(''), [query, setQuery] = useState(''), [zoom, setZoom] = useState(1), [dragging, setDragging] = useState(false);
  const [multi, setMulti] = useState<string[]>([]);
  const parts = project.parts.filter(part => !part.archived);
  const systems = project.systems.filter(system => !system.archived && system.id !== ownerId);
  const systemOf = (id?: string) => project.systems.find(system => system.id === id);
  const armedName = armedGroup(armed) ? groupNames[armedGroup(armed)!].toLowerCase() : armedSystem(armed) ? systemOf(armedSystem(armed))?.name || 'subsystem' : parts.find(part => part.id === armed)?.name || 'part';
  const nameOf = (node: SystemNode) => node.name || project.parts.find(part => part.id === node.part_id)?.name || systemOf(node.system_id)?.name || (isGroup(node) ? 'group' : 'part');
  const live = !!armed || dragging;

  function commit(next: SystemNode) {
    if (next === tree) return;
    setPast(list => [...list.slice(-49), tree]); setFuture([]); onChange(next);
  }
  const designMode = useDesignMode(tree, project.missions || []), editing = {...designMode, commit};
  /** Each block's state and requirement in the mode being edited; allocations have no modes. */
  const inMode = allocation ? () => ({dim: false, tags: null}) : modeView(tree, designMode.mode, runs);
  const undo = () => {const previous = past.at(-1); if (!previous) return; setPast(past.slice(0, -1)); setFuture([tree, ...future]); onChange(previous);};
  const redo = () => {const next = future[0]; if (!next) return; setFuture(future.slice(1)); setPast([...past, tree]); onChange(next);};
  const select = (id: string) => {setMulti([]); onSelect(id);};
  /** Plain click selects one; Shift/Cmd/Ctrl-click adds to or removes from a multi-selection. */
  function choose(id: string, event: MouseEvent | KeyboardEvent) {
    if (!additive(event)) return select(id);
    const base = multi.length ? multi : selected && selected !== tree.id ? [selected] : [];
    const next = base.includes(id) ? base.filter(entry => entry !== id) : [...base, id];
    setMulti(next.length > 1 ? next : []);
    onSelect(next.at(-1) || '');
  }

  /** Places the dropped or armed item at a target. Existing blocks move; palette items create new blocks. */
  function place(target: Target, drop?: Payload) {
    setArmed(''); setDragging(false);
    const kind = drop ? drop.group : armedGroup(armed);
    const part = drop ? drop.part : armedPart(armed);
    const system = systemOf(drop ? drop.system : armedSystem(armed));
    if (drop?.node) {
      const node = findNode(tree, drop.node);
      const targetId = target.kind === 'insert' ? target.group : target.target;
      if (!node || node.id === tree.id || walk(node).some(entry => entry.id === targetId)) return;
      if (target.kind === 'insert') return commit(moveNode(tree, node.id, target.group, target.index));
      const without = removeNode(tree, node.id);
      return commit(target.kind === 'series' ? addInSeries(without, target.target, node, target.position) : addRedundancy(without, target.target, node));
    }
    if (target.kind === 'onto' && kind) {const result = wrapInGroup(tree, target.target, kind); commit(result.tree); if (result.groupId) select(result.groupId); return;}
    if (system && placementIssue(system, ownerId, runs)) return;
    const node = kind ? groupNode(kind) : system ? subsystemNode(system, runs, sources, ownerId) : part ? partNode(project.parts.find(entry => entry.id === part)!) : undefined;
    if (!node) return;
    commit(target.kind === 'insert' ? insertNode(tree, target.group, target.index, node) : target.kind === 'series' ? addInSeries(tree, target.target, node, target.position) : addRedundancy(tree, target.target, node));
    select(node.id);
  }
  const dropProps = (target: Target, highlight = 'sd-over') => ({
    onDragOver: (event: DragEvent) => {if (carriesBlock(event)) {event.preventDefault(); event.stopPropagation(); event.currentTarget.classList.add(highlight);}},
    onDragLeave: (event: DragEvent) => {if (!event.currentTarget.contains(event.relatedTarget as Node)) event.currentTarget.classList.remove(highlight);},
    onDrop: (event: DragEvent) => {event.preventDefault(); event.stopPropagation(); event.currentTarget.classList.remove(highlight); place(target, payload(event));},
  });
  const isSelected = (id: string) => multi.length ? multi.includes(id) : selected === id;

  function slot(key: string, target: Target, label: string, armedLabel: string, branch = false) {
    const text = armed ? armedLabel : label;
    return <button key={key} type="button" className={'sd-slot' + (branch ? ' sd-slot-branch' : '') + (live ? ' sd-slot-live' : '')} aria-label={text} title={text}
      onClick={event => {event.stopPropagation(); if (armed) place(target);}} {...dropProps(target)}>{branch ? <GitFork size={12} aria-hidden/> : <Plus size={12} aria-hidden/>}</button>;
  }
  const seriesSlot = (group: SystemNode, index: number) => slot(`s-${group.id}-${index}`, {kind: 'insert', group: group.id, index}, `Add in series to ${group.name || 'group'} at position ${index + 1}`, `Place ${armedName} in series here`);
  const branchSlot = (group: SystemNode) => slot(`b-${group.id}`, {kind: 'insert', group: group.id, index: (group.children || []).length}, `Add a parallel branch to ${group.name || 'group'}`, `Place ${armedName} as a new parallel branch`, true);
  const sideSlot = (member: SystemNode, position: 'before' | 'after') => slot(`${position}-${member.id}`, {kind: 'series', target: member.id, position}, `Add in series ${position} ${nameOf(member)}`, `Place ${armedName} in series ${position} ${nameOf(member)}`);

  function subsystemBlock(node: SystemNode) {
    const system = systemOf(node.system_id), status = pinStatus(node, runs, ownerId), value = values?.[node.id], name = nameOf(node);
    const label = armed ? (armedGroup(armed) ? `Put ${name} in a new ${armedName}` : `Add ${armedName} in parallel with ${name}`) : undefined;
    const shown = inMode(node);
    return <div className={'sd-block sd-subsystem' + (isSelected(node.id) ? ' sd-selected' : '') + (!node.reference ? ' sd-missing' : '') + (shown.dim ? ' sd-dim' : '')}
      {...pressable(event => armed ? place({kind: 'onto', target: node.id}) : choose(node.id, event))} aria-pressed={isSelected(node.id)} aria-label={label}
      onDoubleClick={event => {event.stopPropagation(); if (!armed) onOpenSubsystem(node);}}
      onDragStart={event => {event.stopPropagation(); event.dataTransfer.setData(NODE, node.id); event.dataTransfer.effectAllowed = 'move'; setDragging(true);}} onDragEnd={() => setDragging(false)}
      {...dropProps({kind: 'onto', target: node.id})}>
      <span className="sd-subsystem-tag"><Layers size={11} aria-hidden/>Subsystem{system?.number ? ' · ' + system.number : ''}</span>
      <strong>{name}</strong>
      <span className="sd-block-meta" title={status.label}>{status.brief}</span>
      {status.stale && <Badge tone="warning">Not latest</Badge>}
      {shown.tags}
      {value !== undefined && <span className="sd-block-value">R = {(value * 100).toFixed(2)} %</span>}
    </div>;
  }

  function block(node: SystemNode) {
    if (node.kind === 'subsystem') return subsystemBlock(node);
    const part = project.parts.find(entry => entry.id === node.part_id);
    const value = values?.[node.id];
    const name = nameOf(node);
    const label = armed ? (armedGroup(armed) ? `Put ${name} in a new ${armedName}` : `Add ${armedName} in parallel with ${name}`) : undefined;
    const shown = inMode(node);
    return <div className={'sd-block' + (isSelected(node.id) ? ' sd-selected' : '') + (!node.reference && !allocation && !node.deployment ? ' sd-missing' : '') + (shown.dim ? ' sd-dim' : '')}
      {...pressable(event => armed ? place({kind: 'onto', target: node.id}) : choose(node.id, event))} aria-pressed={isSelected(node.id)} aria-label={label}
      onDragStart={event => {event.stopPropagation(); event.dataTransfer.setData(NODE, node.id); event.dataTransfer.effectAllowed = 'move'; setDragging(true);}} onDragEnd={() => setDragging(false)}
      {...dropProps({kind: 'onto', target: node.id})}>
      <strong>{name}</strong>
      <span className="sd-block-meta">{part?.number}{part?.number && ' · '}{node.reference ? node.reference.model : node.deployment ? 'No storage model' : allocation ? 'Target only' : 'No model'}</span>
      {node.deployment && <span className="sd-block-meta">Deploys · {demandLabel(node.deployment.demand)}</span>}
      {shown.tags}
      {value !== undefined && <span className="sd-block-value">R = {(value * 100).toFixed(2)} %</span>}
    </div>;
  }

  function group(node: SystemNode, root = false): ReactNode {
    const children = node.children || [], shown = inMode(node);
    const header = <div className={'sd-group-label' + (isSelected(node.id) ? ' sd-selected' : '')}
      {...pressable(event => armed && !root ? place({kind: 'onto', target: node.id}) : !armed ? choose(node.id, event) : undefined)} draggable={!root} aria-pressed={isSelected(node.id)}
      onDragStart={event => {event.stopPropagation(); event.dataTransfer.setData(NODE, node.id); setDragging(true);}} onDragEnd={() => setDragging(false)}>
      {node.name || (root ? 'System' : 'Group')} · {logicLabel(node)}{node.kind === 'standby' && node.switch && <> · switch {demandLabel(node.switch)}</>}{values?.[node.id] !== undefined && <> · R = {(values[node.id] * 100).toFixed(2)} %</>}{shown.tags}
    </div>;
    const empty = <span className="sd-empty">{root ? 'Drag a part or group here, or click one in the palette and then +' : 'Empty group · drop parts or groups here'}</span>;
    // Dropping on a group's background adds to the end of that group.
    const background = dropProps({kind: 'insert', group: node.id, index: children.length}, 'sd-drop-target');
    const member = (child: SystemNode) => isGroup(child) ? group(child) : block(child);
    const dim = shown.dim ? ' sd-dim' : '';
    if (node.kind === 'series') return <div className={'sd-group sd-series' + (root ? ' sd-root' : '') + dim} {...background}>{header}
      <div className="sd-row">
        {seriesSlot(node, 0)}
        {children.map((child, index) => <div className="sd-cell" key={child.id}>{member(child)}{seriesSlot(node, index + 1)}</div>)}
        {!children.length && empty}
      </div>
    </div>;
    const standby = node.kind === 'standby';
    return <div className={'sd-group sd-parallel' + (standby ? ' sd-standby' : '') + (root ? ' sd-root' : '') + dim} {...background}>{header}
      <div className="sd-branches">{children.map((child, index) => <div className="sd-branch" key={child.id}>
        {standby && <span className="sd-role">{index ? 'Spare' : 'Active'}</span>}
        {!standby && child.kind !== 'series' && sideSlot(child, 'before')}{member(child)}{!standby && child.kind !== 'series' && sideSlot(child, 'after')}</div>)}
        {(!standby || children.length < MAX_STANDBY) && <div className="sd-branch sd-branch-add">{branchSlot(node)}{!children.length && empty}</div>}
      </div>
    </div>;
  }

  const node = multi.length ? undefined : findNode(tree, selected);
  const parent = node ? parentOf(tree, node.id) : undefined;
  const siblings = multi.length ? groupableSiblings(tree, multi) : undefined;
  const filtered = parts.filter(part => `${part.name} ${part.number}`.toLowerCase().includes(query.trim().toLowerCase()));
  const kindOptions = [{value: 'series', label: 'All required (series)'}, {value: 'parallel', label: 'Any one (parallel)'}, {value: 'koon', label: 'K of N'}, {value: 'standby', label: 'Standby (1 active + spares)'}];
  function removeSelected() {
    if (multi.length) {commit(multi.reduce((next, id) => removeNode(next, id), tree)); select('');}
    else if (node && parent) {commit(removeNode(tree, node.id)); select(parent.id);}
  }
  function groupSelected(kind: GroupKind) {
    const result = groupSiblings(tree, multi, kind);
    commit(result.tree); if (result.groupId) select(result.groupId);
  }
  /** Pinning for a selected subsystem block: one of its saved designs, a system-level model, or nothing. */
  /** The block's pinned warm and cold models, with an explicit update when the Part's have changed. */
  function partStateControls(node: SystemNode) {
    const part = project.parts.find(p => p.id === node.part_id);
    const labels = stateModelLabels(node.state_models);
    return <>
      <span className="sd-hint" title={labels.join('\n')}>{labels.join(' · ')}</span>
      {stateModelsDiffer(node, part) && <Button onClick={() => commit(updateNode(tree, node.id, {state_models: part?.state_models && Object.keys(part.state_models).length ? structuredClone(part.state_models) : undefined}))}>Use the Part's state models</Button>}
      {!!node.profiles?.length && <span className="sd-hint">{node.profiles.map(entry => (profileChoices(project.profiles || []).find(profile => profile.id === entry.profile_id)?.name || 'Profile') + ': ' + profileChangeLabel(entry, project.profiles || [])).join(' · ')}</span>}
      {profilesDiffer(node, part) && <Button onClick={() => commit(updateNode(tree, node.id, {profiles: part?.profiles?.length ? structuredClone(part.profiles) : undefined}))}>Use the Part's profiles</Button>}
    </>;
  }
  function subsystemControls(node: SystemNode) {
    const status = pinStatus(node, runs, ownerId), latest = latestDesignRun(runs, node.system_id || '');
    const designs = designRuns(runs, node.system_id || '').filter(run => !designContains(run, ownerId));
    const models = sources.filter(source => source.owner_id === node.system_id);
    const value = !node.reference ? '' : node.source === 'model' ? `model:${node.reference.run_id}/${node.reference.model}` : `design:${node.reference.run_id}`;
    const options = [{value: '', label: 'Not pinned'},
      ...designs.map(run => ({value: 'design:' + run.id, label: `Design · ${run.analysis_name || 'System reliability'} · ${new Date(run.created_at).toLocaleString()}${run.id === latest?.id ? ' (latest)' : ''}`})),
      ...models.map(source => ({value: `model:${source.run_id}/${source.model}`, label: `System-level model · ${source.model} · ${source.name}`}))];
    if (value && !options.some(option => option.value === value)) options.push({value, label: status.label + ' (pinned)'});
    function pin(choice: string) {
      if (!choice) return commit(updateNode(tree, node.id, {reference: undefined}));
      const [kind, rest] = [choice.slice(0, choice.indexOf(':')), choice.slice(choice.indexOf(':') + 1)];
      if (kind === 'design') return commit(updateNode(tree, node.id, {source: 'design', reference: {run_id: rest}}));
      const [run_id, ...model] = rest.split('/');
      commit(updateNode(tree, node.id, {source: 'model', reference: {run_id, model: model.join('/')}}));
    }
    const latestRef = latestReference(node, runs, ownerId);
    return <>
      <Field label="Name" inline><TextInput value={node.name || ''} maxLength={100} onChange={event => commit(updateNode(tree, node.id, {name: event.target.value}))}/></Field>
      <Field label="Pinned source" inline><Select value={value} onChange={event => pin(event.target.value)} options={options}/></Field>
      {latestRef && <Button icon={<RefreshCw size={14} aria-hidden/>} onClick={() => commit(updateNode(tree, node.id, {reference: latestRef}))}>Update to latest</Button>}
      <Button icon={<ExternalLink size={14} aria-hidden/>} onClick={() => onOpenSubsystem(node)}>Open subsystem</Button>
      <Button icon={<GitFork size={14} aria-hidden/>} onClick={() => {const copy = {...structuredClone(node), id: crypto.randomUUID()}; commit(addRedundancy(tree, node.id, copy)); select(copy.id);}}>Add redundancy</Button>
    </>;
  }
  const paletteItem = (key: string, type: string, value: string, content: ReactNode) => <div key={key} className={'sd-part' + (armed === key ? ' sd-armed' : '')}
    {...pressable(() => setArmed(armed === key ? '' : key))} aria-pressed={armed === key}
    onDragStart={event => {event.dataTransfer.setData(type, value); event.dataTransfer.effectAllowed = 'copyMove'; setArmed(''); setDragging(true);}} onDragEnd={() => setDragging(false)}>{content}</div>;

  return <div className="sd" onKeyDown={event => {
    const target = event.target as HTMLElement;
    if (['INPUT', 'SELECT', 'TEXTAREA'].includes(target.tagName)) return;
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'z') {event.preventDefault(); if (event.shiftKey) redo(); else undo();}
    else if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'y') {event.preventDefault(); redo();}
    else if ((event.key === 'Delete' || event.key === 'Backspace') && (multi.length || (node && parent))) {event.preventDefault(); removeSelected();}
    else if (event.key === 'Escape') {setArmed(''); select('');}
  }}>
    <aside className="sd-palette" aria-label="Parts and groups">
      {armed ? <p className="sd-hint sd-hint-armed">Placing the {armedName}. Click <Plus size={11} aria-hidden/> to add it in series, <GitFork size={11} aria-hidden/> for a new parallel branch, or a block to {armedGroup(armed) ? 'put that block inside it' : 'put it in parallel'}. <button type="button" className="ui-record-link" onClick={() => setArmed('')}>Cancel</button></p>
        : <dl className="sd-legend">
          <div><dt><Plus size={11} aria-hidden/></dt><dd>Add in series</dd></div>
          <div><dt><GitFork size={11} aria-hidden/></dt><dd>Add a parallel branch</dd></div>
          <div><dt>Block</dt><dd>Drop a part on it to put it in parallel</dd></div>
        </dl>}
      <h3 className="sd-palette-heading">Groups</h3>
      <div className="sd-parts">{groupKinds.map(({kind, hint}) => paletteItem('group:' + kind, GROUP, kind, <>
        <span className="sd-part-name"><span className={'sd-glyph sd-glyph-' + kind} aria-hidden/>{groupNames[kind]}</span><span className="sd-part-meta">{hint}</span>
      </>))}</div>
      {systems.length > 0 && <h3 className="sd-palette-heading">Subsystems</h3>}
      {systems.length > 0 && <div className="sd-parts">{systems.map(system => {
        const issue = placementIssue(system, ownerId, runs), design = latestDesignRun(runs, system.id), model = sources.some(source => source.owner_id === system.id);
        const content = <>
          <span className="sd-part-name"><Layers size={12} aria-hidden/>{system.name}</span>
          <span className="sd-part-meta">{system.number}{design ? ' · Design' : model ? ' · System-level model' : ''}{!design && !model && <Badge tone="warning">No saved design</Badge>}</span>
        </>;
        return issue ? <div key={system.id} className="sd-part sd-part-blocked" aria-disabled="true" title={issue}>{content}<span className="sd-part-meta">{issue}</span></div>
          : paletteItem('system:' + system.id, SUBSYSTEM, system.id, content);
      })}</div>}
      <h3 className="sd-palette-heading">Parts</h3>
      <label className="sd-search"><Search size={13} aria-hidden/><span className="ui-visually-hidden">Find a part</span><input className="ui-bare-input" type="search" placeholder="Find a part" value={query} onChange={event => setQuery(event.target.value)}/></label>
      <div className="sd-parts">{filtered.map(part => paletteItem(part.id, PART, part.id, <>
        <span className="sd-part-name">{part.name}</span>
        <span className="sd-part-meta">{part.number}{part.model ? ' · ' + String(part.model.model) : ''}{!part.model && !allocation && <Badge tone="warning">No model</Badge>}</span>
      </>))}</div>
    </aside>
    <div className="sd-main">
      {!allocation && <ModeBar tree={tree} editing={editing} runs={runs} missions={project.missions || []}/>}
      <div className="sd-toolbar">
        <IconButton label="Undo" icon={<Undo2 size={15} aria-hidden/>} disabled={!past.length} onClick={undo}/>
        <IconButton label="Redo" icon={<Redo2 size={15} aria-hidden/>} disabled={!future.length} onClick={redo}/>
        <span className="sd-divider"/>
        {!node && !multi.length && <span className="sd-hint">Select a block to edit it. Shift-click to group blocks.</span>}
        {multi.length > 0 && <>
          <span className="sd-count">{multi.length} selected</span>
          {siblings ? <>
            <Button onClick={() => groupSelected('series')}>Group in series</Button>
            <Button onClick={() => groupSelected('parallel')}>Group in parallel</Button>
            <Button onClick={() => groupSelected('koon')}>Group as K of N</Button>
            {multi.length <= MAX_STANDBY && <Button onClick={() => groupSelected('standby')}>Group as standby</Button>}
          </> : <span className="sd-hint">To group blocks, select ones that sit side by side in the same group.</span>}
          <IconButton label="Remove selected" icon={<Trash2 size={15} aria-hidden/>} onClick={removeSelected}/>
        </>}
        {node && node.kind === 'subsystem' && subsystemControls(node)}
        {node && node.kind === 'part' && <>
          <Field label="Part" inline><Select value={node.part_id || ''} onChange={event => {const part = project.parts.find(p => p.id === event.target.value)!; const next = partNode(part); commit(updateNode(tree, node.id, {part_id: part.id, name: part.name, reference: next.reference, state_models: next.state_models}));}} options={project.parts.map(part => ({value: part.id, label: part.number + ' · ' + part.name}))}/></Field>
          <Field label="Model" inline><Select value={node.reference ? node.reference.run_id + '/' + node.reference.model : ''} onChange={event => {const source = sources.find(s => s.run_id + '/' + s.model === event.target.value); commit(updateNode(tree, node.id, {reference: source ? {run_id: source.run_id, model: source.model} : undefined}));}}
            options={[{value: '', label: allocation ? 'No fitted model · target only' : 'Choose a saved model'}, ...sources.filter(source => source.owner_id === node.part_id).map(source => ({value: source.run_id + '/' + source.model, label: (source.kind === 'alt' ? 'ALT · ' : '') + source.model + ' · ' + source.name}))]}/></Field>
          <Button icon={<GitFork size={14} aria-hidden/>} onClick={() => {const copy = partNode(project.parts.find(part => part.id === node.part_id)!); copy.reference = node.reference; copy.state_models = node.state_models; commit(addRedundancy(tree, node.id, copy)); select(copy.id);}}>Add redundancy</Button>
          {partStateControls(node)}
          <Checkbox label="Deployment item" checked={!!node.deployment} onChange={event => commit(updateNode(clearStates(tree, node.id), node.id, {deployment: event.target.checked ? {demand: {kind: 'specified', value: 0, basis: ''}} : undefined}))}/>
          {node.deployment && <DemandEditor label="Deploys" value={node.deployment.demand} onChange={demand => commit(updateNode(tree, node.id, {deployment: {demand}}))}/>}
        </>}
        {node && isGroup(node) && <>
          <Field label="Name" inline><TextInput value={node.name || ''} maxLength={100} onChange={event => commit(updateNode(tree, node.id, {name: event.target.value}))}/></Field>
          <Field label="Logic" inline><Select value={node.kind} onChange={event => commit(setLogic(tree, node.id, event.target.value as GroupKind, node.k))} options={kindOptions}/></Field>
          {node.kind === 'standby' && <DemandEditor label="Switch" value={node.switch} onChange={value => commit(updateNode(tree, node.id, {switch: value}))}/>}
          {node.kind === 'standby' && (!node.switch || !demandIssue(node.switch, '')) && standbyIssue(node) && <span className="sd-hint sd-hint-issue">{standbyIssue(node)!.replace(/^[^:]*: /, '')}</span>}
          {node.kind === 'koon' && <Field label="K" inline><TextInput type="number" min={1} max={node.children?.length || 1} value={node.k || 1} onChange={event => commit(setLogic(tree, node.id, 'koon', Number(event.target.value)))}/></Field>}
          {parent && <Button onClick={() => {commit(ungroup(tree, node.id)); select(parent.id);}}>Ungroup</Button>}
        </>}
        {node && !allocation && <ModeControls tree={tree} node={node} editing={editing} runs={runs}/>}
        {node && parent && <>
          <IconButton label="Move earlier" icon={<ArrowLeft size={15} aria-hidden/>} onClick={() => commit(shiftNode(tree, node.id, -1))}/>
          <IconButton label="Move later" icon={<ArrowRight size={15} aria-hidden/>} onClick={() => commit(shiftNode(tree, node.id, 1))}/>
          <IconButton label="Duplicate" icon={<Copy size={15} aria-hidden/>} onClick={() => commit(duplicateNode(tree, node.id))}/>
          <IconButton label="Remove" icon={<Trash2 size={15} aria-hidden/>} onClick={removeSelected}/>
        </>}
      </div>
      <div className={'sd-canvas' + (armed ? ' sd-armed-canvas' : '') + (dragging ? ' sd-dragging' : '')} role="region" aria-label="System diagram editor" tabIndex={0}
        onClick={() => {if (!armed) select('');}} {...dropProps({kind: 'insert', group: tree.id, index: (tree.children || []).length}, 'sd-drop-target')}>
        <div className="sd-zoomed" style={{zoom}}>{group(tree, true)}</div>
      </div>
      <div className="sd-zoom-controls" role="group" aria-label="Zoom">
        <IconButton label="Zoom out" icon={<Minus size={15} aria-hidden/>} disabled={zoom <= .5} onClick={() => setZoom(value => Math.max(.5, +(value - .1).toFixed(1)))}/>
        <button type="button" className="sd-zoom" onClick={() => setZoom(1)} title="Reset zoom">{Math.round(zoom * 100)}%</button>
        <IconButton label="Zoom in" icon={<Plus size={15} aria-hidden/>} disabled={zoom >= 1.5} onClick={() => setZoom(value => Math.min(1.5, +(value + .1).toFixed(1)))}/>
      </div>
    </div>
  </div>;
}
