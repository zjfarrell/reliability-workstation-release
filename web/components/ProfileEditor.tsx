import {useState} from 'react';
import type {MissionProfile} from '../../services/project-api/store';
import {apiFetch} from '../api';
import {Banner, Button, Field, Select, TextInput} from '../ui';
import DatasetEditor, {type DataRow} from './DatasetEditor';

/** What the profile editor needs from the Mission Profiles tool: physical column types and convertible time units. */
export type ProfileConfig = {column_types: Record<string, string[]>; hours: Record<string, number>};

/**
 * A profile's name, time unit, physical channels and blocks. Unit changes and channel edits run on the
 * server so values are converted, not relabeled.
 */
export default function ProfileEditor({profile, config, onChange, disabled = false}: {profile: MissionProfile; config: ProfileConfig; onChange: (profile: MissionProfile) => void; disabled?: boolean}) {
  const [kind, setKind] = useState('Temperature'), [unit, setUnit] = useState(config.column_types.Temperature?.[0] || '');
  const [name, setName] = useState('Temperature'), [role, setRole] = useState('stress'), [custom, setCustom] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const edit = (next: MissionProfile) => onChange({...next, draft: true});
  async function transform(operation: object) {
    setBusy(true); setError('');
    try {
      const response = await apiFetch('/api/profiles/transform', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({profile, ...operation})});
      const value = await response.json();
      if (!response.ok) throw new Error(value.error || 'The profile could not be changed.');
      edit(value.profile);
    } catch (failure) {setError((failure as Error).message);} finally {setBusy(false);}
  }
  const columns = ['Block', 'Duration', 'Duty', ...profile.channels.map((_, i) => 'Stress' + (i + 1))];
  const labels = Object.fromEntries(profile.channels.map((channel, i) => ['Stress' + (i + 1), `${channel.name} (${channel.custom_unit || channel.unit})`]));
  const off = disabled || busy;
  return <div className="ws-profile-editor">
    {error && <Banner tone="danger" title="The profile could not be changed.">{error}</Banner>}
    <div className="ws-form-grid">
      <Field label="Profile name"><TextInput maxLength={100} disabled={off} value={profile.name} onChange={event => edit({...profile, name: event.target.value})}/></Field>
      <Field label="Time unit"><Select disabled={off} value={profile.unit} onChange={event => void transform({operation: 'time_unit', unit: event.target.value})}
        options={(profile.unit in config.hours ? Object.keys(config.hours) : [profile.unit]).map(value => ({value, label: value}))}/></Field>
      {profile.channels.map((channel, index) => <Field key={index} label={channel.name + ' unit'}>
        <div className="ws-inline-row">
          <Select disabled={off} value={channel.unit} onChange={event => void transform({operation: 'channel_unit', index, unit: event.target.value})}
            options={(config.column_types[channel.type] || [channel.unit]).map(value => ({value, label: value}))}/>
          <Button disabled={off} onClick={() => void transform({operation: 'remove', index})}>Remove</Button>
        </div>
      </Field>)}
    </div>
    <fieldset disabled={off} className="ws-plain-fieldset">
      <DatasetEditor label="Profile blocks" columns={columns} labels={{Duration: `Duration (${profile.unit})`, Duty: 'Duty fraction', ...labels}} numeric={columns.filter(column => column !== 'Block')}
        rows={profile.rows.map(row => Object.fromEntries(Object.entries(row).map(([key, value]) => [key, value ?? ''])) as DataRow)} maxRows={500} reorder onChange={rows => edit({...profile, rows})}/>
    </fieldset>
    <div className="ws-form-grid ws-profile-channel">
      <Field label="Add a stress column"><Select disabled={off} value={kind} onChange={event => {const next = event.target.value; setKind(next); setUnit(config.column_types[next][0]); setName(next); setRole('stress');}}
        options={Object.keys(config.column_types).map(value => ({value, label: value}))}/></Field>
      <Field label="Column unit"><Select disabled={off} value={unit} onChange={event => setUnit(event.target.value)} options={(config.column_types[kind] || []).map(value => ({value, label: value}))}/></Field>
      <Field label="Column name"><TextInput disabled={off} maxLength={80} value={name} onChange={event => setName(event.target.value)}/></Field>
      {kind === 'Temperature' && <Field label="Temperature role"><Select disabled={off} value={role} onChange={event => setRole(event.target.value)} options={['stress', 'minimum', 'maximum'].map(value => ({value, label: value}))}/></Field>}
      {kind === 'Custom' && <Field label="Custom unit"><TextInput disabled={off} maxLength={40} value={custom} onChange={event => setCustom(event.target.value)}/></Field>}
      <div className="ws-field-action"><Button disabled={off} onClick={() => void transform({operation: 'add', kind, unit, name, role, custom_unit: custom})}>Add column</Button></div>
    </div>
  </div>;
}
