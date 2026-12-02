import {useState} from 'react';
import type {MissionProfile, PartProfile, Project} from '../../services/project-api/store';
import {apiFetch} from '../api';
import {profileChoices} from '../analysis/mission';
import {adjustedRows, profileColumns} from '../analysis/partProfiles';
import {navigate, profilesUrl} from '../navigation';
import {Actions, Banner, Button, EmptyState, Panel, Select, TextInput} from '../ui';

type Adjust = NonNullable<PartProfile['adjust']>;
const same = (change?: {scale: number; offset: number}) => !change || change.scale === 1 && change.offset === 0;
const show = (value: unknown) => typeof value === 'number' ? String(Number(value.toPrecision(6))) : String(value ?? '');

/** Problems that stop the changes being saved. */
function issues(entries: PartProfile[], profiles: MissionProfile[]): string[] {
  return entries.flatMap(entry => {
    const name = profiles.find(profile => profile.id === entry.profile_id)?.name || 'A profile';
    return Object.entries(entry.adjust || {}).flatMap(([column, change]) => [
      ...(!Number.isFinite(change.scale) || change.scale < 0 ? [`${name} · ${column}: enter a scale of at least 0.`] : []),
      ...(!Number.isFinite(change.offset) ? [`${name} · ${column}: enter an offset.`] : []),
    ]);
  });
}

/**
 * How this Part runs each library profile: as the mission states it, adjusted (each column scaled then
 * offset), or replaced by another profile. Designs copy these when the part is placed.
 */
export default function PartProfiles({project, revision, partId, onSaved}: {project: Project; revision: number; partId: string; onSaved: () => unknown}) {
  const part = project.parts.find(entry => entry.id === partId);
  return part ? <Editor key={JSON.stringify(part.profiles || [])} project={project} revision={revision} partId={partId} saved={part.profiles || []} onSaved={onSaved}/> : null;
}

function Editor({project, revision, partId, saved, onSaved}: {project: Project; revision: number; partId: string; saved: PartProfile[]; onSaved: () => unknown}) {
  const [entries, setEntries] = useState(saved);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const profiles = profileChoices(project.profiles || []);
  const missions = (project.missions || []).filter(mission => !mission.archived);
  const usedIn = (id: string) => missions.flatMap(mission => mission.phases.filter(phase => phase.profile_id === id).map(phase => `${mission.name} · ${phase.name}`));
  const problems = issues(entries, profiles);
  const dirty = JSON.stringify(entries) !== JSON.stringify(saved);
  const entryOf = (id: string) => entries.find(entry => entry.profile_id === id);
  const put = (id: string, next?: PartProfile) => setEntries([...entries.filter(entry => entry.profile_id !== id), ...(next ? [next] : [])]
    .sort((a, b) => profiles.findIndex(p => p.id === a.profile_id) - profiles.findIndex(p => p.id === b.profile_id)));
  const choice = (entry?: PartProfile) => !entry ? '' : entry.replace ? 'replace:' + entry.replace : 'adjust';

  async function save() {
    setBusy(true); setError('');
    // Unchanged columns are left out; an adjustment with none left still records the choice.
    const values = entries.map(entry => entry.adjust ? {...entry, adjust: Object.fromEntries(Object.entries(entry.adjust).filter(([, change]) => !same(change)))} : entry);
    try {
      const response = await apiFetch('/api/entities', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({id: crypto.randomUUID(), kind: 'part', entity_id: partId, expected_revision: revision, values: {profiles: values}})});
      const value = await response.json();
      if (!response.ok) throw new Error(value.error || 'The profiles could not be saved.');
      await onSaved();
    } catch (failure) {setError((failure as Error).message);} finally {setBusy(false);}
  }

  const adjusted = entries.flatMap(entry => {
    const profile = entry.adjust && profiles.find(p => p.id === entry.profile_id);
    return profile ? [{entry, profile}] : [];
  });
  return <div className="ws-stack">
    <Panel title="Profiles" actions={<Actions>
      <Button onClick={() => navigate(profilesUrl())}>Profile library</Button>
      <Button variant="primary" disabled={!dirty || busy || problems.length > 0} onClick={() => void save()}>{busy ? 'Saving…' : 'Save profiles'}</Button>
      <Button disabled={!dirty || busy} onClick={() => setEntries(saved)}>Discard</Button>
    </Actions>} flush>
      {error && <div className="ws-panel-pad"><Banner tone="danger" title="The profiles could not be saved.">{error}</Banner></div>}
      {problems.length > 0 && <div className="ws-panel-pad"><Banner tone="warning" title="Fix these before saving."><ul className="ms-issues">{problems.map(problem => <li key={problem}>{problem}</li>)}</ul></Banner></div>}
      {profiles.length ? <div className="ms-table-wrap"><table className="ms-table" aria-label="Profiles for this part">
        <thead><tr><th>Profile</th><th>Used in</th><th>This part</th></tr></thead>
        <tbody>{profiles.map(profile => {
          const entry = entryOf(profile.id), uses = usedIn(profile.id);
          return <tr key={profile.id}>
            <td>{profile.name} <span className="ws-muted">v{profile.revision}</span></td>
            <td className="ws-muted">{uses.join(', ') || '—'}</td>
            <td><Select aria-label={profile.name + ' for this part'} value={choice(entry)} onChange={event => {
              const value = event.target.value;
              put(profile.id, !value ? undefined : value === 'adjust' ? {profile_id: profile.id, adjust: Object.fromEntries(profileColumns(profile).map(column => [column.name, {scale: 1, offset: 0}]))}
                : {profile_id: profile.id, replace: value.slice('replace:'.length)});
            }} options={[{value: '', label: 'As in the library'}, {value: 'adjust', label: 'Adjusted'},
              ...profiles.filter(other => other.id !== profile.id).map(other => ({value: 'replace:' + other.id, label: 'Replaced by ' + other.name}))]}/></td>
          </tr>;
        })}</tbody>
      </table></div> : <div className="ws-panel-empty"><EmptyState title="No profiles yet"/></div>}
    </Panel>
    {adjusted.map(({entry, profile}) => <Adjustment key={profile.id} profile={profile} adjust={entry.adjust!} onChange={adjust => put(profile.id, {profile_id: profile.id, adjust})}/>)}
  </div>;
}

function Adjustment({profile, adjust, onChange}: {profile: MissionProfile; adjust: Adjust; onChange: (adjust: Adjust) => void}) {
  const columns = profileColumns(profile);
  const rows = adjustedRows(profile, Object.fromEntries(Object.entries(adjust).filter(([, change]) => Number.isFinite(change.scale) && Number.isFinite(change.offset))));
  const number = (text: string) => text === '' ? NaN : Number(text);
  return <Panel title={profile.name + ' · adjusted'} flush>
    <div className="ms-table-wrap"><table className="ms-table ws-adjust-table" aria-label={profile.name + ' adjustment'}>
      <thead><tr><th>Column</th><th>Scale</th><th>Offset</th></tr></thead>
      <tbody>{columns.map(column => {
        const change = adjust[column.name] || {scale: 1, offset: 0};
        const set = (patch: Partial<typeof change>) => onChange({...adjust, [column.name]: {...change, ...patch}});
        return <tr key={column.key}>
          <td>{column.name} <span className="ws-muted">{column.unit}</span></td>
          <td><TextInput aria-label={`${profile.name} ${column.name} scale`} type="number" min={0} step="any" value={Number.isFinite(change.scale) ? change.scale : ''} onChange={event => set({scale: number(event.target.value)})}/></td>
          <td><TextInput aria-label={`${profile.name} ${column.name} offset`} type="number" step="any" value={Number.isFinite(change.offset) ? change.offset : ''} onChange={event => set({offset: number(event.target.value)})}/></td>
        </tr>;
      })}</tbody>
    </table></div>
    <div className="ms-table-wrap"><table className="ms-table" aria-label={profile.name + ' blocks for this part'}>
      <thead><tr><th>Block</th><th>Duration ({profile.unit})</th>{columns.map(column => <th key={column.key}>{column.name}</th>)}</tr></thead>
      <tbody>{profile.rows.map((row, i) => <tr key={i}>
        <td>{show(row.Block)}</td><td>{show(row.Duration)}</td>
        {columns.map(column => {
          const before = row[column.key] ?? (column.key === 'Duty' ? 1 : ''), after = rows[i][column.key] ?? before;
          return <td key={column.key}>{before === after ? show(after) : <><span className="ws-muted">{show(before)} →</span> {show(after)}</>}</td>;
        })}
      </tr>)}</tbody>
    </table></div>
  </Panel>;
}
