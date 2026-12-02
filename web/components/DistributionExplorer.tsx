import EvidenceLink from './EvidenceLink';
import {Badge,Button,Disclosure,Field,Select,Tabs,TextInput} from '../ui';
import {useItemScope} from '../item-scope';
import AnalysisOrigin from './AnalysisOrigin';
import AnalysisDrafts,{assetDraft,type AnalysisDraft} from './AnalysisDrafts';
import DatasetLibrary from './DatasetLibrary';
import {apiFetch as fetch} from '../api';
import { lazy, Suspense, useEffect, useState } from 'react';
import type { Project, SavedRun } from '../../services/project-api/store';
import type { Plot } from './SavedPlot';
import ArtifactDownloads from './ArtifactDownloads';
const SavedPlot = lazy(() => import('./SavedPlot'));
type Bank = Record<string, Record<string, number | string>>;
type Inputs = { unit: string; confidence: number; e_model: string; c_model: string; e_parameters: Bank; c_parameters: Bank; compare_enabled: boolean; target: number | string; age: number | string; life_percentiles: string; sample_size: number | string; seed: number | string; censor_enabled: boolean; censor_time: number | string };
type Ref = {run_id: string; model: string};
type Sources = {e_source?: Ref; c_source?: Ref};
export type ExplorerConfig = {values: Inputs; models: string[]; parameters: Bank; families: Record<string,string>; parameter_labels: Record<string,string>; plots: string[]; units: string[]};
type Draft = { analysisRef?:{id:string;revision:number}; ownerId: string; name: string; inputs: Inputs; sources: Sources; plot: string; tab: string };
type Job = {id: string; status: string; run?: SavedRun; error?: string};
type Table = {columns: string[]; data: unknown[][]};
async function request<T>(url: string, options?: RequestInit): Promise<T> { const response = await fetch(url, options), value = await response.json(); if (!response.ok) throw new Error(value.error || 'Request failed.'); return value; }
function normalize(run: SavedRun, config: ExplorerConfig): Inputs {
  const settings = run.settings;
  const inputs = Object.fromEntries(Object.keys(config.values).map(key => [key, structuredClone(settings[key] ?? config.values[key as keyof Inputs])])) as Inputs;
  return inputs;
}
function readDraft(key: string): Draft | undefined { try { return JSON.parse(sessionStorage.getItem(key) || 'null') || undefined; } catch { return undefined; } }
function download(name: string, content: string, mime: string) { const url=URL.createObjectURL(new Blob([content],{type:mime})); const a=document.createElement('a'); a.href=url; a.download=name; a.click(); setTimeout(()=>URL.revokeObjectURL(url),1000); }
function csv(table: Table) { const cell=(v: unknown) => '"'+String(typeof v==='string' && /^[=+@-]/.test(v) ? "'"+v : v ?? '').replaceAll('"','""')+'"'; return [table.columns,...table.data].map(r=>r.map(cell).join(',')).join('\r\n'); }
function value(v: unknown) { return v == null ? '—' : typeof v==='number' ? Number(v.toPrecision(7)).toLocaleString('en-US',{maximumSignificantDigits:7}) : String(v); }
function DataTable({table}: {table:Table}) { const [page,setPage]=useState(0); return <><div className="workspace-table-wrap" role="region" aria-label="Distribution values" tabIndex={0}><table className="workspace-table"><thead><tr>{table.columns.map(c=><th key={c}>{c}</th>)}</tr></thead><tbody>{table.data.slice(page*30,page*30+30).map((row,i)=><tr key={i}>{row.map((v,j)=><td key={j}>{value(v)}</td>)}</tr>)}</tbody></table></div>{table.data.length>30 && <div className="table-footer"><button disabled={!page} onClick={()=>setPage(p=>p-1)}>Previous</button><span>{page*30+1}–{Math.min(page*30+30,table.data.length)} of {table.data.length}</span><button disabled={(page+1)*30>=table.data.length} onClick={()=>setPage(p=>p+1)}>Next</button></div>}</>; }
function NumberControl({label, value: current, onChange, min, max, step='any', disabled=false}: {label:string; value:number|string; onChange:(v:number|string)=>void; min?:number; max?:number; step?:string; disabled?:boolean}) { return <label>{label}<input type="number" step={step} min={min} max={max} disabled={disabled} value={current} onChange={e=>onChange(e.target.value===''?'':Number(e.target.value))}/></label>; }

export default function DistributionExplorer({config,project,runs,initialRun,onSaved,onLifeData}: {config:ExplorerConfig;project:Project;runs:SavedRun[];initialRun?:string;onSaved:()=>unknown;onLifeData:(id:string, sample?:SavedRun)=>void}) {
  const initial=runs.find(r=>r.id===initialRun && r.workspace==='explorer');
  const scopedItem=useItemScope();
  const storageKey='rw-explorer-draft:'+project.id+':'+(new URLSearchParams(window.location.search).get('analysis')||'default');
  const initialAsset=project.analyses?.filter(a=>a.id===new URLSearchParams(window.location.search).get('analysis')&&a.workspace==='explorer').at(-1);
  const referenceFor=(run:SavedRun)=>{const asset=project.analyses?.filter(asset=>asset.id===run.analysis_id).at(-1);return asset?{id:asset.id,revision:asset.revision}:undefined;};
  const fromAsset=(a:NonNullable<typeof initialAsset>)=>{const d=assetDraft(a,project,config.values);return {...d,inputs:d.inputs as Inputs,sources:d.dependencies as Sources,plot:'Survival',tab:'Explore'};};
  const [draft,setDraft]=useState<Draft>(()=>initial ? {analysisRef:referenceFor(initial),ownerId:initial.owner.id,name:initial.analysis_name||'Distribution Explorer',inputs:normalize(initial,config),sources:(initial.dependencies||{}) as Sources,plot:'Survival',tab:'Explore'} : initialAsset?(()=>{const last=readDraft(storageKey);return last?.analysisRef?.id===initialAsset.id&&last.analysisRef.revision===initialAsset.revision?last:fromAsset(initialAsset);})():(()=>{const part=new URLSearchParams(window.location.search).get('part')||'';const last=readDraft(storageKey);const fresh={ownerId:part||project.parts[0]?.id||project.systems[0]?.id||'',name:'Distribution Explorer',inputs:structuredClone(config.values),sources:{},plot:'Survival' as const,tab:'Explore' as const};if(part&&last&&last.ownerId!==part)return readDraft(storageKey+':'+part)||fresh;return last||fresh;})());
  const signature=JSON.stringify({analysisId:draft.analysisRef?.id,ownerId:draft.ownerId,name:draft.name,inputs:draft.inputs,sources:draft.sources});
  const [result,setResult]=useState<{run:SavedRun;signature:string;jobId?:string;saved:boolean}|undefined>(initial?{run:initial,signature,saved:true}:undefined);
  const [status,setStatus]=useState(''),[error,setError]=useState(''),[saving,setSaving]=useState(false),[retry,setRetry]=useState(0);
  useEffect(()=>{try{sessionStorage.setItem(storageKey,JSON.stringify(draft));sessionStorage.setItem(storageKey+':'+draft.ownerId,JSON.stringify(draft));}catch{/* Draft remains in memory if storage is unavailable. */}},[draft,storageKey]);
  useEffect(()=>{
    if(!draft.ownerId){setStatus('');setError('Create a Part or System to begin.');return;}
    if(result?.signature===signature) {setStatus('');setError('');return;}
    let active=true; const id=crypto.randomUUID(); let launched=false; const controller=new AbortController();
    setStatus('Updating preview…');setError('');
    const timer=setTimeout(()=>{void (async()=>{
      try {
        let job=await request<Job>('/api/calculations/explorer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id,preview:true,owner_id:draft.ownerId,name:draft.name,analysis_id:draft.analysisRef?.id,settings:draft.inputs,dependencies:draft.sources})});
        launched=true;
        if(!active){void fetch('/api/jobs/'+id,{method:'DELETE',headers:{'X-Workstation-Project':project.id}}).catch(()=>{});return;}
        while(active && job.status==='running') {await new Promise(resolve=>setTimeout(resolve,200));if(active)job=await request<Job>('/api/jobs/'+id,{signal:controller.signal});}
        if(!active)return;
        if(job.status!=='complete'||!job.run)throw new Error(job.error||'Preview was interrupted.');
        setResult({run:job.run,signature,jobId:id,saved:false});setStatus('');
      }catch(e){if(active){setError((e as Error).message);setStatus('');}}
    })();},350);
    return ()=>{active=false;clearTimeout(timer);controller.abort();if(launched)void fetch('/api/jobs/'+id,{method:'DELETE',headers:{'X-Workstation-Project':project.id}}).catch(()=>{});};
  // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on a signature of the inputs it reads
  },[signature,retry]);
  const ready=result?.signature===signature&&!error&&!status;
  const inputs=draft.inputs;
  const setInput=<K extends keyof Inputs>(key:K,val:Inputs[K])=>setDraft(d=>({...d,inputs:{...d.inputs,[key]:val}}));
  const update=(patch:Partial<Draft>)=>setDraft(d=>({...d,...patch}));
  const saved=runs.filter(r=>r.workspace==='explorer'&&r.owner.id===draft.ownerId);
  const fitOptions=runs.filter(r=>(r.workspace||'life')==='life'&&r.owner.id===draft.ownerId).flatMap(run=>Object.keys(run.result.fits).filter(m=>config.models.includes(m)).map(model=>({run,model,key:run.id+'/'+model})));
  async function save():Promise<SavedRun|undefined> {
    if(!ready||!result)return; if(result.saved)return result.run;
    setSaving(true);setError('');
    try {const job=await request<Job>('/api/jobs/'+result.jobId+'/save',{method:'POST'});setResult({...result,saved:true});const params=new URLSearchParams(window.location.search);params.set('run',result.run.id);window.history.replaceState(null,'','?'+params);onSaved();return job.run;}
    catch(e){setError((e as Error).message);return undefined;}finally{setSaving(false);}
  }
  function load(run:SavedRun) { const params=new URLSearchParams(window.location.search);params.set('run',run.id);window.history.replaceState(null,'','?'+params); const next={...draft,analysisRef:referenceFor(run),ownerId:run.owner.id,name:run.analysis_name||'Distribution Explorer',inputs:normalize(run,config),sources:(run.dependencies||{}) as Sources};setDraft(next);setResult({run,signature:JSON.stringify({analysisId:next.analysisRef?.id,ownerId:next.ownerId,name:next.name,inputs:next.inputs,sources:next.sources}),saved:true});setError('');setStatus(''); }
  const [frozenPlots,setFrozenPlots]=useState<Plot & {views?:Record<string,Plot>}>();
  // eslint-disable-next-line react-hooks/exhaustive-deps -- refetches only when the saved run changes
  useEffect(()=>{setFrozenPlots(undefined);if(!result?.saved||(result.run.plot as {views?:unknown})?.views)return;const controller=new AbortController();void request<{plot:Plot & {views:Record<string,Plot>}}>('/api/runs/'+result.run.id+'/plot',{signal:controller.signal}).then(value=>setFrozenPlots(value.plot)).catch(e=>{if(!controller.signal.aborted)setError(e.message);});return()=>controller.abort();},[result?.run.id,result?.saved]);
  const plotSet=(frozenPlots||result?.run.plot as (Plot & {views?:Record<string,Plot>})|undefined);
  const plot=plotSet?.views?.[draft.plot] || (draft.plot==='Survival'?plotSet:undefined);
  function scenario(prefix:'e'|'c',label:string) {
    const model=inputs[`${prefix}_model`],bank=inputs[`${prefix}_parameters`],family=config.families[model];const source=draft.sources[`${prefix}_source`];
    return <section className="explorer-scenario" aria-label={label}><h3>{label}</h3><label>{label} distribution<select value={model} onChange={e=>setInput(`${prefix}_model`,e.target.value)}>{config.models.map(m=><option key={m}>{m}</option>)}</select></label>
      {Object.keys(config.parameters[model]).map(parameter=>{
        const text=family==='Beta'&&parameter==='alpha'?'Shape α':family==='Lognormal'&&parameter==='mu'?'Log-location μ':family==='Lognormal'&&parameter==='sigma'?'Log-spread σ':config.parameter_labels[parameter];
        return <NumberControl key={model+parameter} label={`${label} · ${text}`} value={bank[model][parameter]} min={['alpha','beta','sigma','Lambda'].includes(parameter)?1e-9:undefined} onChange={val=>setInput(`${prefix}_parameters`,{...bank,[model]:{...bank[model],[parameter]:val}})}/>;
      })}
      {family==='Beta'&&<p className="field-help">Dimensionless values between 0 and 1. Select fraction as the shared unit.</p>}
      {family==='Gumbel'&&<p className="field-help">Minimum extreme-value convention.</p>}
      <section className="control-section"><h3 className="section-heading">Start from a saved fit</h3><label>{label} saved fit<select value="" onChange={e=>{const option=fitOptions.find(o=>o.key===e.target.value);if(!option)return;const parameters=Object.fromEntries(Object.keys(config.parameters[option.model]).map(k=>[k,option.run.result.fits[option.model].parameters[k]??0]));setDraft(d=>({...d,inputs:{...d.inputs,unit:option.run.settings.unit,[`${prefix}_model`]:option.model,[`${prefix}_parameters`]:{...d.inputs[`${prefix}_parameters`],[option.model]:parameters}},sources:{...d.sources,[`${prefix}_source`]:{run_id:option.run.id,model:option.model}}}));}}><option value="">Copy model parameters</option>{fitOptions.map(o=><option key={o.key} value={o.key}>{o.model} · {new Date(o.run.created_at).toLocaleString()} · {o.run.id.slice(0,8)}</option>)}</select></label>{source&&<div className="field-help">Copied from {source.model} · {source.run_id.slice(0,8)}<button onClick={()=>setDraft(d=>{const sources={...d.sources};delete sources[`${prefix}_source`];return {...d,sources};})}>Detach source</button></div>}{!fitOptions.length&&<p className="field-help">No compatible saved fits for this Part.</p>}</section>
    </section>;
  }
  const run=result?.run, sample=run?.result.sample as Table|undefined;
  const timeIndex=sample?.columns.indexOf('Time')??0,statusIndex=sample?.columns.indexOf('Status')??1;
  const failures=sample?.data.filter(r=>r[statusIndex]==='Failed').length??0;
  const negative=sample?.data.some(r=>Number(r[timeIndex])<0);
  return <div className="distribution-explorer ws-analysis"><AnalysisOrigin project={project} origin={project.analyses?.filter(a=>a.id===draft.analysisRef?.id).at(-1)?.fmea_origin||run?.fmea_origin}/><div className="ws-analysis-head"><h2>Distribution Explorer</h2><div className="ws-analysis-pickers">
      {!(scopedItem&&draft.ownerId===scopedItem)&&<Field label="Part / System" inline><Select value={draft.ownerId} onChange={e=>{const ownerId=e.target.value;setDraft(readDraft(storageKey+':'+ownerId)||{ownerId,name:'Distribution Explorer',inputs:structuredClone(config.values),sources:{},plot:'Survival',tab:'Explore'});setResult(undefined);}} options={[...project.parts,...project.systems].filter(p=>!p.archived||p.id===draft.ownerId).map(p=>({value:p.id,label:p.number+' · '+p.name}))}/></Field>}
      <Field label="Saved exploration" inline><Select aria-label="Saved exploration" value={ready&&result?.saved?run?.id||'':''} onChange={e=>{const r=saved.find(r=>r.id===e.target.value);if(r)load(r);}} options={[{value:'',label:'Unsaved exploration'},...saved.map(r=>({value:r.id,label:r.analysis_name+' · '+new Date(r.created_at).toLocaleString()}))]}/></Field>
    </div></div>
    <Tabs size="sm" label="Explorer views" value={draft.tab} onChange={tab=>update({tab})} items={[{id:'Explore',label:'Explore'},{id:'Simulate',label:'Simulate'}]}/>
    <div className="ws-action-bar" role="region" aria-label="Exploration actions">
      <Badge tone={status?'info':error?'warning':!ready?'warning':result?.saved?'success':'info'}>{status?'Calculating…':error?'Check inputs':!ready?'Inputs changed':result?.saved?'Saved result':'Live preview'}</Badge>
      <span className="ws-cell-sub">Fixed parameters · {config.models.length} distributions</span>
      <span className="ws-action-spacer"/>
      <Field label="Result name" inline><TextInput maxLength={100} value={draft.name} onChange={e=>update({name:e.target.value})}/></Field>
      <Button variant={ready&&!result?.saved?'primary':'secondary'} disabled={!ready||saving||result?.saved} onClick={()=>void save()}>{result?.saved?'Saved':saving?'Saving…':'Save current result'}</Button>
    </div>
    <div className="explorer-layout"><section className="tool-inputs"><Disclosure title="Saved inputs" summary={draft.analysisRef?'Input version '+draft.analysisRef.revision:'Not saved'}><AnalysisDrafts project={project} workspace="explorer" draft={{...draft,dependencies:draft.sources} as AnalysisDraft} onSaved={onSaved} onReference={analysisRef=>update({analysisRef})} onLoad={a=>{setDraft(fromAsset(a));setResult(undefined);}}/></Disclosure><label>Unit<select value={inputs.unit} onChange={e=>setInput('unit',e.target.value)}>{config.units.map(u=><option key={u}>{u}</option>)}</select></label>
      {draft.tab==='Explore'?<><div className="form-pair"><NumberControl label="Target value" value={inputs.target} min={0} onChange={v=>setInput('target',v)}/><NumberControl label="Already survived" value={inputs.age} min={0} onChange={v=>setInput('age',v)}/></div><label>Failure percentiles (%)<input value={inputs.life_percentiles} onChange={e=>setInput('life_percentiles',e.target.value)}/></label><label className="explorer-check"><input type="checkbox" checked={inputs.compare_enabled} onChange={e=>setInput('compare_enabled',e.target.checked)}/>Compare a second scenario</label>{scenario('e','Scenario A')}{inputs.compare_enabled&&scenario('c','Scenario B')}</>:<><h3>Sample from Scenario A · {inputs.e_model}</h3><NumberControl label="Sample size" value={inputs.sample_size} min={1} max={10000} step="1" onChange={v=>setInput('sample_size',v)}/><NumberControl label="Random seed" value={inputs.seed} min={0} max={4294967295} step="1" onChange={v=>setInput('seed',v)}/><label className="explorer-check"><input type="checkbox" checked={inputs.censor_enabled} onChange={e=>setInput('censor_enabled',e.target.checked)}/>Right censor at a fixed time</label><NumberControl label="Observation end" value={inputs.censor_time} min={1e-9} disabled={!inputs.censor_enabled} onChange={v=>setInput('censor_time',v)}/></>}
      
    </section><section className="explorer-results" aria-busy={!!status}>
      <div className="preview-status" role="status">{status || (ready ? result?.saved?'Saved result · original inputs':'Live preview · not saved' : '')}</div>
      {error&&<div className="calculation-error" role="alert">{error}<button onClick={()=>setRetry(v=>v+1)}>Retry preview</button></div>}
      {draft.tab==='Explore'?<><label className="result-table-picker">Chart<select aria-label="Explorer chart" value={draft.plot} onChange={e=>update({plot:e.target.value})}>{config.plots.map(p=><option key={p}>{p}</option>)}</select></label><div className={!ready?'explorer-updating':''}>{plot?<Suspense fallback={<p role="status">Loading chart…</p>}><SavedPlot plot={plot} label={draft.plot+' distribution plot'}/></Suspense>:<div className="explorer-chart-empty">{run?'This older saved result contains only a Survival plot.':'Calculating distribution curves…'}{run&&<button onClick={()=>{setResult(undefined);setRetry(v=>v+1);}}>Generate all chart views</button>}</div>}</div>
        {run&&<><h3>Estimates ({run.settings.unit})</h3><DataTable key={run.id+'comparison'} table={run.result.comparison as Table}/><h3>Life percentiles ({run.settings.unit})</h3><DataTable key={run.id+'quantiles'} table={run.result.quantiles as Table}/></>}
      </>:sample?<><div className="result-highlights"><div><span>Simulated failures</span><strong>{failures}</strong></div><div><span>Right censored</span><strong>{sample.data.length-failures}</strong></div></div><p className="field-help">Synthetic sample · {run!.settings.e_model as string} · seed {String(run!.settings.seed)}</p><DataTable key={run!.id+'sample'} table={sample}/><DatasetLibrary project={project} workspace="life" inputs={{rows:sample.data.map(row=>Object.fromEntries(sample.columns.map((c,i)=>[c,row[i]]))),unit:inputs.unit,engineering_evidence:{origin:'Synthetic',source_run:run!.id,seed:inputs.seed,model:inputs.e_model}}} patch={()=>{}} ownerId={draft.ownerId} onReference={()=>{}} onSaved={onSaved}/><div className="result-actions"><button disabled={!ready} onClick={()=>download('simulated-observations.csv',csv(sample),'text/csv')}>Download sample CSV</button><button disabled={!ready||negative||saving} onClick={()=>void save().then(saved=>{if(saved)onLifeData(draft.ownerId,saved);})}>Use sample in Life Data</button></div>{negative&&<p className="calculation-error">Negative times are retained in the download. They cannot be sent to Life Data.</p>}{failures<3&&<p className="field-help">Life Data fitting needs at least three failures.</p>}</>:<p>Calculating synthetic observations…</p>}
      {run?.result.notices.map((n,i)=><p className="information-line" key={i}>{n}</p>)}
      {run&&<div className="result-actions"><button disabled={!ready} onClick={()=>download('exploration.json',JSON.stringify(run,null,2),'application/json')}>Download full result</button><button disabled={!ready} onClick={()=>download('explorer-estimates.csv',csv(run.result.comparison as Table),'text/csv')}>Download estimates</button><button disabled={!ready} onClick={()=>download('explorer-percentiles.csv',csv(run.result.quantiles as Table),'text/csv')}>Download percentiles</button></div>}

      {run&&ready&&<EvidenceLink key={run.id} run={run} project={project} onSaved={onSaved} saveResult={result?.saved?undefined:save}/>}
      {run&&<ArtifactDownloads run={run} jobId={result?.saved?undefined:result?.jobId} disabled={!ready}/>}
    </section></div>{run&&<footer className="analysis-explanations"><details className="assumptions"><summary>Model assumptions</summary>{(run?.assumptions as string[]||[]).map((n,i)=><p key={i}>{n}</p>)}</details></footer>}</div>;
}
