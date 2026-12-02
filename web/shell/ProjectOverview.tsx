import {useState} from 'react';
import {apiFetch} from '../api';
import type {Project, SavedRun} from '../../services/project-api/store';
import type {Workspace} from '../../packages/fmea-domain/schema';
import {Actions, Badge, Banner, Button, Checkbox, DataTable, EmptyState, Field, Panel, TextInput} from '../ui';
import {failureRows, openHighRows, type Item} from './itemData';

type Draft = {name: string; number: string; revision: string; description: string};
const blank: Draft = {name: '', number: '', revision: '', description: ''};

function EntityList({kind, project, revision, runs, workspace, onOpen, onSaved}: {
  kind: 'part' | 'system'; project: Project; revision: number; runs: SavedRun[]; workspace?: Workspace; onOpen: (id: string) => void; onSaved: () => unknown;
}) {
  const [query, setQuery] = useState('');
  const [archived, setArchived] = useState(false);
  const [draft, setDraft] = useState<Draft>();
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const label = kind === 'part' ? 'Part' : 'System';
  const items: Item[] = (kind === 'part' ? project.parts : project.systems)
    .filter(item => (archived || !item.archived) && `${item.name} ${item.number} ${item.revision}`.toLowerCase().includes(query.trim().toLowerCase()))
    .sort((a, b) => (a.number || a.name).localeCompare(b.number || b.name, undefined, {numeric: true}));
  async function create() {
    if (!draft) return;
    setBusy(true); setError('');
    try {
      const response = await apiFetch('/api/entities', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: crypto.randomUUID(), kind, entity_id: crypto.randomUUID(), expected_revision: revision, values: {...draft, archived: false}})});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error);
      setDraft(undefined);
      await onSaved();
    } catch (failure) {setError((failure as Error).message);} finally {setBusy(false);}
  }
  return <Panel title={kind === 'part' ? 'Parts' : 'Systems'} actions={!draft && <Button onClick={() => {setDraft(blank); setError('');}}>New {label}</Button>} flush>
    {draft && <form className="ws-panel-pad ws-inline-form" aria-label={'New ' + label} onSubmit={event => {event.preventDefault(); void create();}}>
      <div className="ws-form-grid">
        <Field label="Name"><TextInput required autoFocus maxLength={100} value={draft.name} onChange={event => setDraft({...draft, name: event.target.value})}/></Field>
        <Field label="Number"><TextInput maxLength={100} value={draft.number} onChange={event => setDraft({...draft, number: event.target.value})}/></Field>
        <Field label="Revision"><TextInput maxLength={100} value={draft.revision} onChange={event => setDraft({...draft, revision: event.target.value})}/></Field>
        <Field label="Description"><TextInput maxLength={2000} value={draft.description} onChange={event => setDraft({...draft, description: event.target.value})}/></Field>
      </div>
      <Actions><Button type="submit" variant="primary" disabled={busy}>{busy ? 'Saving…' : 'Create ' + label.toLowerCase()}</Button><Button onClick={() => setDraft(undefined)}>Cancel</Button></Actions>
      {error && <Banner tone="danger" title="Could not create.">{error}</Banner>}
    </form>}
    <div className="ws-panel-pad ws-filter-bar">
      <TextInput type="search" aria-label={'Search ' + kind + 's'} placeholder={'Search ' + kind + 's'} value={query} onChange={event => setQuery(event.target.value)}/>
      <Checkbox label="Include archived" checked={archived} onChange={event => setArchived(event.target.checked)}/>
    </div>
    <DataTable<Item> label={kind === 'part' ? 'Parts' : 'Systems'} rows={items} rowKey={item => item.id} onOpen={item => onOpen(item.id)}
      empty={<div className="ws-panel-empty"><EmptyState title={`No matching ${kind}s`}/></div>}
      columns={[
        {key: 'name', header: label, cell: item => <>{item.name}{item.archived && <> <Badge tone="warning">Archived</Badge></>}</>},
        {key: 'number', header: 'Number', cell: item => item.number || '—'},
        {key: 'revision', header: 'Revision', cell: item => item.revision || '—'},
        {key: 'results', header: 'Saved results', cell: item => runs.filter(run => run.owner.id === item.id).length, align: 'end'},
        {key: 'attention', header: 'Open high FMEA rows', cell: item => kind === 'part' ? openHighRows(failureRows(workspace, project, item.id)).length || '—' : '—', align: 'end'},
      ]}/>
  </Panel>;
}

/** The project's Parts & systems tab. */
export default function ProjectOverview(props: {project: Project; revision: number; runs: SavedRun[]; workspace?: Workspace; onOpen: (id: string) => void; onSaved: () => unknown}) {
  return <div className="ws-overview">
    <EntityList kind="system" {...props}/>
    <EntityList kind="part" {...props}/>
  </div>;
}
