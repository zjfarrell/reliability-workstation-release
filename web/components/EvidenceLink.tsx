import {apiFetch} from '../api';
import {useEffect, useRef, useState} from 'react';
import type {Workspace} from '../../packages/fmea-domain/schema';
import {evidenceScope, scopeChanged} from '../../packages/fmea-domain/analysis-context';
import type {Project, SavedRun} from '../../services/project-api/store';
import {fmeaUrl, navigate} from '../navigation';

async function workspace(): Promise<Workspace> {
  const response = await apiFetch('/api/workspace');
  if (!response.ok) throw new Error('Could not load FMEA entries.');
  return response.json();
}

export default function EvidenceLink({run, project, onSaved, initialRowId, onLinked, saveResult}: {
  run: SavedRun;
  project: Project;
  onSaved: () => unknown;
  initialRowId?: string;
  onLinked?: () => void;
  saveResult?: () => Promise<SavedRun | undefined>;
}) {
  const [state, setState] = useState<Workspace>();
  const [rowId, setRowId] = useState(initialRowId || new URLSearchParams(window.location.search).get('fmeaRow') || run.fmea_origin?.rowId || '');
  const [model, setModel] = useState('');
  const [rationale, setRationale] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [linked, setLinked] = useState(false);
  const request = useRef<{key: string; id: string} | undefined>(undefined);
  const models = Object.keys(run.result.fits || {});
  const rows = state?.rows.filter(row => !row.retired && (
    project.fmea.family_parts[row.familyId || ''] === run.owner.id ||
    run.owner.kind === 'system' && run.owner.id === project.fmea.system_id
  )) || [];
  const row = rows.find(row => row.id === rowId);
  const originChanged = row && run.fmea_origin?.rowId === row.id && scopeChanged(run.fmea_origin.scope, row);

  async function reload() {
    try { setState(await workspace()); setMessage('Review the current entry, then attach the result.'); }
    catch (error) { setMessage((error as Error).message); }
  }
  useEffect(() => {
    let active = true;
    void workspace().then(value => {if (active) setState(value);}).catch(error => {if (active) setMessage(error.message);});
    return () => {active = false;};
  }, [run.id]);

  async function link() {
    if (!row || !state) return;
    setBusy(true); setMessage('');
    try {
      const saved = saveResult ? await saveResult() : run;
      if (!saved) throw new Error('Save the result before attaching evidence.');
      const current = await workspace();
      const target = current.rows.find(candidate => candidate.id === row.id && !candidate.retired);
      if (!target || scopeChanged(evidenceScope(row), target)) {
        setState(current);
        throw new Error('The entry changed. Review its current scope and applicability before attaching.');
      }
      const payload = {runId: saved.id, model, rowId, expectedRevision: current.revision, rationale};
      const key = JSON.stringify(payload);
      if (request.current?.key !== key) request.current = {key, id: crypto.randomUUID()};
      const response = await apiFetch('/api/evidence', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({...payload, id: request.current.id}),
      });
      const value = await response.json();
      if (!response.ok) throw new Error(value.error || 'Could not attach evidence.');
      setState(value); setLinked(true); setMessage('Evidence attached to ' + rowId + '.');
      await onSaved();
      onLinked?.();
    } catch (error) { setMessage((error as Error).message); }
    finally { setBusy(false); }
  }

  return <section className="evidence-link-form">
    <h3 className="section-heading">FMEA evidence</h3>
    <fieldset disabled={busy || linked}>
      <label>FMEA entry<select value={rowId} onChange={event => setRowId(event.target.value)}>
        <option value="">Choose an entry</option>
        {rows.map(row => <option key={row.id} value={row.id}>{row.id} · {row.values.failureMode || row.values.function || row.kind}</option>)}
      </select></label>
      {!rows.length && state && <p>No FMEA entries are associated with this result's Part or System.</p>}
      {row && <div className="evidence-target"><strong>{row.id} · {row.values.failureMode || row.values.function}</strong><p>{row.values.requirement}</p></div>}
      {originChanged && <p role="status">This entry's scope changed since the analysis started. Review applicability to the current requirement.</p>}
      {!!models.length && <label>Result to attach<select value={model} onChange={event => setModel(event.target.value)}>
        <option value="">Whole saved result</option>{models.map(name => <option key={name}>{name}</option>)}
      </select></label>}
      <label>Applicability to this entry<textarea value={rationale} maxLength={2000} onChange={event => setRationale(event.target.value)} rows={3}/></label>
      <div className="calculation-actions">
        <button className="button primary" disabled={!row || !rationale.trim()} onClick={() => void link()}>
          {busy ? 'Attaching…' : linked ? 'Attached' : saveResult ? 'Save result and attach to ' + (rowId || 'FMEA') : 'Attach evidence'}
        </button>
        <button className="button secondary" onClick={() => void reload()}>Refresh entries</button>
      </div>
    </fieldset>
    {message && <p role="status" className="evidence-link-message">{message}</p>}
    {row && <button className="text-button" onClick={() => navigate(fmeaUrl({rowId: row.id, kind: row.kind, partId: project.fmea.family_parts[row.familyId || '']}))}>Return to {row.id}</button>}
  </section>;
}
