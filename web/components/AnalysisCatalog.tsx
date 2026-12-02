import {useRef, useState} from 'react';
import type {Project, Asset} from '../../services/project-api/store';
import type {Row} from '../../packages/fmea-domain/schema';
import {analysisMethods, type AnalysisMethod} from '../analysis-methods';
import {apiFetch} from '../api';
import {analysisUrl, navigate} from '../navigation';
import {Actions, Banner, Button, EmptyState, Field, Select, TextInput} from '../ui';

export default function AnalysisCatalog({project, row, scope = '', onSaved, onClose}: {
  project: Project; row?: Row; scope?: string; onSaved: () => unknown; onClose?: () => void;
}) {
  const [query, setQuery] = useState(new URLSearchParams(window.location.search).get('method') || '');
  const [selected, setSelected] = useState<AnalysisMethod>();
  const [ownerId, setOwnerId] = useState(scope);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const request = useRef<{key: string; id: string} | undefined>(undefined);
  const scopedPart = project.parts.some(part => part.id === scope && !part.archived);
  const scopedOwner = scopedPart || project.systems.some(system => system.id === scope && !system.archived);
  const methods = analysisMethods.filter(method => !(scopedPart && method.system) && `${method.name} ${method.group} ${method.description} ${method.aliases}`.toLowerCase().includes(query.toLowerCase()));
  const owners = (selected?.system ? project.systems : [...project.parts, ...project.systems]).filter(owner => !owner.archived);

  async function start(method: AnalysisMethod, owner: string) {
    setBusy(true); setError('');
    try {
      const key = [method.id, row?.id, row?.revision, owner].join('/');
      if (request.current?.key !== key) request.current = {key, id: crypto.randomUUID()};
      const id = request.current.id;
      const body = row ? {id, tool: method.id, rowId: row.id, rowRevision: row.revision} : {
        id: 'create-' + id, expected_version: 0,
        asset: {id, name: method.name, workspace: method.id, owner_id: owner, revision: 0},
      };
      const response = await apiFetch(row ? '/api/fmea/analyses' : '/api/assets/analyses', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
      });
      const value = await response.json() as {asset: Asset; error?: string};
      if (!response.ok) throw new Error(value.error || 'Could not create the analysis.');
      await onSaved();
      navigate(analysisUrl(value.asset));
    } catch (error) {setError((error as Error).message);}
    finally {setBusy(false);}
  }

  return <section className="ws-catalog" aria-label="Analysis method catalog">
    <div className="ws-catalog-head">
      <h2>{row ? 'Run analysis for ' + row.id : 'New analysis'}</h2>
      {onClose && <Button onClick={onClose}>Close</Button>}
    </div>
    <TextInput type="search" aria-label="Find an analysis method" placeholder="Find a method · Weibull, ALT, fatigue…" value={query} onChange={event => setQuery(event.target.value)}/>
    {error && <Banner tone="danger" title="Could not start the analysis.">{error}</Banner>}
    {selected && !row && <form onSubmit={event => {event.preventDefault(); void start(selected, ownerId);}} className="ws-item-editor" aria-label={'Start ' + selected.name}>
      <div className="ws-form-grid">
        <Field label={selected.system ? 'System' : 'Part / System'} hint={'Who owns the new ' + selected.name + ' study.'}>
          <Select value={ownerId} required onChange={event => setOwnerId(event.target.value)} options={[{value: '', label: 'Choose an owner'}, ...owners.map(owner => ({value: owner.id, label: owner.number + ' · ' + owner.name}))]}/>
        </Field>
      </div>
      <Actions><Button type="submit" variant="primary" disabled={busy || !owners.some(owner => owner.id === ownerId)}>Create {selected.name} study</Button><Button onClick={() => setSelected(undefined)}>Cancel</Button></Actions>
    </form>}
    {busy && <p role="status" className="ws-muted">Opening analysis…</p>}
    {[...new Set(methods.map(method => method.group))].map(group => <section key={group} className="ws-catalog-group">
      <h3>{group}</h3><div className="ws-method-grid">{methods.filter(method => method.group === group).map(method => <button type="button" className="ws-method" key={method.id} disabled={busy} onClick={() => {
        if (row) void start(method, project.fmea.family_parts[row.familyId || '']);
        else if (scopedOwner) void start(method, scope);
        else {setSelected(method); if (method.system && !project.systems.some(system => system.id === ownerId)) setOwnerId('');}
      }}><strong>{method.name}</strong><span>{method.description}</span></button>)}</div>
    </section>)}
    {!methods.length && <EmptyState title="No matching methods">Try a method name or an engineering term such as Weibull, MTBF or fatigue.</EmptyState>}
  </section>;
}
