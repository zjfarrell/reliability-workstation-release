import {useState, type ReactNode} from 'react';
import {ChevronDown, ChevronRight, Plus, Search} from 'lucide-react';
import type {Project, SavedRun} from '../../services/project-api/store';
import type {Workspace} from '../../packages/fmea-domain/schema';
import {failureRows, openHighRows} from '../shell/itemData';
import {Checkbox} from '../ui';

type DesignNode = {id?: string; kind: string; name?: string; k?: number; part_id?: string; part_name?: string; children?: DesignNode[]; subsystem?: {system_id: string; system_name: string; source: string}};
type Item = {id: string; name: string; number: string; archived?: boolean};

/** The latest saved System Reliability design for a system, used to show its installed parts. */
export function latestDesign(runs: SavedRun[], systemId: string): {run: SavedRun; tree: DesignNode} | undefined {
  const run = runs.filter(r => r.owner.id === systemId && r.workspace === 'system' && (r.settings as {tree?: unknown}).tree)
    .sort((a, b) => a.created_at.localeCompare(b.created_at)).at(-1);
  return run ? {run, tree: (run.settings as unknown as {tree: DesignNode}).tree} : undefined;
}

/** Part ids installed in a system's latest saved design, one entry per instance. */
export function installedParts(runs: SavedRun[], systemId: string): string[] {
  const ids: string[] = [];
  const walk = (node: DesignNode) => {if (node.subsystem) return; if (node.kind === 'part' && node.part_id) ids.push(node.part_id); node.children?.forEach(walk);};
  const design = latestDesign(runs, systemId);
  if (design) walk(design.tree);
  return ids;
}

export const ruleLabel = (node: DesignNode) => node.kind === 'parallel' ? 'parallel' : node.kind === 'standby' ? 'standby' : node.kind === 'koon' ? `${node.k || 1} of ${node.children?.length || 0}` : 'series';

type Status = 'attention' | 'work' | 'none';
const statusLabel: Record<Status, string> = {attention: 'High-criticality FMEA row without evidence', work: 'Has saved results', none: 'No saved work'};

/** The top-level system with its installed parts, then missions and profiles, every system, and every part. Selecting any entry opens it. */
export default function ProductTree({project, runs, workspace, itemId, onSelect, page = '', onMission, onProfiles, onNewMission}: {
  project: Project; runs: SavedRun[]; workspace?: Workspace; itemId: string; onSelect: (id: string) => void;
  /** The open mission's ID, or 'profiles' for the profile library. */
  page?: string; onMission: (id: string) => void; onProfiles: () => void; onNewMission: () => void;
}) {
  const [query, setQuery] = useState('');
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const [archived, setArchived] = useState(false);
  const parts = new Map(project.parts.map(part => [part.id, part]));
  const text = query.trim().toLowerCase();
  const matches = (item?: Item) => !!item && (archived || !item.archived || item.id === itemId) && (!text || `${item.name} ${item.number}`.toLowerCase().includes(text));
  const toggle = (key: string) => setCollapsed(value => ({...value, [key]: !value[key]}));
  const systemsById = new Map(project.systems.map(system => [system.id, system]));
  const hasMatch = (node: DesignNode): boolean => node.subsystem ? matches(systemsById.get(node.subsystem.system_id)) || !!node.children?.some(hasMatch)
    : node.kind === 'part' ? matches(parts.get(node.part_id || '')) : !!node.children?.some(hasMatch);
  const status = (id: string): Status => parts.has(id) && openHighRows(failureRows(workspace, project, id)).length ? 'attention' : runs.some(run => run.owner.id === id) ? 'work' : 'none';

  function itemButton(item: Item, depth: number, key: string, suffix = '') {
    const state = status(item.id);
    return <button key={key} type="button" className={'ws-tree-item' + (item.id === itemId ? ' ws-selected' : '')} style={{paddingLeft: 10 + depth * 14}}
      aria-current={item.id === itemId ? 'page' : undefined} onClick={() => onSelect(item.id)}>
      <span className={'ws-tree-dot ws-dot-' + state} title={statusLabel[state]} aria-hidden/>
      <span className="ws-tree-name">{item.name}{suffix}</span><span className="ws-tree-number">{item.number}</span>
      {state === 'attention' && <span className="ui-visually-hidden">, needs attention</span>}
    </button>;
  }
  function designNode(node: DesignNode, depth: number, path: string, counts: Map<string, number>, seen: Map<string, number>): ReactNode {
    if (node.subsystem) {
      const system = systemsById.get(node.subsystem.system_id);
      if (!system || !hasMatch(node)) return null;
      const closed = collapsed[path] && !text, inner = node.subsystem.source === 'design' ? node.children || [] : [];
      // A subsystem's own parts are counted within it, so instance numbers restart.
      const innerCounts = new Map<string, number>(), innerSeen = new Map<string, number>();
      const tally = (entry: DesignNode) => {if (entry.subsystem && entry !== node) return; if (entry.kind === 'part' && entry.part_id) innerCounts.set(entry.part_id, (innerCounts.get(entry.part_id) || 0) + 1); entry.children?.forEach(tally);};
      tally(node);
      return <div key={path} role="group" aria-label={system.name + ' subsystem'}>
        <div className="ws-tree-system">
          <button type="button" className="ws-tree-toggle" style={{marginLeft: depth * 14}} aria-label={(closed ? 'Expand ' : 'Collapse ') + system.name} aria-expanded={!closed} disabled={!inner.length} onClick={() => toggle(path)}>{inner.length ? (closed ? <ChevronRight size={12} aria-hidden/> : <ChevronDown size={12} aria-hidden/>) : null}</button>
          {itemButton(system, depth, path + '/item', node.subsystem.source === 'model' ? ' · system-level model' : '')}
        </div>
        {!closed && inner.map((child, index) => designNode(child, depth + 1, path + '/' + (child.id || index), innerCounts, innerSeen))}
      </div>;
    }
    if (node.kind === 'part') {
      const part = parts.get(node.part_id || '');
      if (!part || !matches(part)) return null;
      const index = (seen.get(part.id) || 0) + 1; seen.set(part.id, index);
      return itemButton(part, depth, path, (counts.get(part.id) || 0) > 1 ? ` · ${index}` : '');
    }
    if (!hasMatch(node)) return null;
    const closed = collapsed[path] && !text;
    return <div key={path} role="group" aria-label={node.name || 'Group'}>
      <button type="button" className="ws-tree-group" style={{paddingLeft: 10 + depth * 14}} aria-expanded={!closed} onClick={() => toggle(path)}>
        {closed ? <ChevronRight size={12} aria-hidden/> : <ChevronDown size={12} aria-hidden/>}<span className="ws-tree-name">{node.name || 'Group'}</span><span className="ws-tree-rule">{ruleLabel(node)}</span>
      </button>
      {!closed && node.children?.map((child, index) => designNode(child, depth + 1, path + '/' + (child.id || index), counts, seen))}
    </div>;
  }

  const top = project.top_system_id || project.fmea.system_id;
  const topSystem = systemsById.get(top);
  const systems = project.systems.filter(system => (archived || !system.archived || system.id === itemId) && matches(system))
    .sort((a, b) => (a.number || a.name).localeCompare(b.number || b.name, undefined, {numeric: true}));
  const missions = (project.missions || []).filter(mission => archived || !mission.archived || mission.id === page);
  const library = project.parts.filter(matches).sort((a, b) => (a.number || a.name).localeCompare(b.number || b.name, undefined, {numeric: true}));
  function systemTree(system: Item) {
    const design = latestDesign(runs, system.id);
    const counts = new Map<string, number>();
    installedParts(runs, system.id).forEach(id => counts.set(id, (counts.get(id) || 0) + 1));
    const closed = collapsed[system.id] && !text;
    if (!matches(system) && !(design && hasMatch(design.tree))) return null;
    const seen = new Map<string, number>();
    return <div key={system.id} role="group" aria-label={system.name}>
      <div className="ws-tree-system">
        <button type="button" className="ws-tree-toggle" aria-label={(closed ? 'Expand ' : 'Collapse ') + system.name} aria-expanded={!closed} disabled={!design} onClick={() => toggle(system.id)}>{design ? (closed ? <ChevronRight size={12} aria-hidden/> : <ChevronDown size={12} aria-hidden/>) : null}</button>
        {itemButton(system, 0, system.id)}
      </div>
      {design && !closed && <>
        <div className="ws-tree-design" title={'Latest saved design: ' + (design.run.analysis_name || 'System reliability')}>{design.run.analysis_name || 'Latest design'} · {ruleLabel(design.tree)}</div>
        {design.tree.children?.map((child, index) => designNode(child, 1, system.id + '/' + (child.id || index), counts, seen))}
      </>}
      {!design && <p className="ws-tree-empty">No saved design yet</p>}
    </div>;
  }
  return <nav className="ws-tree" aria-label="Product tree">
    <label className="ws-tree-search"><Search size={13} aria-hidden/><span className="ui-visually-hidden">Filter parts and systems</span><input type="search" placeholder="Filter parts and systems" value={query} onChange={event => setQuery(event.target.value)}/></label>
    <button type="button" className={'ws-tree-item ws-tree-project' + (!itemId && !page ? ' ws-selected' : '')} aria-current={!itemId && !page ? 'page' : undefined} onClick={() => onSelect('')}>
      <span className="ws-tree-name">{project.name}</span><span className="ws-tree-number">Project</span>
    </button>
    <div className="ws-tree-heading">Top-level system</div>
    {topSystem ? systemTree(topSystem) : <p className="ws-tree-empty">None chosen</p>}
    <div className="ws-tree-heading">Missions<span>{missions.length}</span><button type="button" className="ws-tree-add" aria-label="New mission" title="New mission" onClick={onNewMission}><Plus size={12} aria-hidden/></button></div>
    {missions.filter(matches).map(mission => <button key={mission.id} type="button" className={'ws-tree-item' + (page === mission.id ? ' ws-selected' : '')} style={{paddingLeft: 10}}
      aria-current={page === mission.id ? 'page' : undefined} onClick={() => onMission(mission.id)}>
      <span className="ws-tree-dot ws-dot-none" aria-hidden/><span className="ws-tree-name">{mission.name}</span><span className="ws-tree-number">{mission.number}</span>
    </button>)}
    <button type="button" className={'ws-tree-item' + (page === 'profiles' ? ' ws-selected' : '')} style={{paddingLeft: 10}} aria-current={page === 'profiles' ? 'page' : undefined} onClick={onProfiles}>
      <span className="ws-tree-dot ws-dot-none" aria-hidden/><span className="ws-tree-name">Profile library</span><span className="ws-tree-number">{new Set((project.profiles || []).map(profile => profile.id)).size}</span>
    </button>
    <div className="ws-tree-heading">Systems<span>{project.systems.filter(system => !system.archived).length}</span></div>
    {systems.map(system => itemButton(system, 0, 'systems/' + system.id))}
    {!systems.length && <p className="ws-tree-empty">No matching systems.</p>}
    <div className="ws-tree-heading">Parts<span>{project.parts.filter(part => !part.archived).length}</span></div>
    {library.map(part => itemButton(part, 0, 'library/' + part.id))}
    {!library.length && <p className="ws-tree-empty">No matching parts.</p>}
    <div className="ws-tree-footer">
      <Checkbox label="Show archived" checked={archived} onChange={event => setArchived(event.target.checked)}/>
      <div className="ws-tree-legend" aria-hidden><span><i className="ws-tree-dot ws-dot-attention"/>Needs attention</span><span><i className="ws-tree-dot ws-dot-work"/>Has results</span></div>
    </div>
  </nav>;
}
