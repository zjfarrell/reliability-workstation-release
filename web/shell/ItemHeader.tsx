import {useState} from 'react';
import {apiFetch} from '../api';
import type {Project} from '../../services/project-api/store';
import {Actions, Badge, Banner, Button, Field, Menu, RecordLink, TextInput} from '../ui';
import type {Item} from './itemData';

type Draft = {name: string; number: string; revision: string; description: string};

/** Name, identity and where-used for the selected item, with its edit and archive actions. */
export default function ItemHeader({project, revision, item, kind, usedIn, onOpen, onSaved}: {
  project: Project; revision: number; item?: Item; kind: 'part' | 'system' | 'mission' | 'project'; usedIn: Item[]; onOpen: (id: string) => void; onSaved: () => unknown;
}) {
  const [draft, setDraft] = useState<Draft>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function save(values: Draft & {archived: boolean}) {
    if (!item || kind === 'project') return;
    setBusy(true); setError('');
    try {
      const response = await apiFetch('/api/entities', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: crypto.randomUUID(), kind, entity_id: item.id, expected_revision: revision, values})});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error);
      setDraft(undefined);
      await onSaved();
    } catch (failure) {setError((failure as Error).message);} finally {setBusy(false);}
  }
  const current = item ? {name: item.name, number: item.number, revision: item.revision, description: item.description || ''} : undefined;

  return <header className="ws-item-header">
    <div className="ws-item-title">
      <h1>{item?.name || project.name}</h1>
      {item?.number && <span className="ws-item-number">{item.number}</span>}
      <Badge tone="info">{kind === 'project' ? 'Project' : kind === 'system' ? 'System' : kind === 'mission' ? 'Mission' : 'Part'}</Badge>
      {item?.revision && <span className="ws-item-meta">Rev {item.revision}</span>}
      {item?.archived && <Badge tone="warning">Archived</Badge>}
      {usedIn.length > 0 && <span className="ws-item-meta">Used in {usedIn.map(system => <RecordLink key={system.id} onClick={() => onOpen(system.id)}>{system.number || system.name}</RecordLink>)}</span>}
      {item && current && !draft && <div className="ws-item-actions">
        <Button onClick={() => {setDraft(current); setError('');}}>Edit details</Button>
        <Menu label={'More actions for ' + item.name} items={[{label: item.archived ? 'Restore' : 'Archive', danger: !item.archived, disabled: busy, onSelect: () => void save({...current, archived: !item.archived})}]}/>
      </div>}
    </div>
    {item?.description && !draft && <p className="ws-item-description">{item.description}</p>}
    {draft && item && <form className="ws-item-editor" onSubmit={event => {event.preventDefault(); void save({...draft, archived: !!item.archived});}}>
      <div className="ws-form-grid">
        <Field label="Name"><TextInput required maxLength={100} value={draft.name} onChange={event => setDraft({...draft, name: event.target.value})}/></Field>
        <Field label="Number"><TextInput maxLength={100} value={draft.number} onChange={event => setDraft({...draft, number: event.target.value})}/></Field>
        <Field label="Revision"><TextInput maxLength={100} value={draft.revision} onChange={event => setDraft({...draft, revision: event.target.value})}/></Field>
        <Field label="Description"><TextInput maxLength={2000} value={draft.description} onChange={event => setDraft({...draft, description: event.target.value})}/></Field>
      </div>
      <Actions><Button type="submit" variant="primary" disabled={busy}>{busy ? 'Saving…' : 'Save'}</Button><Button onClick={() => setDraft(undefined)}>Cancel</Button></Actions>
    </form>}
    {error && <Banner tone="danger" title="Could not save.">{error}</Banner>}
  </header>;
}
