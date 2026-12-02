import {useEffect, useState} from 'react';
import {apiFetch as fetch} from '../api';
import type {Asset, Project, SavedRun} from '../../services/project-api/store';
import {assetDraft, type AnalysisDraft} from '../components/AnalysisDrafts';

export type Values = Record<string, unknown>;
export type Reference = {run_id: string; model?: string; scenario?: string; group_id?: string};
export type References = Record<string, Reference>;
export type DatasetReference = {id: string; revision: number};
/** What an analysis screen's input controls receive. */
export type Controls = {datasetRef?: DatasetReference; setDatasetRef: (value: DatasetReference | undefined) => void; inputs: Values; set: (key: string, value: unknown) => void; patch: (values: Partial<Values>) => void; dependencies: References; setDependencies: (refs: References) => void; ownerId: string; run?: SavedRun; ready: boolean};
type Draft = AnalysisDraft;
type Job = {id: string; status: string; run?: SavedRun; error?: string};
type Result = {run: SavedRun; signature: string; jobId?: string; saved: boolean};

export const systemOnlyMethods = ['system', 'system_allocation', 'system_comparison'];

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options), value = await response.json();
  if (!response.ok) throw new Error(value.error || 'Request failed.');
  return value;
}
function stored(key: string): Draft | undefined {
  try {return JSON.parse(sessionStorage.getItem(key) || 'null') || undefined;} catch {return undefined;}
}
function replaceParam(key: string, value?: string) {
  const params = new URLSearchParams(window.location.search);
  if (value) params.set(key, value); else params.delete(key);
  window.history.replaceState(null, '', '?' + params);
}

/**
 * The lifecycle of one analysis: its draft inputs (kept per owner in session storage), live preview
 * calculations, explicit fits for slow models, cancellation, reopening saved results and saving.
 *
 * - Without `fitKeys`, every input change recalculates a preview after a short pause.
 * - With `fitKeys`, changes to those inputs wait for `runFit()`; other inputs still update the preview
 *   of the last fit.
 * - A result is `ready` only when it was calculated from exactly the current draft.
 */
export function useAnalysisSession({id, title, values, project, runs, initialRun, initialOwnerId, startFresh = false, fitKeys, onSaved}: {
  id: string; title: string; values: Values; project: Project; runs: SavedRun[]; initialRun?: string; initialOwnerId?: string; startFresh?: boolean; fitKeys?: string[]; onSaved: () => unknown;
}) {
  const systemOnly = systemOnlyMethods.includes(id);
  const owners = (systemOnly ? project.systems : [...project.parts, ...project.systems]).filter(p => !p.archived || p.id === initialOwnerId || p.id === runs.find(r => r.id === initialRun)?.owner.id);
  const initial = runs.find(r => r.id === initialRun && r.workspace === id);
  const analysisParam = new URLSearchParams(window.location.search).get('analysis');
  const storageKey = `rw-draft:${project.id}:${id}:${analysisParam || 'default'}`;
  const fromRun = (run: SavedRun): Draft => ({
    ownerId: run.owner.id, name: run.analysis_name || title,
    inputs: Object.fromEntries(Object.entries(values).map(([key, value]) => [key, structuredClone(run.settings[key] ?? (run.view as Values)?.[key] ?? (run.tool_inputs as Values)?.[key] ?? (key === 'rows' ? run.data : key === 'engineering_evidence' ? run.engineering_evidence : undefined) ?? value)])),
    analysisRef: project.analyses?.filter(a => a.id === run.analysis_id).at(-1) ? {id: run.analysis_id, revision: project.analyses.filter(a => a.id === run.analysis_id).at(-1)!.revision} : undefined,
    datasetRef: run.dataset_reference as DatasetReference | undefined,
    dependencies: structuredClone(run.dependencies as References || {}),
  });
  const initialAsset = project.analyses?.filter(a => a.id === analysisParam && (a.workspace === id || id === 'alt' && a.workspace === 'alt_dual')).at(-1);
  const [draft, setDraft] = useState<Draft>(() => {
    if (initial) return fromRun(initial);
    if (initialAsset) {
      const last = stored(storageKey);
      return last?.analysisRef?.id === initialAsset.id && last.analysisRef.revision === initialAsset.revision ? last : assetDraft(initialAsset, project, values);
    }
    const last = startFresh ? undefined : stored(storageKey);
    const proposed = initialOwnerId || new URLSearchParams(window.location.search).get('part');
    const preferred = owners.some(o => o.id === proposed) ? proposed : undefined;
    const previous = preferred && last?.ownerId !== preferred ? stored(storageKey + ':' + preferred) : last;
    return previous ? {...previous, inputs: {...structuredClone(values), ...previous.inputs}} : {ownerId: preferred || owners[0]?.id || '', name: title, inputs: structuredClone(values), dependencies: {}};
  });
  useEffect(() => {replaceParam('analysis', draft.analysisRef?.id);}, [draft.analysisRef?.id]);

  const signature = JSON.stringify(draft);
  const fitSignature = (inputs: Values, ownerId: string) => JSON.stringify([ownerId, fitKeys?.map(key => inputs[key])]);
  const currentFit = fitSignature(draft.inputs, draft.ownerId);
  const [requestedFit, setRequestedFit] = useState(''), [cancelled, setCancelled] = useState('');
  const [result, setResult] = useState<Result | undefined>(initial ? {run: initial, signature, saved: true} : undefined);
  const [status, setStatus] = useState(''), [error, setError] = useState(''), [saveError, setSaveError] = useState(''), [saving, setSaving] = useState(false), [attempt, setAttempt] = useState(0);
  useEffect(() => {
    try {sessionStorage.setItem(storageKey, JSON.stringify(draft)); sessionStorage.setItem(storageKey + ':' + draft.ownerId, JSON.stringify(draft));} catch {/* Controls remain in memory. */}
  }, [draft, storageKey]);
  useEffect(() => {
    if (!draft.ownerId) {setStatus(''); setError('Create a Part or System to begin.'); return;}
    if (cancelled === signature) {setStatus(''); return;}
    if (result?.signature === signature) {setStatus(''); setError(''); return;}
    if (fitKeys && requestedFit !== currentFit && (!result || fitSignature((result.run.tool_inputs as Values) || result.run.settings, result.run.owner.id) !== currentFit)) {setStatus(''); setError(''); return;}
    let active = true, launched = false;
    const jobId = crypto.randomUUID(), controller = new AbortController();
    setStatus('Updating preview…'); setError(''); setSaveError('');
    const timer = setTimeout(() => void (async () => {
      try {
        let job = await request<Job>('/api/calculations/' + id, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: jobId, preview: true, owner_id: draft.ownerId, name: draft.name, analysis_id: draft.analysisRef?.id, settings: draft.inputs, dataset_ref: draft.datasetRef, dependencies: draft.dependencies})});
        launched = true;
        if (!active) {void fetch('/api/jobs/' + jobId, {method: 'DELETE', headers: {'X-Workstation-Project': project.id}}).catch(() => {}); return;}
        while (active && job.status === 'running') {await new Promise(resolve => setTimeout(resolve, 200)); if (active) job = await request<Job>('/api/jobs/' + jobId, {signal: controller.signal});}
        if (!active) return;
        if (job.status !== 'complete' || !job.run) throw new Error(job.error || 'Calculation interrupted.');
        setResult({run: job.run, signature, jobId, saved: false}); setStatus('');
      } catch (e) {if (active) {setError((e as Error).message); setStatus('');}}
    })(), 350);
    return () => {active = false; clearTimeout(timer); controller.abort(); if (launched) void fetch('/api/jobs/' + jobId, {method: 'DELETE', headers: {'X-Workstation-Project': project.id}}).catch(() => {});};
  // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on a signature of the inputs it reads
  }, [signature, attempt, requestedFit, cancelled]);

  const ready = result?.signature === signature && !status && !error;
  const update = (patch: Partial<Draft>) => setDraft(d => ({...d, ...patch}));
  async function save(): Promise<SavedRun | undefined> {
    if (!ready || !result) return;
    if (result.saved) return result.run;
    setSaving(true); setSaveError('');
    try {
      await request('/api/jobs/' + result.jobId + '/save', {method: 'POST'});
      setResult({...result, saved: true});
      replaceParam('run', result.run.id);
      onSaved();
      return result.run;
    } catch (e) {setSaveError((e as Error).message);} finally {setSaving(false);}
  }
  const savedRuns = runs.filter(r => r.workspace === id && r.owner.id === draft.ownerId);
  const controls: Controls = {
    datasetRef: draft.datasetRef, setDatasetRef: datasetRef => update({datasetRef}),
    inputs: draft.inputs,
    set: (key, value) => setDraft(d => ({...d, inputs: {...d.inputs, [key]: value}})),
    patch: patch => setDraft(d => ({...d, inputs: {...d.inputs, ...patch} as Values})),
    dependencies: draft.dependencies, setDependencies: dependencies => update({dependencies}),
    ownerId: draft.ownerId, run: result?.run, ready: !!ready,
  };
  return {
    systemOnly, owners, draft, update, controls, result, ready, status, error, saveError, saving, savedRuns,
    /** True when the inputs differ from the last calculation and no calculation is running. */
    inputsChanged: !status && !ready,
    origin: project.analyses?.filter(a => a.id === draft.analysisRef?.id).at(-1)?.fmea_origin || result?.run.fmea_origin,
    /** Starts the explicit fit for slow models. */
    runFit: () => {setCancelled(''); setRequestedFit(currentFit); setAttempt(n => n + 1);},
    cancel: () => setCancelled(signature),
    retry: () => setAttempt(n => n + 1),
    save,
    /** Switches owner, restoring that owner's last draft in this session. */
    changeOwner: (ownerId: string) => {const other = stored(storageKey + ':' + ownerId); setDraft(other ? {...other, inputs: {...structuredClone(values), ...other.inputs}} : {ownerId, name: title, inputs: structuredClone(values), dependencies: {}}); setResult(undefined);},
    /** Reopens a saved result with its exact original inputs. */
    openSavedRun: (runId: string) => {const run = savedRuns.find(r => r.id === runId); if (!run) return; const next = fromRun(run); replaceParam('run', run.id); setDraft(next); setResult({run, signature: JSON.stringify(next), saved: true}); setSaveError('');},
    /** Loads saved inputs (an analysis draft asset). */
    loadAsset: (asset: Asset) => {setDraft(assetDraft(asset, project, values)); setResult(undefined);},
  };
}
