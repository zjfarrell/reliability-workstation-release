import {useEffect, useState} from 'react';
import {apiFetch} from '../api';
import type {Project, SavedRun} from '../../services/project-api/store';
import type {Row, Workspace} from '../../packages/fmea-domain/schema';
import {criticality, kindNames} from '../../packages/fmea-domain/schema';
import {methodName} from '../analysis-methods';
import {itemUrl, missionUrl, navigate, pageUrl, resultUrl, type ItemTab} from '../navigation';
import {latestByOwner, meetsRequirement, missionRuns, runMissionVersion} from '../analysis/mission';
import {statusBadge} from './MissionPage';
import type {ProjectMission} from '../../services/project-api/store';
import {Badge, Banner, Button, DataTable, EmptyState, Field, Menu, Panel, Select, Stat, TextInput, type Tone} from '../ui';
import type {StateModel} from '../analysis/systemTree';
import {datasetsFor, failureRows, formatDate, hasEvidence, openHighRows, runsFor, studiesFor} from '../shell/itemData';
import SystemDiagram from './SystemDiagram';
import {installedParts, latestDesign, ruleLabel} from './ProductTree';

type DesignNode = {id?: string; kind: string; name?: string; part_id?: string; children?: DesignNode[]};
type Source = {run_id: string; model: string; kind: string; owner_id: string; name: string; created_at: string; unit: string; condition?: string; can_pin?: boolean; can_duration?: boolean; can_maintenance?: boolean};

const criticalityTone: Record<string, Tone> = {High: 'danger', Medium: 'warning', Low: 'neutral'};
export function CriticalityBadge({row}: {row: Row}) {
  const value = criticality(row);
  return <Badge tone={criticalityTone[value] || 'neutral'}>{value === 'Unrated' ? 'Not rated' : value}</Badge>;
}
/** Distinguishes an attached analysis result from a document reference. */
export function EvidenceBadge({row, workspace}: {row: Row; workspace?: Workspace}) {
  if (!hasEvidence(row)) return <Badge>No evidence</Badge>;
  const records = workspace?.evidence.filter(evidence => row.evidenceIds.includes(evidence.id)) || [];
  return records.some(evidence => evidence.source) ? <Badge tone="success">Result attached</Badge> : <Badge tone="info">Reference</Badge>;
}

/** FMEA rows with criticality and evidence; each row opens in the FMEA tab. */
export function FailureModeTable({rows, workspace, itemId, showItem = false}: {rows: Row[]; workspace?: Workspace; itemId: string; showItem?: boolean}) {
  return <DataTable<Row> label="Failure modes and evidence" rows={rows} rowKey={row => row.id}
    onOpen={row => navigate(itemUrl(itemId, 'fmea', {row: row.id, kind: row.kind}))}
    empty={<EmptyState title="No FMEA rows">Rows appear here when this item is identified in the FMEA.</EmptyState>}
    columns={[
      {key: 'id', header: 'Entry', cell: row => row.id, width: '96px'},
      {key: 'mode', header: 'Failure mode', cell: row => <>{row.values.failureMode || row.values.function || '—'}<div className="ws-cell-sub">{kindNames[row.kind]}{showItem && row.values.item ? ' · ' + row.values.item : ''}</div></>},
      {key: 'criticality', header: 'Criticality', cell: row => <CriticalityBadge row={row}/>},
      {key: 'evidence', header: 'Evidence', cell: row => <EvidenceBadge row={row} workspace={workspace}/>},
    ]}/>;
}

function RecentResults({runs, itemId}: {runs: SavedRun[]; itemId: string}) {
  return <Panel title="Recent results" actions={<Button onClick={() => navigate(itemUrl(itemId, 'analyses', {catalog: '1'}))}>New analysis</Button>} flush>
    <DataTable<SavedRun> label="Recent results" rows={runs.slice(0, 5)} rowKey={run => run.id} onOpen={run => navigate(resultUrl(run))}
      empty={<div className="ws-panel-empty"><EmptyState title="No saved results yet">Run an analysis and save its result to see it here.</EmptyState></div>}
      columns={[
        {key: 'name', header: 'Result', cell: run => <>{run.analysis_name || methodName(run.workspace || 'life')}<div className="ws-cell-sub">{methodName(run.workspace || 'life')}</div></>},
        {key: 'date', header: 'Saved', cell: run => formatDate(run.created_at), align: 'end'},
      ]}/>
  </Panel>;
}

function PartModels({project, revision, runs, partId, onSaved}: {project: Project; revision: number; runs: SavedRun[]; partId: string; onSaved: () => unknown}) {
  const [sources, setSources] = useState<Source[]>();
  const [busy, setBusy] = useState(''), [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    void apiFetch('/api/models').then(async response => {const data = await response.json(); if (!response.ok) throw new Error(data.error); if (active) setSources(data.sources);}).catch(failure => {if (active) setError((failure as Error).message);});
    return () => {active = false;};
  }, [project.id, runs.length]);
  const part = project.parts.find(p => p.id === partId);
  const seen = new Set<string>();
  const latest = (sources || []).filter(source => source.owner_id === partId).sort((a, b) => b.created_at.localeCompare(a.created_at)).filter(source => {
    const key = runs.find(run => run.id === source.run_id)?.analysis_id + '/' + source.kind + '/' + source.model;
    if (seen.has(key)) return false; seen.add(key); return true;
  });
  async function pin(source: Source) {
    setBusy(source.run_id + source.model); setError('');
    try {
      const response = await apiFetch('/api/models/pin', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: crypto.randomUUID(), part_id: partId, run_id: source.run_id, model: source.model, expected_revision: revision})});
      const data = await response.json(); if (!response.ok) throw new Error(data.error);
      await onSaved();
    } catch (failure) {setError((failure as Error).message);} finally {setBusy('');}
  }
  async function linked(source: Source, operation: string) {
    setBusy(source.run_id + source.model); setError('');
    try {
      const response = await apiFetch('/api/handoffs', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: crypto.randomUUID(), run_id: source.run_id, model: source.model, operation})});
      const data = await response.json(); if (!response.ok) throw new Error(data.error);
      const asset = data.analyses[0];
      await onSaved();
      navigate(pageUrl({view: 'tools', tool: asset.workspace, analysis: asset.id, part: asset.owner_id}));
    } catch (failure) {setError((failure as Error).message); setBusy('');}
  }
  const isPinned = (source: Source) => part?.model?.run_id === source.run_id && part?.model?.model === source.model;
  return <Panel title="Saved models" flush>
    {error && <div className="ws-panel-pad"><Banner tone="danger" title="Models could not be updated.">{error}</Banner></div>}
    {!sources && !error ? <p className="ws-panel-pad ws-muted">Loading models…</p> :
      <DataTable<Source> label="Saved models" rows={latest} rowKey={source => source.run_id + source.model}
        empty={<div className="ws-panel-empty"><EmptyState title="No fitted models yet">Save a Life Data or ALT result to choose a model for this part.</EmptyState></div>}
        columns={[
          {key: 'model', header: 'Model', cell: source => <>{source.model}<div className="ws-cell-sub">{source.kind} · {source.unit}</div></>},
          {key: 'analysis', header: 'Analysis', cell: source => source.name},
          {key: 'saved', header: 'Saved', cell: source => formatDate(source.created_at)},
          {key: 'status', header: 'Part model', cell: source => isPinned(source) ? <Badge tone="success">Selected</Badge> : source.can_pin ? <Button disabled={!!busy} onClick={() => void pin(source)}>Use as Part model</Button> : '—'},
        ]}
        actions={source => <Menu label={'More actions for ' + source.model + ' model'} items={[
          {label: 'Open analysis', onSelect: () => {const run = runs.find(r => r.id === source.run_id); if (run) navigate(resultUrl(run));}},
          ...(source.can_duration ? [{label: 'Plan test duration', disabled: !!busy, onSelect: () => void linked(source, 'model_duration')}] : []),
          ...(source.can_maintenance ? [{label: 'Plan maintenance', disabled: !!busy, onSelect: () => void linked(source, 'model_maintenance')}] : []),
        ]}/>}/>}
  </Panel>;
}

const STATES = [{id: 'warm', name: 'Warm', data: 'warm standby'}, {id: 'cold', name: 'Cold', data: 'cold standby'}, {id: 'off', name: 'Off', data: 'off'}] as const;
type StateDraft = {kind: '' | 'estimate' | 'fit'; estimate: string; basis: string; fit: string};
const draftOf = (model: StateModel | undefined): StateDraft => !model ? {kind: '', estimate: '', basis: '', fit: ''}
  : 'estimate' in model ? {kind: 'estimate', estimate: String(model.estimate), basis: model.basis, fit: ''}
  : {kind: 'fit', estimate: '', basis: '', fit: model.reference.run_id + '/' + model.reference.model};

/** How the part degrades while warm, cold or off, used by modes that put it in that state. */
function StateModels({project, revision, runs, partId, onSaved}: {project: Project; revision: number; runs: SavedRun[]; partId: string; onSaved: () => unknown}) {
  const part = project.parts.find(p => p.id === partId);
  const [sources, setSources] = useState<Source[]>([]);
  const [drafts, setDrafts] = useState<Record<string, StateDraft>>({});
  const [busy, setBusy] = useState(''), [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    void apiFetch('/api/models').then(async response => {const data = await response.json(); if (response.ok && active) setSources(data.sources);});
    return () => {active = false;};
  }, [project.id, runs.length]);
  const models = part?.state_models || {};
  // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on a signature of the inputs it reads
  useEffect(() => setDrafts(Object.fromEntries(STATES.map(state => [state.id, draftOf(models[state.id])]))), [JSON.stringify(models)]);
  async function save(state: 'warm' | 'cold' | 'off') {
    const draft = drafts[state];
    const [run_id, ...model] = draft.fit.split('/');
    const value = draft.kind === 'estimate' ? {estimate: Number(draft.estimate), basis: draft.basis}
      : draft.kind === 'fit' ? {reference: {run_id, model: model.join('/')}} : null;
    setBusy(state); setError('');
    try {
      const response = await apiFetch('/api/models/state', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: crypto.randomUUID(), part_id: partId, state, value, expected_revision: revision})});
      const data = await response.json(); if (!response.ok) throw new Error(data.error);
      await onSaved();
    } catch (failure) {setError((failure as Error).message);} finally {setBusy('');}
  }
  return <Panel title="State models">
    {error && <Banner tone="danger" title="The state model could not be saved.">{error}</Banner>}
    {STATES.map(state => {
      const draft = drafts[state.id] || draftOf(undefined);
      const set = (patch: Partial<StateDraft>) => setDrafts({...drafts, [state.id]: {...draft, ...patch}});
      const fits = sources.filter(source => source.owner_id === partId && source.condition === state.id && source.can_pin);
      const unchanged = JSON.stringify(draft) === JSON.stringify(draftOf(models[state.id]));
      return <form key={state.id} className="ws-state-model" aria-label={state.name + ' model'} onSubmit={event => {event.preventDefault(); void save(state.id);}}>
        <Field label={state.name}><Select value={draft.kind} onChange={event => set({kind: event.target.value as StateDraft['kind']})} options={[
          {value: '', label: 'Not set'}, {value: 'estimate', label: 'Estimate'}, {value: 'fit', label: 'Fitted from ' + state.data + ' data'}]}/></Field>
        {draft.kind === 'estimate' && <>
          <Field label="Multiplier on the operating rate" hint="0 is no degradation, 1 the same as operating."><TextInput type="number" min={0} max={1} step="any" required value={draft.estimate} onChange={event => set({estimate: event.target.value})}/></Field>
          <Field label="Basis"><TextInput required maxLength={500} value={draft.basis} placeholder="e.g. engineering judgment, similar units" onChange={event => set({basis: event.target.value})}/></Field>
        </>}
        {draft.kind === 'fit' && <Field label="Model" hint={fits.length ? undefined : `Mark a Life Data or ALT analysis of this part as ${state.data} data, then save a result.`}>
          <Select value={draft.fit} required onChange={event => set({fit: event.target.value})} options={[{value: '', label: 'Choose a saved model'}, ...fits.map(source => ({value: source.run_id + '/' + source.model, label: source.model + ' · ' + source.name + ' · ' + formatDate(source.created_at)}))]}/>
        </Field>}
        <Button type="submit" disabled={unchanged || busy === state.id}>Save {state.name.toLowerCase()} model</Button>
      </form>;
    })}
  </Panel>;
}

function PartOverview({project, revision, runs, workspace, partId, onSaved}: {project: Project; revision: number; runs: SavedRun[]; workspace?: Workspace; partId: string; onSaved: () => unknown}) {
  const part = project.parts.find(p => p.id === partId)!;
  const rows = failureRows(workspace, project, partId);
  const owned = runsFor(runs, partId);
  const studies = studiesFor(project, runs, partId);
  const datasets = datasetsFor(project, partId);
  const selectedRun = runs.find(run => run.id === part.model?.run_id);
  const go = (tab: ItemTab) => navigate(itemUrl(partId, tab));
  const attention = openHighRows(rows);
  return <div className="ws-overview">
    {attention.length > 0 && <Banner tone="warning" title={`${attention.length} high-criticality ${attention.length === 1 ? 'entry has' : 'entries have'} no evidence yet.`} action={<Button onClick={() => navigate(itemUrl(partId, 'fmea', {row: attention[0].id, kind: attention[0].kind}))}>Review {attention[0].id}</Button>}/>}
    <div className="ws-stats">
      <Stat label="Selected model" value={part.model ? String(part.model.model) : 'None'} detail={selectedRun ? (selectedRun.analysis_name || 'Life Data') + ' · ' + formatDate(selectedRun.created_at) : 'Choose one under Saved models'}/>
      <Stat label="Saved results" value={owned.length} detail={`${studies.length} ${studies.length === 1 ? 'study' : 'studies'}`} onOpen={() => go('analyses')}/>
      <Stat label="FMEA rows" value={workspace ? rows.length : '—'} detail={workspace ? `${rows.filter(row => criticality(row) === 'High').length} high criticality` : 'Loading…'} onOpen={() => go('fmea')}/>
      <Stat label="Datasets" value={datasets.length} detail="Owned by this part" onOpen={() => go('data')}/>
    </div>
    <Panel title="Failure modes and evidence" flush><FailureModeTable rows={rows} workspace={workspace} itemId={partId}/></Panel>
    <RecentResults runs={owned} itemId={partId}/>
    <PartModels project={project} revision={revision} runs={runs} partId={partId} onSaved={onSaved}/>
    <StateModels project={project} revision={revision} runs={runs} partId={partId} onSaved={onSaved}/>
  </div>;
}

function SystemOverview({project, runs, workspace, systemId, onOpenItem}: {project: Project; runs: SavedRun[]; workspace?: Workspace; systemId: string; onOpenItem: (id: string) => void}) {
  const design = latestDesign(runs, systemId);
  const instances = installedParts(runs, systemId);
  const unique = [...new Set(instances)].map(id => project.parts.find(part => part.id === id)).filter(part => !!part);
  const rows = failureRows(workspace, project, systemId);
  const attention = openHighRows(rows);
  const result = design?.run.result as {reliability?: string | number; target?: string | number; unit?: string} | undefined;
  const reliability = result?.reliability !== undefined ? (Number(result.reliability) * 100).toFixed(1) + ' %' : '—';
  const nodeParts = new Map<string, string>();
  const walk = (node: DesignNode) => {if (node.kind === 'part' && node.id && node.part_id) nodeParts.set(node.id, node.part_id); node.children?.forEach(walk);};
  if (design) walk(design.tree);
  const openDesign = () => navigate(itemUrl(systemId, 'reliability', {run: design?.run.id}));
  return <div className="ws-overview">
    <div className="ws-stats">
      <Stat label="Latest design" value={reliability} detail={design ? `${design.run.analysis_name || 'System reliability'} · at ${typeof result?.target === 'number' ? Number(result.target.toPrecision(4)) : '—'} ${result?.unit ?? ''}` : 'No saved design yet'} onOpen={design ? openDesign : undefined}/>
      <Stat label="Installed parts" value={unique.length} detail={`${instances.length} ${instances.length === 1 ? 'instance' : 'instances'}`}/>
      <Stat label="Parts without a model" value={unique.filter(part => !part.model).length} detail="Needed before the system can be calculated"/>
      <Stat label="FMEA rows" value={workspace ? rows.length : '—'} detail={workspace ? `${attention.length} high without evidence` : 'Loading…'} onOpen={() => navigate(itemUrl(systemId, 'fmea'))}/>
    </div>
    {design ? <Panel title="Block diagram" description={`${design.run.analysis_name || 'Latest design'} · ${ruleLabel(design.tree)} · saved ${formatDate(design.run.created_at)}`}>
      <SystemDiagram tree={design.tree as never} selected="" runId={design.run.id} onUncertainty={() => {}} onSelect={id => {const partId = nodeParts.get(id); if (partId) onOpenItem(partId);}}/>
    </Panel> : <EmptyState title="No saved design yet" action={<Button variant="primary" onClick={() => navigate(itemUrl(systemId, 'diagram'))}>Create a system design</Button>}/>}
    {unique.length > 0 && <Panel title="Installed parts" flush>
      <DataTable label="Installed parts" rows={unique} rowKey={part => part.id} onOpen={part => onOpenItem(part.id)}
        columns={[
          {key: 'name', header: 'Part', cell: part => <>{part.name}<div className="ws-cell-sub">{part.number}</div></>},
          {key: 'instances', header: 'Instances', cell: part => instances.filter(id => id === part.id).length, align: 'end'},
          {key: 'model', header: 'Model', cell: part => part.model ? <Badge tone="success">{String(part.model.model)}</Badge> : <Badge tone="warning">No model</Badge>},
          {key: 'attention', header: 'Open high rows', cell: part => openHighRows(failureRows(workspace, project, part.id)).length || '—', align: 'end'},
        ]}/>
    </Panel>}
    <SystemMissions project={project} runs={runs} systemId={systemId}/>
    <Panel title="Needs attention" flush>
      <FailureModeTable rows={attention} workspace={workspace} itemId={systemId} showItem/>
    </Panel>
  </div>;
}

/** Every active mission with this System's newest result for it and whether that meets the mission's requirement. */
function SystemMissions({project, runs, systemId}: {project: Project; runs: SavedRun[]; systemId: string}) {
  const missions = (project.missions || []).filter(mission => !mission.archived);
  if (!missions.length) return null;
  const latest = (mission: ProjectMission) => latestByOwner(missionRuns(runs, mission.id)).get(systemId);
  const percent = (value: unknown) => typeof value === 'number' ? (value * 100).toPrecision(4) + '%' : '—';
  return <Panel title="Missions" flush>
    <DataTable<ProjectMission> label="Missions for this System" rows={missions} rowKey={mission => mission.id}
      onOpen={mission => {const run = latest(mission); navigate(run ? resultUrl(run) : missionUrl(mission.id));}}
      columns={[
        {key: 'mission', header: 'Mission', cell: mission => <>{mission.name}<div className="ws-cell-sub">{mission.number}</div></>},
        {key: 'required', header: 'Required', cell: mission => percent(mission.requirement?.reliability), align: 'end'},
        {key: 'reliability', header: 'Latest result', cell: mission => {const run = latest(mission); return run ? percent(run.result.reliability) : <span className="ws-muted">Not evaluated</span>;}, align: 'end'},
        {key: 'status', header: 'Requirement', cell: mission => statusBadge(meetsRequirement(latest(mission), mission))},
        {key: 'version', header: 'Mission version', cell: mission => {const run = latest(mission); if (!run) return '—'; const version = runMissionVersion(run); return version === mission.version ? 'Current' : <Badge tone="warning">{'v' + (version ?? '?')}</Badge>;}},
      ]}/>
  </Panel>;
}

/** The Overview tab for a Part or System. */
export default function ItemOverview({project, revision, runs, workspace, itemId, onSaved, onOpenItem}: {project: Project; revision: number; runs: SavedRun[]; workspace?: Workspace; itemId: string; onSaved: () => unknown; onOpenItem: (id: string) => void}) {
  if (project.parts.some(part => part.id === itemId)) return <PartOverview project={project} revision={revision} runs={runs} workspace={workspace} partId={itemId} onSaved={onSaved}/>;
  if (project.systems.some(system => system.id === itemId)) return <SystemOverview project={project} runs={runs} workspace={workspace} systemId={itemId} onOpenItem={onOpenItem}/>;
  return <Banner tone="danger" title="This Part or System is no longer in the project."/>;
}
