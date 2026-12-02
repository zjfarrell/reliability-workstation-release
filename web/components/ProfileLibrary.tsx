import {useEffect, useState} from 'react';
import {Plus} from 'lucide-react';
import type {MissionProfile, Project} from '../../services/project-api/store';
import {apiFetch} from '../api';
import {profileChoices} from '../analysis/mission';
import {Actions, Badge, Banner, Button, DataTable, EmptyState, Panel} from '../ui';
import ProfileEditor, {type ProfileConfig} from './ProfileEditor';

let config: Promise<ProfileConfig> | undefined;
function profileConfig() {
  config ??= apiFetch('/api/tools').then(async response => {
    const value = await response.json();
    if (!response.ok) throw new Error(value.error || 'Request failed.');
    const tool = value.tools.find((entry: {id: string}) => entry.id === 'mission');
    if (!tool?.mission) throw new Error('Profiles are unavailable.');
    return tool.mission as ProfileConfig;
  });
  config.catch(() => {config = undefined;});
  return config;
}

const blankProfile = (): MissionProfile => ({id: 'profile-' + crypto.randomUUID(), revision: 1, name: 'New profile', unit: 'hours', channels: [], rows: [{Block: 'Block 1', Duration: 1, Duty: 1}], draft: true});

/** The project's profile library: shared, versioned duty and environment profiles that mission phases repeat. */
export default function ProfileLibrary({project, onSaved}: {project: Project; onSaved: () => unknown}) {
  const [settings, setSettings] = useState<ProfileConfig>();
  const [draft, setDraft] = useState<MissionProfile>();
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  useEffect(() => {void profileConfig().then(setSettings).catch(failure => setError((failure as Error).message));}, []);
  const profiles = project.profiles || [], latest = profileChoices(profiles);
  const missions = (project.missions || []).filter(mission => !mission.archived);
  const usedBy = (id: string) => missions.filter(mission => mission.phases.some(phase => phase.profile_id === id));
  const parts = project.parts.filter(part => !part.archived);
  const partUses = (id: string) => parts.flatMap(part => (part.profiles || []).flatMap(entry =>
    entry.profile_id === id ? [`${part.name} (${entry.replace ? 'replaced' : 'adjusted'})`] : entry.replace === id ? [`${part.name} (replacement)`] : []));
  const saved = draft && latest.find(profile => profile.id === draft.id);

  async function save() {
    if (!draft) return;
    setBusy(true); setError('');
    try {
      const response = await apiFetch('/api/profiles', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({id: crypto.randomUUID(), profile: draft, expected_version: saved?.revision || 0})});
      const value = await response.json();
      if (!response.ok) throw new Error(value.error || 'The profile could not be saved.');
      setDraft(value.profile); await onSaved();
    } catch (failure) {setError((failure as Error).message);} finally {setBusy(false);}
  }

  return <div className="ws-stack">
    <Panel title="Profile library" actions={<Button variant="primary" icon={<Plus size={14} aria-hidden/>} onClick={() => setDraft(blankProfile())}>New profile</Button>} flush>
      <DataTable<MissionProfile> label="Profiles" rows={latest} rowKey={profile => profile.id} onOpen={profile => {setDraft(structuredClone(profile)); setError('');}}
        empty={<div className="ws-panel-empty"><EmptyState title="No profiles yet"/></div>}
        columns={[
          {key: 'name', header: 'Profile', cell: profile => <>{profile.name}{draft?.id === profile.id && <> <Badge tone="info">Open</Badge></>}</>},
          {key: 'unit', header: 'Time unit', cell: profile => profile.unit},
          {key: 'blocks', header: 'Blocks', cell: profile => profile.rows.length, align: 'end'},
          {key: 'channels', header: 'Stresses', cell: profile => profile.channels.map(channel => channel.name).join(', ') || '—'},
          {key: 'version', header: 'Version', cell: profile => 'v' + profile.revision, align: 'end'},
          {key: 'used', header: 'Used by', cell: profile => [...usedBy(profile.id).map(mission => mission.name), ...partUses(profile.id)].join(', ') || '—'},
        ]}/>
    </Panel>
    {error && <Banner tone="danger" title="Something went wrong.">{error}</Banner>}
    {draft && settings && <Panel title={saved ? `${draft.name || 'Profile'} · v${saved.revision}${draft.draft ? ' · unsaved changes' : ''}` : 'New profile'}
      actions={<Actions>
        <Button variant="primary" disabled={busy || !draft.draft} onClick={() => void save()}>{busy ? 'Saving…' : saved ? 'Save new version' : 'Save profile'}</Button>
        {saved && <Button disabled={busy} onClick={() => setDraft({...structuredClone(draft), id: 'profile-' + crypto.randomUUID(), revision: 1, name: draft.name + ' copy', draft: true})}>Duplicate</Button>}
        <Button disabled={busy} onClick={() => setDraft(undefined)}>Close</Button>
      </Actions>}>
      {saved && usedBy(saved.id).length > 0 && <p className="ws-muted">Used in {usedBy(saved.id).flatMap(mission => mission.phases.filter(phase => phase.profile_id === saved.id).map(phase => `${mission.name} · ${phase.name}`)).join(', ')}</p>}
      <ProfileEditor profile={draft} config={settings} onChange={setDraft} disabled={busy}/>
    </Panel>}
  </div>;
}
