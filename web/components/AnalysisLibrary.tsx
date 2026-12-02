import type {Row, Workspace} from '../../packages/fmea-domain/schema';
import {useState, useEffect} from 'react';
import {apiFetch} from '../api';
import type {Asset, Project, SavedRun} from '../../services/project-api/store';
import {analysisStudies, type AnalysisStudy} from '../analysis-studies';
import {methodName} from '../analysis-methods';
import {navigate, fmeaUrl} from '../navigation';
import {Actions, Banner, Button, Checkbox, DataTable, EmptyState, Field, Menu, RecordLink, Select, TextInput, type MenuItem} from '../ui';
import {formatDate} from '../shell/itemData';

/** One row per study: its latest result, linked FMEA entries and actions. Earlier results open from the row menu. */
export default function AnalysisLibrary({project, runs, scope, workspaces, onOpen, onRun, onSaved}: {project: Project; runs: SavedRun[]; scope?: string; workspaces?: string[]; onOpen: (asset: Asset) => void; onRun: (run: SavedRun) => void; onSaved: () => unknown}) {
  const [query, setQuery] = useState(''), [archived, setArchived] = useState(false), [error, setError] = useState('');
  const [draft, setDraft] = useState<Asset>();
  const [workspace, setWorkspace] = useState<Workspace>();
  useEffect(() => {
    let active = true;
    void apiFetch('/api/workspace').then(async response => {
      if (!response.ok) throw new Error('FMEA relationships could not be loaded.');
      const value = await response.json(); if (active) setWorkspace(value);
    }).catch(failure => {if (active) setError(failure.message);});
    return () => {active = false;};
  }, [project.id, runs.length]);
  const owners = [...project.parts, ...project.systems];
  const ownerName = (id: string) => owners.find(owner => owner.id === id)?.name || 'Unassigned';
  async function post(asset: Asset, expected: number) {
    const response = await apiFetch('/api/assets/analyses', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: crypto.randomUUID(), asset, expected_version: expected})});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    return data.asset as Asset;
  }
  async function saveDetails() {
    if (!draft) return;
    try {await post(draft, draft.revision); setDraft(undefined); await onSaved();} catch (failure) {setError((failure as Error).message);}
  }
  async function edit(asset: Asset, copy = false) {
    try {
      const saved = await post(copy ? {...asset, id: crypto.randomUUID(), name: asset.name.slice(0, 94) + ' copy', archived: false} : {...asset, archived: !asset.archived}, copy ? 0 : asset.revision);
      await onSaved();
      if (copy) onOpen(saved);
    } catch (failure) {setError((failure as Error).message);}
  }
  const studies = analysisStudies(project.analyses || [], runs).filter(study =>
    !!study.draft?.archived === archived && (!scope || study.ownerId === scope) && (!workspaces || workspaces.includes(study.workspace)) &&
    `${study.name} ${methodName(study.workspace)} ${ownerName(study.ownerId)} ${study.draft?.fmea_origin?.rowId || ''}`.toLowerCase().includes(query.toLowerCase()));
  const linkedRows = (study: AnalysisStudy): Row[] => {
    const origin = study.draft?.fmea_origin || study.runs[0]?.fmea_origin;
    const runIds = new Set(study.runs.map(result => result.id));
    const evidenceIds = new Set(workspace?.evidence.filter(evidence => evidence.source && runIds.has(evidence.source.runId)).map(evidence => evidence.id));
    return workspace?.rows.filter(row => !row.retired && (row.id === origin?.rowId || row.evidenceIds.some(id => evidenceIds.has(id)))) || [];
  };
  const menuItems = (study: AnalysisStudy): MenuItem[] => {
    const asset = study.draft;
    return [
      ...(asset && study.runs.length ? [{label: 'Open inputs', onSelect: () => onOpen(asset)}] : []),
      ...study.runs.slice(1, 6).map(run => ({label: 'Open result from ' + formatDate(run.created_at), onSelect: () => onRun(run)})),
      ...(asset ? [
        {label: 'Edit details', onSelect: () => setDraft(structuredClone(asset))},
        {label: 'Copy', onSelect: () => void edit(asset, true)},
        {label: archived ? 'Restore' : 'Archive', danger: !archived, onSelect: () => void edit(asset)},
      ] : []),
    ];
  };
  return <div className="ws-stack">
    <div className="ws-filter-bar">
      <TextInput type="search" aria-label="Search analyses" placeholder="Search analyses" value={query} onChange={event => setQuery(event.target.value)}/>
      <Checkbox label="Archived" checked={archived} onChange={event => setArchived(event.target.checked)}/>
    </div>
    {draft && <form className="ws-item-editor" aria-label="Edit analysis details" onSubmit={event => {event.preventDefault(); void saveDetails();}}>
      <div className="ws-form-grid">
        <Field label="Analysis name"><TextInput required maxLength={100} value={draft.name} onChange={event => setDraft({...draft, name: event.target.value})}/></Field>
        <Field label="Owner"><Select value={draft.owner_id || ''} onChange={event => setDraft({...draft, owner_id: event.target.value})} options={[{value: '', label: 'Choose Part / System'}, ...owners.filter(owner => !owner.archived || owner.id === draft.owner_id).map(owner => ({value: owner.id, label: owner.name}))]}/></Field>
        {['life', 'alt', 'alt_dual'].includes(draft.workspace) && <Field label="Data condition">
          <Select value={String(draft.condition || 'operating')} onChange={event => setDraft({...draft, condition: event.target.value})} options={[{value: 'operating', label: 'Operating'}, {value: 'warm', label: 'Warm standby'}, {value: 'cold', label: 'Cold standby'}, {value: 'off', label: 'Off'}]}/>
        </Field>}
      </div>
      <Actions><Button type="submit" variant="primary">Save details</Button><Button onClick={() => setDraft(undefined)}>Cancel</Button></Actions>
    </form>}
    {error && <Banner tone="danger" title="Something went wrong.">{error}</Banner>}
    <DataTable<AnalysisStudy> label="Studies" rows={studies} rowKey={study => study.key}
      onOpen={study => study.runs[0] ? onRun(study.runs[0]) : study.draft && onOpen(study.draft)}
      empty={<EmptyState title={archived ? 'No archived studies' : 'No studies yet'}>{archived ? 'Archived studies appear here.' : 'Choose New analysis to start a study.'}</EmptyState>}
      columns={[
        {key: 'name', header: 'Study', cell: study => <>{study.name}<div className="ws-cell-sub">{methodName(study.workspace)}{study.draft?.condition && study.draft.condition !== 'operating' ? ' · ' + ({warm: 'Warm standby', cold: 'Cold standby', off: 'Off'}[String(study.draft.condition)] || String(study.draft.condition)) + ' data' : ''}{study.draft ? ' · input version ' + study.draft.revision : ''}</div></>},
        ...(!scope ? [{key: 'owner', header: 'Part / System', cell: (study: AnalysisStudy) => ownerName(study.ownerId)}] : []),
        {key: 'latest', header: 'Latest result', cell: study => study.runs.length ? <>{formatDate(study.runs[0].created_at)}<div className="ws-cell-sub">{study.runs.length} saved {study.runs.length === 1 ? 'result' : 'results'}</div></> : <span className="ws-cell-sub">Draft · no saved result</span>},
        {key: 'fmea', header: 'FMEA entries', cell: study => {
          const rows = linkedRows(study);
          const origin = study.draft?.fmea_origin || study.runs[0]?.fmea_origin;
          if (rows.length) return <span className="ws-links">{rows.map(row => <RecordLink key={row.id} onClick={event => {event.stopPropagation(); navigate(fmeaUrl({rowId: row.id, kind: row.kind, partId: project.fmea.family_parts[row.familyId || '']}));}}>{row.id}</RecordLink>)}</span>;
          return origin ? <RecordLink onClick={event => {event.stopPropagation(); navigate(fmeaUrl(origin));}}>{origin.rowId}</RecordLink> : '—';
        }},
      ]}
      actions={study => <Actions>
        {study.runs[0] ? <Button onClick={() => onRun(study.runs[0])}>Open result</Button> : study.draft && <Button onClick={() => onOpen(study.draft!)}>Open inputs</Button>}
        <Menu label={'More actions for ' + study.name} items={menuItems(study)}/>
      </Actions>}/>
  </div>;
}
