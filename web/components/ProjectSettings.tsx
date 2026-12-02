import {useEffect, useState} from 'react';
import {apiFetch, apiUrl} from '../api';
import type {Project} from '../../services/project-api/store';
import {Actions, Banner, Button, Field, Panel, Select, TextInput} from '../ui';

/** Project name, revision history and backups. */
export default function ProjectSettings({project, revision, onSaved, onImported}: {project: Project; revision: number; onSaved: () => unknown; onImported: (id: string) => unknown}) {
  const [name, setName] = useState(project.name);
  const currentTop = project.top_system_id || project.fmea.system_id || '';
  const [top, setTop] = useState(currentTop);
  const activeSystems = project.systems.filter(system => !system.archived);
  const [versions, setVersions] = useState<{revision: number; description: string; at?: string}[]>([]);
  const [selected, setSelected] = useState(revision);
  const [file, setFile] = useState<File>();
  const [error, setError] = useState(''), [message, setMessage] = useState(''), [busy, setBusy] = useState(false);
  useEffect(() => {void apiFetch('/api/history').then(response => response.json()).then(value => setVersions(value.revisions)).catch(failure => setError(failure.message));}, [revision]);
  async function action(path: string, input: object, done: string) {
    setBusy(true); setError(''); setMessage('');
    try {
      const response = await apiFetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(input)});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error);
      await onSaved(); setMessage(done);
    } catch (failure) {setError((failure as Error).message);} finally {setBusy(false);}
  }
  async function loadBackup() {
    if (!file) return;
    setBusy(true); setError(''); setMessage('');
    try {
      const response = await apiFetch(file.name.toLowerCase().endsWith('.zip') ? '/api/projects/legacy-backup' : '/api/projects/backup', {method: 'POST', headers: {'Content-Type': 'application/octet-stream'}, body: file});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error);
      await onImported(data.project.id);
    } catch (failure) {setError((failure as Error).message);} finally {setBusy(false);}
  }
  return <div className="ws-overview ws-settings">
    {error && <Banner tone="danger" title="Something went wrong.">{error}</Banner>}
    {message && <Banner tone="success" title={message}/>}
    <Panel title="Project">
      <form className="ws-inline-form" onSubmit={event => {event.preventDefault(); void action('/api/entities', {id: crypto.randomUUID(), kind: 'project', entity_id: project.id, expected_revision: revision, values: {name}}, 'Project name saved.');}}>
        <Field label="Project name"><TextInput value={name} required maxLength={100} onChange={event => setName(event.target.value)}/></Field>
        <Actions><Button type="submit" variant="primary" disabled={busy || !name.trim() || name === project.name}>Save project name</Button></Actions>
      </form>
    </Panel>
    <Panel title="Top-level system">
      {activeSystems.length ? <form className="ws-inline-form" onSubmit={event => {event.preventDefault(); void action('/api/entities', {id: crypto.randomUUID(), kind: 'project', entity_id: project.id, expected_revision: revision, values: {top_system_id: top}}, 'Top-level system saved.');}}>
        <Field label="Top-level system"><Select value={top} onChange={event => setTop(event.target.value)} options={[...(top ? [] : [{value: '', label: 'Choose a System'}]), ...activeSystems.map(system => ({value: system.id, label: (system.number ? system.number + ' · ' : '') + system.name}))]}/></Field>
        <Actions><Button type="submit" variant="primary" disabled={busy || !top || top === currentTop}>Save top-level system</Button></Actions>
      </form> : <p>Create a System to choose the top-level system.</p>}
    </Panel>
    <Panel title="Project history" description={`Currently at revision ${revision}.`}>
      <Field label="Saved revision">
        <Select value={String(selected)} onChange={event => setSelected(Number(event.target.value))} options={[...versions].reverse().map(version => ({value: String(version.revision), label: `${version.revision} · ${version.description}${version.at ? ' · ' + new Date(version.at).toLocaleString() : ''}`}))}/>
      </Field>
      <Actions><Button disabled={busy || selected === revision} onClick={() => void action('/api/history/restore', {id: crypto.randomUUID(), revision: selected, expected_revision: revision}, 'Project inputs restored as a new revision.')}>Restore project inputs</Button></Actions>
    </Panel>
    <Panel title="Backup">
      <Actions><a className="ui-button ui-button-secondary" href={apiUrl('/api/export')}>Download complete project backup</a></Actions>
      <Field label="Workstation backup or Streamlit ZIP" hint="Up to 100 MB.">
        <input className="ws-file" type="file" accept=".xitdb,.zip" onChange={event => {const chosen = event.target.files?.[0]; if (chosen && chosen.size > 100_000_000) {setError('Use a backup up to 100 MB.'); setFile(undefined);} else setFile(chosen);}}/>
      </Field>
      <Actions><Button disabled={busy || !file} onClick={() => void loadBackup()}>Import as a separate project</Button></Actions>
    </Panel>
  </div>;
}
