import {useState} from 'react';
import {ArrowDown, ArrowUp, Plus, Trash2} from 'lucide-react';
import type {MissionPhase, Project, ProjectMission, SavedRun} from '../../services/project-api/store';
import {apiFetch} from '../api';
import {MAX_PHASES, UNITS, latestByOwner, meetsRequirement, missionRuns, nameKey, profileChoices, runMissionVersion, unitFactor} from '../analysis/mission';
import {itemUrl, navigate, profilesUrl, resultUrl} from '../navigation';
import ItemHeader from '../shell/ItemHeader';
import {Actions, Badge, Banner, Button, DataTable, EmptyState, Field, IconButton, Panel, Select, Stat, Tabs, TextInput} from '../ui';

type MissionTab = 'overview' | 'phases' | 'results';
const format = (value: number) => Number(value.toPrecision(6)).toLocaleString();
const percent = (value: unknown) => typeof value === 'number' ? (value * 100).toPrecision(4) + '%' : '—';
const years = (phases: MissionPhase[]) => phases.every(phase => unitFactor(phase.unit, 'years') !== undefined) ? phases.reduce((total, phase) => total + phase.duration * unitFactor(phase.unit, 'years')!, 0) : undefined;
const newPhase = (name: string, last?: MissionPhase): MissionPhase =>
  ({id: crypto.randomUUID(), name, duration: last?.duration || 1, unit: last?.unit || 'years', profile_id: null});

/** Problems that stop the phases being saved. */
function phaseIssues(phases: MissionPhase[]): string[] {
  return phases.flatMap((phase, i) => {
    const label = phase.name.trim() || `Phase ${i + 1}`;
    return [...(!phase.name.trim() ? [`Phase ${i + 1} needs a name.`] : []), ...(!(phase.duration > 0) ? [`${label}: enter a duration greater than zero.`] : [])];
  });
}

/**
 * A mission: an ordered timeline of phases any System can be evaluated for. Each phase repeats a profile
 * from the library and runs in a mode named after it, or one another phase names.
 */
export default function MissionPage({project, revision, runs, missionId, onSaved, onOpenItem}: {
  project: Project; revision: number; runs: SavedRun[]; missionId: string; onSaved: () => unknown; onOpenItem: (id: string) => void;
}) {
  const mission = (project.missions || []).find(entry => entry.id === missionId);
  const [tab, setTab] = useState<MissionTab>('overview');
  if (!mission) return <div className="ws-content"><Banner tone="warning" title="That mission is no longer in this project."/></div>;
  const results = missionRuns(runs, mission.id);
  return <>
    <ItemHeader project={project} revision={revision} item={mission} kind="mission" usedIn={[]} onOpen={onOpenItem} onSaved={onSaved}/>
    <div className="ws-tabs"><Tabs label={mission.name + ' views'} value={tab} onChange={setTab} items={[{id: 'overview', label: 'Overview'}, {id: 'phases', label: 'Phases', count: mission.phases.length}, {id: 'results', label: 'Results', count: results.length}]}/></div>
    <div className="ws-content">
      {tab === 'overview' && <Overview key={mission.id + ':' + (mission.requirement?.reliability ?? '')} mission={mission} project={project} revision={revision} results={results} onSaved={onSaved} onPhases={() => setTab('phases')}/>}
      {tab === 'phases' && <Phases key={mission.id + ':' + mission.version} mission={mission} project={project} revision={revision} onSaved={onSaved}/>}
      {tab === 'results' && <Results mission={mission} results={results}/>}
    </div>
  </>;
}

function Phases({mission, project, revision, onSaved}: {mission: ProjectMission; project: Project; revision: number; onSaved: () => unknown}) {
  const [phases, setPhases] = useState(mission.phases);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const dirty = JSON.stringify(phases) !== JSON.stringify(mission.phases), issues = phaseIssues(phases);
  const profiles = profileChoices(project.profiles || []);
  const update = (index: number, next: MissionPhase) => setPhases(phases.map((phase, i) => i === index ? next : phase));
  const move = (index: number, by: number) => {const next = [...phases]; const [phase] = next.splice(index, 1); next.splice(index + by, 0, phase); setPhases(next);};
  const length = years(phases);

  async function save() {
    setBusy(true); setError('');
    try {
      const response = await apiFetch('/api/entities', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({id: crypto.randomUUID(), kind: 'mission', entity_id: mission.id, expected_revision: revision, values: {phases}})});
      const value = await response.json();
      if (!response.ok) throw new Error(value.error || 'The phases could not be saved.');
      await onSaved();
    } catch (failure) {setError((failure as Error).message);} finally {setBusy(false);}
  }

  return <Panel title="Phases" description={length !== undefined && Number.isFinite(length) ? `Mission length ${format(length)} years` : undefined} actions={<Actions>
    <Button onClick={() => navigate(profilesUrl())}>Profile library</Button>
    <Button icon={<Plus size={14} aria-hidden/>} disabled={phases.length >= MAX_PHASES} onClick={() => setPhases([...phases, newPhase(`Phase ${phases.length + 1}`, phases.at(-1))])}>Add phase</Button>
    <Button variant="primary" disabled={!dirty || busy || issues.length > 0} onClick={() => void save()}>{busy ? 'Saving…' : 'Save phases'}</Button>
    <Button disabled={!dirty || busy} onClick={() => setPhases(mission.phases)}>Discard</Button>
  </Actions>} flush>
    {error && <div className="ws-panel-pad"><Banner tone="danger" title="The phases could not be saved.">{error}</Banner></div>}
    {issues.length > 0 && <div className="ws-panel-pad"><Banner tone="warning" title="Fix these before saving."><ul className="ms-issues">{issues.map(issue => <li key={issue}>{issue}</li>)}</ul></Banner></div>}
    {phases.length ? <div className="ms-table-wrap"><table className="ms-table" aria-label="Mission phases">
      <thead><tr><th>#</th><th>Phase</th><th>Duration</th><th>Unit</th><th>Profile</th><th>Mode</th><th><span className="ui-visually-hidden">Actions</span></th></tr></thead>
      <tbody>{phases.map((phase, i) => {
        const name = phase.name || 'Phase';
        // A phase runs in its own mode by default; it can share another phase's mode, or run in Nominal.
        const others = [...new Map(phases.filter((other, j) => j !== i && !other.mode && other.name.trim() && nameKey(other.name) !== nameKey(phase.name)).map(other => [nameKey(other.name), other.name.trim()])).values()];
        const modeOptions = [{value: '', label: `Own · ${phase.name.trim() || 'this phase'}`}, ...others.map(value => ({value, label: value})), {value: 'Nominal', label: 'Nominal'},
          ...(phase.mode && phase.mode !== 'Nominal' && !others.some(other => nameKey(other) === nameKey(phase.mode!)) ? [{value: phase.mode, label: phase.mode}] : [])];
        const missing = !!phase.profile_id && !profiles.some(profile => profile.id === phase.profile_id);
        return <tr key={phase.id}>
          <td>{i + 1}</td>
          <td><TextInput aria-label={`Phase ${i + 1} name`} maxLength={100} value={phase.name} onChange={event => update(i, {...phase, name: event.target.value})}/></td>
          <td><TextInput aria-label={`${name} duration`} type="number" min={0} step="any" value={Number.isFinite(phase.duration) ? phase.duration : ''} onChange={event => update(i, {...phase, duration: event.target.value === '' ? NaN : Number(event.target.value)})}/></td>
          <td><Select aria-label={`${name} unit`} value={phase.unit} onChange={event => update(i, {...phase, unit: event.target.value})} options={UNITS.map(value => ({value, label: value}))}/></td>
          <td><Select aria-label={`${name} profile`} value={phase.profile_id || ''} onChange={event => update(i, {...phase, profile_id: event.target.value || null})}
            options={[{value: '', label: 'Constant, duty 1'}, ...profiles.map(profile => ({value: profile.id, label: `${profile.name} · v${profile.revision}`})), ...(missing ? [{value: phase.profile_id!, label: 'Missing profile'}] : [])]}/></td>
          <td><Select aria-label={`${name} mode`} value={phase.mode || ''} onChange={event => {const {mode: _, ...rest} = phase; update(i, event.target.value ? {...rest, mode: event.target.value} : rest);}} options={modeOptions}/></td>
          <td className="ms-actions">
            <IconButton label={`Move ${name} earlier`} icon={<ArrowUp size={14} aria-hidden/>} disabled={i === 0} onClick={() => move(i, -1)}/>
            <IconButton label={`Move ${name} later`} icon={<ArrowDown size={14} aria-hidden/>} disabled={i === phases.length - 1} onClick={() => move(i, 1)}/>
            <IconButton label={`Remove ${name}`} icon={<Trash2 size={14} aria-hidden/>} onClick={() => setPhases(phases.filter((_, j) => j !== i))}/>
          </td>
        </tr>;
      })}</tbody>
    </table></div> : <div className="ws-panel-empty"><EmptyState title="No phases yet"/></div>}
  </Panel>;
}

/** The mission at a glance: its length and requirement, and the newest result for each System evaluated against it. */
function Overview({mission, project, revision, results, onSaved, onPhases}: {mission: ProjectMission; project: Project; revision: number; results: SavedRun[]; onSaved: () => unknown; onPhases: () => void}) {
  const required = mission.requirement?.reliability;
  const [text, setText] = useState(required === undefined ? '' : String(Number((required * 100).toPrecision(10))));
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const latest = [...latestByOwner(results).values()].sort((a, b) => (a.owner.name || '').localeCompare(b.owner.name || ''));
  const meeting = latest.filter(run => meetsRequirement(run, mission)).length;
  const length = years(mission.phases);
  const value = text.trim() === '' ? null : Number(text) / 100;
  const invalid = value !== null && !(value > 0 && value < 1);
  const changed = (value ?? undefined) !== required;
  const systems = new Set(project.systems.map(system => system.id));

  async function save(next: number | null) {
    setBusy(true); setError('');
    try {
      const response = await apiFetch('/api/entities', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({id: crypto.randomUUID(), kind: 'mission', entity_id: mission.id, expected_revision: revision, values: {requirement: next === null ? null : {reliability: next}}})});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'The requirement could not be saved.');
      await onSaved();
    } catch (failure) {setError((failure as Error).message);} finally {setBusy(false);}
  }

  return <div className="ws-overview">
    <div className="ws-stats">
      <Stat label="Mission length" value={length !== undefined ? format(length) + ' years' : '—'} detail={`${mission.phases.length} ${mission.phases.length === 1 ? 'phase' : 'phases'}`} onOpen={onPhases}/>
      <Stat label="Required reliability" value={required !== undefined ? percent(required) : 'None'} detail="Through the last phase"/>
      <Stat label="Systems evaluated" value={latest.length} detail={required !== undefined && latest.length ? `${meeting} of ${latest.length} meet the requirement` : `${results.length} saved ${results.length === 1 ? 'result' : 'results'}`}/>
      <Stat label="Version" value={'v' + mission.version} detail={`Revision ${mission.revision || '—'}`}/>
    </div>
    <Panel title="Requirement">
      {error && <Banner tone="danger" title="The requirement could not be saved.">{error}</Banner>}
      <form className="ws-inline-row ws-requirement" aria-label="Mission requirement" onSubmit={event => {event.preventDefault(); if (!invalid) void save(value);}}>
        <Field label="Required reliability (%)" error={invalid ? 'Enter a value between 0 and 100.' : undefined}>
          <TextInput type="number" min={0} max={100} step="any" value={text} placeholder="None" onChange={event => setText(event.target.value)}/>
        </Field>
        <Button type="submit" variant="primary" disabled={busy || invalid || !changed}>Save requirement</Button>
        {required !== undefined && <Button disabled={busy} onClick={() => {setText(''); void save(null);}}>Remove</Button>}
      </form>
    </Panel>
    <Panel title="Systems" flush>
      <DataTable<SavedRun> label="Systems evaluated for this mission" rows={latest} rowKey={run => run.owner.id} onOpen={run => navigate(resultUrl(run))}
        empty={<div className="ws-panel-empty"><EmptyState title="No System evaluated yet">Choose this mission on a System&apos;s System reliability tab.</EmptyState></div>}
        columns={[
          {key: 'system', header: 'System', cell: run => <>{systems.has(run.owner.id) ? <a href={itemUrl(run.owner.id, 'overview')} onClick={event => {event.preventDefault(); event.stopPropagation(); navigate(itemUrl(run.owner.id, 'overview'));}}>{run.owner.name || run.owner.id}</a> : run.owner.name || run.owner.id}<div className="ws-cell-sub">{run.analysis_name || 'System reliability'}</div></>},
          {key: 'reliability', header: 'Reliability', cell: run => percent(run.result.reliability), align: 'end'},
          {key: 'status', header: 'Requirement', cell: run => statusBadge(meetsRequirement(run, mission))},
          {key: 'version', header: 'Mission version', cell: run => versionCell(run, mission)},
          {key: 'saved', header: 'Saved', cell: run => new Date(run.created_at).toLocaleDateString()},
        ]}/>
    </Panel>
  </div>;
}

/** Whether a result meets the mission's requirement, as a badge. */
export function statusBadge(meets: boolean | undefined) {
  return meets === undefined ? '—' : meets ? <Badge tone="success">Meets</Badge> : <Badge tone="danger">Below</Badge>;
}
function versionCell(run: SavedRun, mission: ProjectMission) {
  const version = runMissionVersion(run);
  return version === mission.version ? 'Current' : <Badge tone="warning">{'v' + (version ?? '?')}</Badge>;
}

function Results({mission, results}: {mission: ProjectMission; results: SavedRun[]}) {
  return <Panel title="Results" flush>
    <DataTable<SavedRun> label="Results for this mission" rows={[...results].reverse()} rowKey={run => run.id} onOpen={run => navigate(resultUrl(run))}
      empty={<div className="ws-panel-empty"><EmptyState title="No results yet">Choose this mission on a System&apos;s System reliability tab.</EmptyState></div>}
      columns={[
        {key: 'system', header: 'System', cell: run => run.owner.name || run.owner.id},
        {key: 'analysis', header: 'Analysis', cell: run => run.analysis_name || 'System reliability'},
        {key: 'version', header: 'Mission version', cell: run => versionCell(run, mission)},
        {key: 'reliability', header: 'Reliability', cell: run => percent(run.result.reliability), align: 'end'},
        {key: 'status', header: 'Requirement', cell: run => statusBadge(meetsRequirement(run, mission))},
        {key: 'saved', header: 'Saved', cell: run => new Date(run.created_at).toLocaleDateString()},
      ]}/>
  </Panel>;
}
