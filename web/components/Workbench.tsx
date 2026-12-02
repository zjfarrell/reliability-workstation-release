import {navigate,pageUrl} from '../navigation';
import ResultExplanations from './ResultExplanations';
import {apiFetch as fetch, apiUrl} from '../api';
import { lazy, Suspense, useEffect, useState } from 'react';
import type { Plot } from './SavedPlot';
const SavedPlot = lazy(() => import('./SavedPlot'));
import { Download, Plus, Trash2, Play, Square, RotateCcw } from 'lucide-react';
import SystemAnalysis, {type SystemsConfig} from './SystemAnalysis';
import MechanismModels, {type MechanismConfig} from './MechanismModels';
import PhysicsAnalysis, {type PhysicsConfig} from './PhysicsAnalysis';
import DistributionExplorer, { type ExplorerConfig } from './DistributionExplorer';
import TestPlanning, { type PlanningConfig } from './TestPlanning';
import ArtifactDownloads from './ArtifactDownloads';
import MaintenancePlanning, {type MaintenanceConfig} from './MaintenancePlanning';
import StressStrength, {type StressStrengthConfig} from './StressStrength';
import MissionProfiles, {type MissionConfig} from './MissionProfiles';
import AcceleratedLife, {type ALTConfig} from './AcceleratedLife';
import RepairableSystems, {type RepairableConfig} from './RepairableSystems';
import type { Project, SavedRun } from '../../services/project-api/store';
import { useItemScope } from '../item-scope';
import { DataTable, EmptyState, TextInput } from '../ui';
import { formatDate } from '../shell/itemData';

type Field = { key: string; label: string; options?: string[]; columns?: string[] };
type Inputs = Record<string, unknown>;
type Reference = { run_id: string; model: string };
type Tree = { id: string; kind: string; name?: string; k?: number; part_id?: string; reference?: Reference; children?: Tree[] };
type Dependencies = { tree?: Tree; source?: Reference; designs?: string[] };
type Tool = { id: string; name: string; group: string; owner: 'part' | 'system'; fields: Field[]; values: Inputs; note?: string; tree?: boolean; source?: string; required_source?: boolean; comparison?: boolean; explorer?: ExplorerConfig; planning?: PlanningConfig; maintenance?: MaintenanceConfig; stress_strength?: StressStrengthConfig; repairable?: RepairableConfig; alt?: ALTConfig; mission?: MissionConfig; physics?: PhysicsConfig; mechanism?: MechanismConfig; systems?: SystemsConfig };
type Job = { id: string; status: string; run?: SavedRun; error?: string };
type Table = { columns: string[]; data: unknown[][] };
async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options), value = await response.json();
  if (!response.ok) throw new Error(value.error || 'Request failed.');
  return value;
}
const isLife = (run: SavedRun) => (run.workspace || 'life') === 'life';
const modelOptions = (runs: SavedRun[], partId: string, weibull = false) => runs.filter(r => isLife(r) && r.owner.id === partId).flatMap(run => Object.keys(run.result.fits).filter(model => !weibull || model === 'Weibull').map(model => ({ run, model, key: run.id + '/' + model })));
function ModelSelect({ runs, partId, value, onChange, optional = true, weibull = false }: { runs: SavedRun[]; partId: string; value?: Reference; onChange: (r?: Reference) => void; optional?: boolean; weibull?: boolean }) {
  return <select aria-label="Saved Part model" value={value ? value.run_id + '/' + value.model : ''} onChange={e => { const option = modelOptions(runs, partId, weibull).find(o => o.key === e.target.value); onChange(option ? { run_id: option.run.id, model: option.model } : undefined); }}>
    <option value="">{optional ? 'Specified parameters / no fitted model' : 'Choose a saved Part fit'}</option>{modelOptions(runs, partId, weibull).map(o => <option key={o.key} value={o.key}>{o.model} · {new Date(o.run.created_at).toLocaleString()} · {o.run.id.slice(0, 8)}</option>)}
  </select>;
}
const newTree = (): Tree => ({ id: crypto.randomUUID(), kind: 'series', name: 'System', children: [] });
function TreeEditor({ tree, onChange, project, runs, allocation, depth = 0 }: { tree: Tree; onChange: (t: Tree) => void; project: Project; runs: SavedRun[]; allocation: boolean; depth?: number }) {
  const patch = (p: Partial<Tree>) => onChange({ ...tree, ...p });
  return <div className={'system-node ' + tree.kind}>
    {tree.kind === 'part' ? <>
      <label>Installed Part<select value={tree.part_id || ''} onChange={e => patch({ part_id: e.target.value, reference: undefined })}>{project.parts.map(p => <option key={p.id} value={p.id}>{p.number} · {p.name}</option>)}</select></label>
      <ModelSelect runs={runs} partId={tree.part_id || ''} value={tree.reference} optional={allocation} onChange={reference => patch({ reference })}/>
    </> : <>
      <div className="form-pair"><label>Group name<input value={tree.name || ''} onChange={e => patch({ name: e.target.value })}/></label><label>Success logic<select value={tree.kind} onChange={e => patch({ kind: e.target.value, k: 1 })}><option value="series">All required (series)</option><option value="parallel">Any one (parallel)</option><option value="koon">K of N</option></select></label></div>
      {tree.kind === 'koon' && <label>Required successes K<input type="number" min={1} max={tree.children?.length || 1} value={tree.k || 1} onChange={e => patch({ k: Number(e.target.value) })}/></label>}
      {tree.children?.map((child, index) => <div className="system-child" key={child.id}><TreeEditor tree={child} depth={depth + 1} project={project} runs={runs} allocation={allocation} onChange={next => patch({ children: tree.children!.map((c, i) => i === index ? next : c) })}/><button className="icon-button" aria-label="Remove installed node" onClick={() => patch({ children: tree.children!.filter((_, i) => i !== index) })}><Trash2 size={14}/></button></div>)}
      <div className="tree-actions"><button onClick={() => patch({ children: [...(tree.children || []), { id: crypto.randomUUID(), kind: 'part', part_id: project.parts[0]?.id }] })}><Plus size={14}/>Part</button>{depth < 6 && <button onClick={() => patch({ children: [...(tree.children || []), { ...newTree(), name: 'Redundancy group', kind: 'parallel' }] })}><Plus size={14}/>Group</button>}</div>
    </>}
  </div>;
}

export default function Workbench({ project, runs, onSaved, initialTool, initialRun, onLifeData, showNavigation = true }: { project: Project; runs: SavedRun[]; onSaved: () => unknown; initialTool?: string; initialRun?: string; onLifeData: (id: string, sample?: SavedRun) => void; showNavigation?: boolean }) {
  const [tools, setTools] = useState<Tool[]>([]), [toolId] = useState(initialTool || 'system');
  const [error, setError] = useState('');
  useEffect(() => { void request<{ tools: Tool[] }>('/api/tools').then(r => setTools(r.tools)).catch(e => setError(e.message)); }, []);
  useEffect(()=>{const params=new URLSearchParams(window.location.search);if(params.get('tool')!==toolId)params.delete('run');params.set('view','tools');params.set('tool',toolId);window.history.replaceState(null,'','?'+params);},[toolId]);
  const tool = tools.find(t => t.id === toolId);
  return <div className={'workbench' + (showNavigation ? '' : ' scoped')}>{showNavigation && <aside className="tool-navigation" aria-label="Analysis tools">{[...new Set(tools.map(t => t.group))].map(group => <div key={group}><h2>{group}</h2>{tools.filter(t => t.group === group).map(t => <button key={t.id} className={toolId === t.id ? 'active' : ''} onClick={() => navigate(pageUrl({view:'tools',tool:t.id,part:new URLSearchParams(window.location.search).get('part')||undefined}))}>{t.name}</button>)}</div>)}</aside>}<div className="tool-workspace">
    {error && <p role="alert">{error}</p>}{!tool && !error && <p role="status">Loading calculation tools…</p>}
    {tool?.id === 'explorer' && tool.explorer ? <DistributionExplorer config={tool.explorer} project={project} runs={runs} onSaved={onSaved} initialRun={initialRun} onLifeData={onLifeData}/> : tool?.id === 'planning' && tool.planning ? <TestPlanning config={tool.planning} project={project} runs={runs} onSaved={onSaved} initialRun={initialRun}/> : tool?.id === 'maintenance' && tool.maintenance ? <MaintenancePlanning config={tool.maintenance} project={project} runs={runs} onSaved={onSaved} initialRun={initialRun}/> : tool?.id === 'stress_strength' && tool.stress_strength ? <StressStrength config={tool.stress_strength} project={project} runs={runs} onSaved={onSaved} initialRun={initialRun}/> : tool?.id === 'repairable' && tool.repairable ? <RepairableSystems config={tool.repairable} project={project} runs={runs} onSaved={onSaved} initialRun={initialRun}/> : tool?.id === 'alt' && tool.alt ? <AcceleratedLife config={tool.alt} project={project} runs={runs} onSaved={onSaved} initialRun={initialRun}/> : tool?.id === 'mission' && tool.mission ? <MissionProfiles config={tool.mission} project={project} runs={runs} onSaved={onSaved} initialRun={initialRun}/> : tool?.systems ? <SystemAnalysis id={tool.id} title={tool.name} config={tool.systems} project={project} runs={runs} onSaved={onSaved} initialRun={initialRun}/> : tool?.mechanism ? <MechanismModels config={tool.mechanism} project={project} runs={runs} onSaved={onSaved} initialRun={initialRun}/> : tool?.physics ? <PhysicsAnalysis id={tool.id} title={tool.name} config={tool.physics} project={project} runs={runs} onSaved={onSaved} initialRun={initialRun}/> : tool && <ToolWorkspace key={tool.id} tool={tool} project={project} runs={runs} onSaved={onSaved} initialRun={initialRun} onLifeData={onLifeData}/>}
  </div></div>;
}
function ToolWorkspace({ tool, project, runs, onSaved, initialRun, onLifeData }: { tool: Tool; project: Project; runs: SavedRun[]; onSaved: () => unknown; initialRun?: string; onLifeData: (id: string, sample?: SavedRun) => void }) {
  const initial = runs.find(r => r.id === initialRun && r.workspace === tool.id);
  const owners = tool.owner === 'part' ? project.parts : project.systems;
  const scoped = useItemScope();
  const [ownerId, setOwnerId] = useState(initial?.owner.id || (owners.some(o => o.id === scoped) ? scoped : owners[0]?.id) || '');
  const ownerLocked = !!scoped && ownerId === scoped;
  const [inputs, setInputs] = useState<Inputs>({ ...structuredClone(tool.values), ...(initial?.tool_inputs as Inputs || {}) });
  const [dependencies, setDependencies] = useState<Dependencies>(structuredClone(initial?.dependencies as Dependencies || { tree: tool.tree ? newTree() : undefined }));
  const [name, setName] = useState(initial?.analysis_name || tool.name), [selected, setSelected] = useState(initial?.id || '');
  const [job, setJob] = useState<Job>(), [submitting, setSubmitting] = useState(false), [error, setError] = useState('');
  const saved = runs.filter(r => r.workspace === tool.id && r.owner.id === ownerId);
  const run = saved.find(r => r.id === selected) || (job?.run?.owner.id === ownerId ? job.run : undefined) || saved.at(-1);
  const busy = submitting || job?.status === 'running';
  useEffect(() => {
    if (job?.status !== 'running') return;
    let active = true;
    const timer = setInterval(() => { void request<Job>('/api/jobs/' + job.id).then(next => { if (!active) return; setJob(next); if (next.status === 'complete') { setSelected(next.run!.id); onSaved(); } }).catch(e => { if (active) setError(e.message); }); }, 800);
    return () => { active = false; clearInterval(timer); };
  // eslint-disable-next-line react-hooks/exhaustive-deps -- runs only when its trigger changes; callbacks and derived values are read fresh
  }, [job?.id, job?.status]);
  async function calculate() {
    setSubmitting(true); setError('');
    try { setJob(await request<Job>('/api/calculations/' + tool.id, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: crypto.randomUUID(), owner_id: ownerId, name, settings: inputs, dependencies }) })); }
    catch (e) { setError((e as Error).message); } finally { setSubmitting(false); }
  }
  return <><div className="tool-heading"><h2>{tool.name}</h2><span>{saved.length} saved {saved.length === 1 ? 'result' : 'results'}</span></div>
    {tool.note && <p className="tool-note">{tool.note}</p>}
    <div className="tool-layout"><section className="tool-inputs"><fieldset disabled={busy}><legend>Inputs</legend>
      {!ownerLocked && <label>{tool.owner === 'part' ? 'Part' : 'System'}<select value={ownerId} onChange={e => { setOwnerId(e.target.value); setSelected(''); setDependencies(d => ({ ...d, source: undefined })); }}>{owners.map(o => <option value={o.id} key={o.id}>{o.number} · {o.name}</option>)}</select></label>}
      <label>Result name<input value={name} maxLength={100} onChange={e => setName(e.target.value)}/></label>
      {tool.source && <label>Saved model<ModelSelect partId={ownerId} runs={runs} value={dependencies.source} optional={!tool.required_source} weibull={tool.source === 'weibull'} onChange={source => { setDependencies(d => ({ ...d, source })); if (source && tool.id === 'maintenance') { const fitted = runs.find(r => r.id === source.run_id)!; setInputs(s => ({ ...s, unit: fitted.settings.unit, alpha: fitted.result.fits.Weibull.parameters.alpha, beta: fitted.result.fits.Weibull.parameters.beta })); } }}/></label>}
      {tool.tree && <><h3>Installed Parts</h3><TreeEditor tree={dependencies.tree!} project={project} runs={runs} allocation={tool.id === 'system_allocation'} onChange={tree => setDependencies(d => ({ ...d, tree }))}/></>}
      {tool.comparison && <div className="design-choices"><h3>Saved system designs</h3><p className="field-help">Choose 2–4 results. The first selected is the baseline.</p>{runs.filter(r => r.workspace === 'system').map(r => <label key={r.id}><input type="checkbox" checked={dependencies.designs?.includes(r.id) || false} onChange={e => setDependencies(d => ({ ...d, designs: e.target.checked ? [...(d.designs || []), r.id] : d.designs?.filter(id => id !== r.id) }))}/><span>{r.analysis_name} · {r.owner.name}<small>{new Date(r.created_at).toLocaleString()} · {r.id.slice(0, 8)}{dependencies.designs?.[0] === r.id ? ' · Baseline' : ''}</small></span></label>)}</div>}
      {tool.fields.map(field => <InputField key={field.key} field={field} value={inputs[field.key]} disabled={tool.id === 'maintenance' && !!dependencies.source && ['alpha', 'beta', 'unit'].includes(field.key)} onChange={value => setInputs(s => ({ ...s, [field.key]: value }))}/>)}
    </fieldset>
    {tool.owner === 'part' && (tool.required_source && !modelOptions(runs, ownerId).length) && <button className="button secondary" onClick={() => onLifeData(ownerId)}>Fit Life Data for this Part</button>}
    {(error || job?.error) && <p className="calculation-error" role="alert">{error || job?.error}</p>}
    <div className="calculation-actions"><button className="button primary" disabled={busy || !ownerId || (tool.required_source && !dependencies.source)} onClick={() => void calculate()}><Play size={15}/>{busy ? 'Calculating…' : 'Calculate and save'}</button>{job?.status === 'running' && <button className="button secondary" onClick={() => void request<Job>('/api/jobs/' + job.id, { method: 'DELETE' }).then(setJob).catch(e => setError(e.message))}><Square size={14}/>Cancel</button>}</div>
    {job?.status === 'cancelled' && <p role="status">Calculation cancelled.</p>}
    </section><section className="tool-results"><div className="results-heading"><h3>Saved result</h3>{saved.length > 0 && <select aria-label="Saved tool result" value={run?.id || ''} onChange={e => setSelected(e.target.value)}>{saved.map(r => <option value={r.id} key={r.id}>{r.analysis_name} · {new Date(r.created_at).toLocaleString()} · {r.id.slice(0, 8)}</option>)}</select>}</div>
    {run ? <><button className="reuse-inputs" onClick={() => { setInputs({ ...structuredClone(tool.values), ...(run.tool_inputs as Inputs) }); setDependencies(structuredClone(run.dependencies as Dependencies || { tree: tool.tree ? newTree() : undefined })); setName(run.analysis_name || tool.name); }} disabled={busy}><RotateCcw size={14}/>Reuse these inputs</button><ResultView key={run.id} run={run}/></> : <p className="empty-results">No saved {tool.name.toLowerCase()} results for this {tool.owner === 'part' ? 'Part' : 'System'}.</p>}
    </section></div></>;
}
function InputField({ field, value, onChange, disabled }: { field: Field; value: unknown; onChange: (v: unknown) => void; disabled?: boolean }) {
  if (field.columns) return <RowEditor field={field} rows={value as Inputs[]} onChange={onChange}/>;
  return <label>{field.label}{field.options ? <select value={String(value)} disabled={disabled} onChange={e => onChange(e.target.value)}>{field.options.map(o => <option key={o}>{o}</option>)}</select> : <input disabled={disabled} type={typeof value === 'number' ? 'number' : 'text'} step="any" value={String(value ?? '')} onChange={e => onChange(typeof value === 'number' ? (e.target.value === '' ? NaN : Number(e.target.value)) : e.target.value)}/>}</label>;
}
function RowEditor({ field, rows, onChange }: { field: Field; rows: Inputs[]; onChange: (v: Inputs[]) => void }) {
  return <div className="row-editor"><h3>{field.label}</h3><div className="editable-table-scroll"><table><thead><tr>{field.columns!.map(c => <th key={c}>{c}</th>)}<th/></tr></thead><tbody>{rows.map((row, i) => <tr key={i}>{field.columns!.map(c => <td key={c}><input aria-label={`${field.label} row ${i + 1} ${c}`} value={String(row[c] ?? (c === 'Count' ? 1 : ''))} type={['Time', 'Stress', 'Count', 'Cycles', 'Duration', 'Duty'].includes(c) ? 'number' : 'text'} step="any" onChange={e => onChange(rows.map((r, n) => n === i ? { ...r, [c]: ['Time', 'Stress', 'Count', 'Cycles', 'Duration', 'Duty'].includes(c) ? (e.target.value === '' ? NaN : Number(e.target.value)) : e.target.value } : r))}/></td>)}<td><button className="icon-button" aria-label={`Delete ${field.label} row ${i + 1}`} onClick={() => onChange(rows.filter((_, n) => n !== i))}><Trash2 size={13}/></button></td></tr>)}</tbody></table></div><button onClick={() => onChange([...rows, Object.fromEntries(field.columns!.map(c => [c, c === 'Count' || c === 'Duty' ? 1 : ['Time', 'Stress', 'Cycles', 'Duration'].includes(c) ? 0 : c === 'Status' ? rows[0]?.Status || 'Failed' : '']))])}><Plus size={14}/>Add row</button></div>;
}
function label(key: string) { return key.replaceAll('_', ' ').replace(/\b\w/g, c => c.toUpperCase()); }
function tables(value: unknown, path = ''): { name: string; table: Table }[] {
  if (!value || typeof value !== 'object') return [];
  if (Array.isArray(value)) return value.flatMap((entry, i) => tables(entry, path + ' / ' + (entry?.name || entry?.label || String(i + 1))));
  const v = value as Record<string, unknown>;
  if (Array.isArray(v.columns) && Array.isArray(v.data)) return [{ name: path, table: value as Table }];
  return Object.entries(v).filter(([k]) => !['build_provenance', 'tree', 'source', 'payload'].includes(k)).flatMap(([k, v]) => tables(v, k === 'result' ? path : path ? path + ' / ' + label(k) : label(k)));
}
function display(value: unknown): string {
  return value === null || value === undefined ? '—' : typeof value === 'number' ? Number.isInteger(value) ? value.toLocaleString() : value.toPrecision(6) : typeof value === 'object' ? JSON.stringify(value) : String(value);
}
function download(name: string, value: string, type: string) {
  const url = URL.createObjectURL(new Blob([value], { type })), a = document.createElement('a'); a.href = url; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export function ResultView({ run, jobId, disabled = false, explanations = true }: { run: SavedRun; jobId?: string; disabled?: boolean; explanations?: boolean }) {
  const all = tables(run.result);
  const [chosen, setChosen] = useState(all.find(t => /comparison|summary/i.test(t.name))?.name || all[0]?.name || '');
  const table = all.find(t => t.name === chosen)?.table;
  const [page, setPage] = useState(0);
  const [printing, setPrinting] = useState(false);
  const [plot,setPlot]=useState<Plot|undefined>(run.plot as Plot|undefined),[plotError,setPlotError]=useState(''),[plotLoading,setPlotLoading]=useState(false);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- refetches only when the run changes
  useEffect(()=>{setPlot(run.plot as Plot|undefined);setPlotError('');if(run.plot||jobId)return;const controller=new AbortController();setPlotLoading(true);void fetch('/api/runs/'+run.id+'/plot',{signal:controller.signal}).then(async r=>{const data=await r.json();if(!r.ok)throw Error(data.error);setPlot(data.plot);}).catch(e=>{if(!controller.signal.aborted)setPlotError(e.message);}).finally(()=>{if(!controller.signal.aborted)setPlotLoading(false);});return()=>controller.abort();},[run.id,jobId]);
  useEffect(() => { if (!printing) return; const timer = setTimeout(() => { window.print(); setPrinting(false); }, 100); return () => clearTimeout(timer); }, [printing]);
  const scalars = Object.entries(run.result).filter(([k, v]) => typeof v !== 'object' && !['schema', 'package_version', 'workspace', 'build_provenance'].includes(k));
  return <div className="saved-result"><div className="result-meta"><strong>{run.analysis_name || 'Life Data'} · {run.owner.name}</strong><span>{new Date(run.created_at).toLocaleString()} · Input revision {run.input_revision}</span><code>{run.id}</code></div>
    <div className="result-actions"><button onClick={() => download(run.id + '.json', JSON.stringify(run, null, 2), 'application/json')}><Download size={14}/>Full result</button><button onClick={() => setPrinting(true)}>Print report</button></div>
    <ResultHighlights run={run}/>
    {plotLoading&&<p role="status">Loading saved plot…</p>}{plotError&&<p role="alert">{plotError}</p>}
    {!!plot && <div className="plot-panel"><Suspense fallback={<p role="status">Loading plot…</p>}><SavedPlot plot={plot}/></Suspense></div>}
    {!!all.length && <><label className="result-table-picker">Table<select aria-label="Result table" value={chosen} onChange={e => { setChosen(e.target.value); setPage(0); }}>{all.map(t => <option key={t.name}>{t.name}</option>)}</select></label>{table && <>{!plot&&!plotLoading&&<TableChart key={chosen} table={table}/>}<div className="workspace-table-wrap" role="region" aria-label="Result table" tabIndex={0}><table className="workspace-table"><thead><tr>{table.columns.map((c, i) => <th key={i}>{c}</th>)}</tr></thead><tbody>{table.data.slice(page * 50, page * 50 + 50).map((row, i) => <tr key={i}>{row.map((v, j) => <td key={j}>{display(v)}</td>)}</tr>)}</tbody></table></div><div className="table-footer"><span>{table.data.length} rows</span>{table.data.length > 50 && <><button disabled={!page} onClick={() => setPage(p => p - 1)}>Previous</button><span>{page + 1} / {Math.ceil(table.data.length / 50)}</span><button disabled={(page + 1) * 50 >= table.data.length} onClick={() => setPage(p => p + 1)}>Next</button></>}<button onClick={() => { const cell = (v: unknown) => '"' + String(typeof v === 'string' && /^[=+@-]/.test(v) ? "'" + v : v ?? '').replaceAll('"', '""') + '"'; download(run.id + '-' + chosen.replaceAll('/', '-') + '.csv', [table.columns, ...table.data].map(r => r.map(cell).join(',')).join('\r\n'), 'text/csv'); }}><Download size={14}/>CSV</button></div></>}</>}
    {!!scalars.length && <section className="control-section"><h3 className="section-heading">Calculation measures</h3><dl className="result-measures">{scalars.map(([k, v]) => <div key={k}><dt>{label(k)}</dt><dd>{display(v)}</dd></div>)}</dl></section>}
    <ArtifactDownloads run={run} jobId={jobId} disabled={disabled}/>
    {explanations && <div className="analysis-explanations"><ResultExplanations run={run}/></div>}
    {printing && <article className="print-report"><h1>{run.analysis_name}</h1><p>{run.owner.name} · {run.created_at}</p><p>Input revision {run.input_revision} · Result {run.id}</p><ResultHighlights run={run}/>{run.result.notices?.map((n, i) => <p key={i}>{n}</p>)}{all.map(({ name, table }) => <section key={name}><h2>{name}</h2><table><thead><tr>{table.columns.map((c, i) => <th key={i}>{c}</th>)}</tr></thead><tbody>{table.data.map((row, i) => <tr key={i}>{row.map((v, j) => <td key={j}>{display(v)}</td>)}</tr>)}</tbody></table></section>)}<h2>Model assumptions</h2>{(run.assumptions as string[] || []).map((n, i) => <p key={i}>{n}</p>)}<h2>Inputs and provenance</h2><pre>{JSON.stringify({ inputs: run.tool_inputs, dependencies: run.dependencies, provenance: run.result.build_provenance }, null, 2)}</pre></article>}
  </div>;
}
function ResultHighlights({run}: {run: SavedRun}) {
  const r = run.result;
  if ((run.workspace || 'life') === 'life') {
    if (!('survival_at_target' in r)) return null;
    const entries=[['Survival at target',display(Number(r.survival_at_target)*100)+'%'],['B10 life',r.b10==null?'Not reached':display(r.b10)+' '+run.settings.unit],['Median life',r.median_life==null?'Not reached':display(r.median_life)+' '+run.settings.unit]];
    return <><div className="result-highlights">{entries.map(([label,value])=><div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div></>;
  }
  if (run.workspace === 'alt') {
    if (!('survival_at_target' in r)) return null;
    const entries=[['Survival at target',display(Number(r.survival_at_target)*100)+'%'],['Median life',display(r.median_life)+' '+run.settings.unit],['Mean life',display(r.mean_life)+' '+run.settings.unit]];
    return <div className="result-highlights">{entries.map(([label,value])=><div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>;
  }
  if (run.workspace === 'repairable') {
    const target = r.mtbf_target as Record<string, unknown> | undefined;
    const unit = String(run.settings.unit);
    const entries: [string, string][] = [['Latest fitted intensity', display(r.latest_intensity) + ' / ' + unit], ['Instantaneous MTBF', display(r.latest_mtbf) + ' ' + unit]];
    if (target) entries.push(['Target age', display(target['Target age']) + ' ' + unit], ['Additional operating time', display(target['Additional operating time']) + ' ' + unit]);
    return <><div className="result-highlights">{entries.map(([label,value])=><div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>{target&&<p className="information-line">{String(target['MTBF definition'])} MTBF target: {display(target['Target MTBF'])} {unit}. {String(target.Status)}.</p>}</>;
  }
  if (run.workspace === 'planning') {
    const percent=(value:unknown)=>display(Number(value)*100)+'%';
    const unit=String(r.unit||run.settings.unit);
    const entries: [string,string][]=r.kind==='sequential' ? [['Decision',String(r.decision)],['Units assessed',display(r.tested)],['Failures assessed',display(r.failures)]] : r.kind==='mean_life' ? [[String(r.measure)+' lower bound',display(r.lower)+' '+unit],['Total exposure',display(r.exposure)+' '+unit],['Failures',display(r.failures)],['Confidence',percent(r.confidence)]] : r.kind==='duration' ? [['Test units',display(r.units)],['Duration per unit',display(r.duration)+' '+unit],['Acceleration factor',display(r.acceleration)+'×']] : [['Required / tested units',display(r.units)],['Failures',display(r.failures)],['Reliability lower bound',percent(r.lower_bound)]];
    const decision=r.kind==='sequential' ? r.stop_at!=null ? `${r.decision} at unit ${r.stop_at}. Later entered outcomes do not change this decision.` : r.decision==='Continue' ? 'Continue testing. Neither decision boundary has been reached.' : 'Record completed outcomes in test order.' : r.kind==='duration' ? `Test all ${display(r.units)} units for at least ${display(r.duration)} ${unit} each. Accept with zero failures.` : r.kind==='mean_life' ? r.ending==='Fixed failure count' ? `Test ends at failure ${r.failures}. Exposure is total operating time accumulated at that stopping count.` : 'Fixed total operating exposure; exclude repair downtime.' : r.mode==='Plan a test' ? `Test ${display(r.units)} units for the specified mission. Accept with at most ${display(r.failures)} failures.` : r.demonstrated ? 'Target demonstrated at the selected confidence.' : 'Target not demonstrated at the selected confidence.';
    return <><div className="result-highlights">{entries.map(([label,value])=><div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div><p className="information-line">{decision}</p>{r.kind==='mean_life'&&r.interval==='Two-sided interval'&&<p>Interval: {display(r.lower)} to {r.upper==null?'unbounded':display(r.upper)} {unit}.</p>}</>;
  }
  if (run.workspace === 'system_comparison') {
    const table = r.comparison as Table;
    return <div className="design-summaries">{table.data.map((row, i) => { const get = (key: string) => row[table.columns.indexOf(key)]; const reliability = Number(get('Reliability (%)')); return <div key={i}><span>{String(get('Design'))}</span><strong>{reliability.toFixed(2)}%</strong><div className="reliability-bar"><i style={{width: reliability + '%'}}/></div><small>{run.settings.confidence}% interval: {display(get('Reliability lower (%)'))}–{display(get('Reliability upper (%)'))}%</small><p>{get('Role') === 'Baseline' ? 'Baseline' : `${Number(get('Change (pp)')) >= 0 ? '+' : ''}${Number(get('Change (pp)')).toFixed(2)} percentage points vs baseline`}</p></div>; })}</div>;
  }
  const entries: [string, string][] = run.workspace === 'system' ? [['Reliability', (Number(r.reliability) * 100).toFixed(2) + '%'], ['System age', display(r.target) + ' ' + run.settings.unit]] : run.workspace === 'planning' ? [['Required / tested units', display(r.units)], ['Reliability lower bound', (Number(r.lower_bound) * 100).toFixed(2) + '%']] : run.workspace === 'maintenance' ? [['Replacement interval', r.optimal_interval == null ? r.policy==='Age replacement'?'Run to failure':'No finite optimum' : display(r.optimal_interval) + ' ' + r.unit], ['Cost reduction', display(r.savings_percent) + '%']] : [];
  return entries.length ? <div className="result-highlights">{entries.map(([name, value]) => <div key={name}><span>{name}</span><strong>{value}</strong></div>)}</div> : null;
}
function TableChart({ table }: { table: Table }) {
  const numeric = table.columns.map((_, i) => i).filter(i => table.data.every(r => r[i] === null || typeof r[i] === 'number') && table.data.some(r => typeof r[i] === 'number'));
  const [xIndex, setX] = useState(numeric[0]), [yIndex, setY] = useState(numeric[1]);
  if (numeric.length < 2 || table.data.length < 5) return null;
  const points = table.data.filter(r => typeof r[xIndex] === 'number' && typeof r[yIndex] === 'number').map(r => [r[xIndex], r[yIndex]] as number[]);
  if (!points.length) return null;
  const xs = points.map(p => p[0]), ys = points.map(p => p[1]), xmin = Math.min(...xs), xmax = Math.max(...xs), ymin = Math.min(...ys), ymax = Math.max(...ys);
  const x = (v: number) => 65 + 590 * (v - xmin) / (xmax - xmin || 1), y = (v: number) => 210 - 180 * (v - ymin) / (ymax - ymin || 1);
  return <div className="table-chart"><div className="chart-controls"><label>Horizontal<select value={xIndex} onChange={e => setX(Number(e.target.value))}>{numeric.map(i => <option key={i} value={i}>{table.columns[i]}</option>)}</select></label><label>Vertical<select value={yIndex} onChange={e => setY(Number(e.target.value))}>{numeric.map(i => <option key={i} value={i}>{table.columns[i]}</option>)}</select></label></div><svg viewBox="0 0 700 250" role="img" aria-label={`${table.columns[yIndex]} against ${table.columns[xIndex]}`}><path d="M65 25V210H660" fill="none" stroke="#ccd5df"/>{[0, .5, 1].map(t => <g key={t}><text x="58" y={y(ymin + t * (ymax - ymin)) + 4} textAnchor="end">{(ymin + t * (ymax - ymin)).toPrecision(3)}</text><text x={x(xmin + t * (xmax - xmin))} y="232" textAnchor="middle">{(xmin + t * (xmax - xmin)).toPrecision(3)}</text></g>)}{points.map((p, i) => <circle key={i} cx={x(p[0])} cy={y(p[1])} r={points.length > 200 ? 1.6 : 3} fill="#276d91"><title>{table.columns[xIndex]}: {display(p[0])}; {table.columns[yIndex]}: {display(p[1])}</title></circle>)}</svg></div>;
}
export function ResultsLibrary({ runs, onOpen }: { runs: SavedRun[]; onOpen: (run: SavedRun) => void }) {
  const [query, setQuery] = useState('');
  const filtered = [...runs].sort((a, b) => b.created_at.localeCompare(a.created_at)).filter(r => `${r.analysis_name} ${r.owner.name} ${r.workspace} ${r.id}`.toLowerCase().includes(query.toLowerCase()));
  return <div className="ws-stack">
    <div className="ws-filter-bar"><TextInput type="search" aria-label="Search saved results" placeholder="Search results, Parts or Systems" value={query} onChange={e => setQuery(e.target.value)}/><a href={apiUrl('/api/export')} className="ui-button ui-button-secondary"><Download size={14} aria-hidden/>Export project history</a></div>
    <DataTable<SavedRun> label="Saved results" rows={filtered} rowKey={r => r.id} onOpen={onOpen}
      empty={<EmptyState title="No matching saved results"/>}
      columns={[
        {key: 'name', header: 'Result', cell: r => <>{r.analysis_name || 'Life Data'}<div className="ws-cell-sub">{label(r.workspace || 'life data')} · {r.id.slice(0, 8)}</div></>},
        {key: 'owner', header: 'Part / System', cell: r => r.owner.name},
        {key: 'saved', header: 'Saved', cell: r => formatDate(r.created_at)},
        {key: 'revision', header: 'Input revision', cell: r => r.input_revision, align: 'end'},
      ]}/>
  </div>;
}
