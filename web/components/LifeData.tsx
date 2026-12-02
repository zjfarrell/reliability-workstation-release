import DatasetLibrary from './DatasetLibrary';
import {apiFetch as fetch} from '../api';
import {useEffect,useState} from 'react';
import AllocationRequirement from './AllocationRequirement';
import type {Project,Part,SavedRun} from '../../services/project-api/store';
import LiveAnalysis,{NumericControl,SelectControl,type Values} from './LiveAnalysis';
import DatasetEditor,{type DataRow} from './DatasetEditor';
import {Button,Disclosure,ToggleChip} from '../ui';

type LifeConfig={values:Values;models:string[];model_specs:Record<string,{curve_ci:boolean;compound:boolean}>;plots:string[];diagnostic_views:string[];ci_views:string[];methods:Record<string,string>;optimizers:string[];fit_keys:string[];evidence_fields:Record<string,string>;origins:string[];metric_guide:string[][]};
export default function LifeData({project,selected,runs,initialRun,sampleRun,onSaved}:{project:Project;parts:Part[];selected:string;runs:SavedRun[];familyParts:Record<string,string>;initialRun?:string;sampleRun?:SavedRun;onSaved:()=>unknown}){
  const [config,setConfig]=useState<LifeConfig>(),[error,setError]=useState('');
  useEffect(()=>{void fetch('/api/life-config').then(async response=>{const value=await response.json();if(!response.ok)throw new Error(value.error);setConfig(value);}).catch(e=>setError(e.message));},[]);
  if(!config)return <p role={error?'alert':'status'}>{error||'Loading Life Data…'}</p>;
  const sample=sampleRun?.result.sample as {columns:string[];data:unknown[][]}|undefined;
  const sampleRows=sample?.data.map(row=>Object.fromEntries(['Time','Status','Count'].map(key=>[key,row[sample.columns.indexOf(key)]]))) as DataRow[]|undefined;
  const values=sampleRun&&sampleRows?{...config.values,rows:sampleRows,models:[sampleRun.settings.e_model],selected:sampleRun.settings.e_model,unit:sampleRun.settings.unit,engineering_evidence:{origin:'Synthetic',reference:'Distribution Explorer run '+sampleRun.id+'; seed '+sampleRun.settings.seed}}:config.values;
  return <LiveAnalysis id="life" title="Life Data Analysis" values={values} fitKeys={config.fit_keys} project={project} runs={runs} initialRun={initialRun} initialOwnerId={selected} startFresh={!!sampleRun} onSaved={onSaved} explanations={<details><summary>Fit metric definitions</summary>{config.metric_guide.map(([label,text])=><p key={label}><strong>{label}: </strong>{text}</p>)}</details>}>
  {({inputs:s,set:setValue,patch,run,ready,ownerId,dependencies,setDependencies,datasetRef,setDatasetRef})=>{
    const models=s.models as string[],rows=s.rows as DataRow[],evidence=s.engineering_evidence as Record<string,string>;
    const set=(key:string,value:unknown)=>{if(config.fit_keys.includes(key)||['selected','gof_design','gof_replicates','gof_seed','life_percentiles'].includes(key))patch({[key]:value,gof_request:''});else setValue(key,value);};
    const diagnostic=config.diagnostic_views.includes(String(s.plot_view)),ci=config.ci_views.includes(String(s.plot_view)),spec=config.model_specs[String(s.selected)];
    const eligible=run?.result.gof_eligibility as string|undefined;
    const plotOptions=Object.entries({show_points:'Data points',show_fitted_ci:'Fitted curve confidence interval',show_all:'Compare fitted curves',show_km:'Kaplan–Meier',show_km_ci:'Kaplan–Meier confidence interval',show_components:'Show components'}).filter(([key])=>key!=='show_components'||spec?.compound);
    const plotDisabled=(key:string)=>key.startsWith('show_km')?!ci:key==='show_fitted_ci'?!(spec?.curve_ci&&(ci||s.plot_view==='Distribution probability')):key==='show_points'?diagnostic||['Censor-aware histogram','Likelihood contours'].includes(String(s.plot_view)):key==='show_all'?s.plot_view==='Likelihood contours':false;
    const common=config.models.slice(0,4);
    const failures=rows.filter(row=>row.Status==='Failed').reduce((total,row)=>total+Number(row.Count||1),0);
    const units=rows.reduce((total,row)=>total+Number(row.Count||1),0);
    return <div className="ws-life-inputs">
      <Disclosure title="Data" defaultOpen summary={`${units} units · ${failures} failed · ${String(s.unit)}`}>
        <DatasetLibrary project={project} workspace="life" inputs={s} patch={patch} reference={datasetRef} onReference={setDatasetRef} ownerId={ownerId} onSaved={onSaved}/>
        <SelectControl label="Time unit" value={String(s.unit)} options={['hours','cycles','days','months','years','minutes','seconds','fraction']} onChange={v=>set('unit',v)}/>
        <DatasetEditor label="Life observations" columns={['Time','Status','Count']} numeric={['Time','Count']} rows={rows} options={{Status:['Failed','Censored']}} defaults={{Status:'Failed',Count:1}} example={config.values.rows as DataRow[]} onChange={rows=>patch({rows,gof_request:'',engineering_evidence:{origin:'Unspecified'}})}/>
      </Disclosure>
      <Disclosure title="Models" defaultOpen summary={models.length?models.slice(0,3).join(', ')+(models.length>3?` +${models.length-3}`:''):'None chosen'}>
        <div className="ui-chips" role="group" aria-label="Distribution presets">
          <ToggleChip pressed={models.length===common.length&&common.every(m=>models.includes(m))} onChange={()=>set('models',common)}>Common {common.length}</ToggleChip>
          <ToggleChip pressed={models.length===config.models.length} onChange={()=>set('models',[...config.models])}>All {config.models.length}</ToggleChip>
        </div>
        <fieldset className="ws-chip-set"><legend>Distributions to fit</legend><div className="ui-chips">{config.models.map(model=><ToggleChip key={model} pressed={models.includes(model)} onChange={on=>set('models',on?[...models,model]:models.filter(m=>m!==model))}>{model}</ToggleChip>)}</div></fieldset>
        <NumericControl label="Confidence (%)" min={.01} max={99.99} value={s.confidence} onChange={v=>set('confidence',v)}/>
      </Disclosure>
      <Disclosure title="Fitting method" summary={`${config.methods[String(s.method)]||String(s.method)} · ${String(s.optimizer)}`}>
        <label>Fitting method<select value={String(s.method)} onChange={e=>set('method',e.target.value)}>{Object.entries(config.methods).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
        <SelectControl label="Optimizer" value={String(s.optimizer)} options={config.optimizers} disabled={s.method!=='MLE'} onChange={v=>set('optimizer',v)}/>
        {Object.entries({force_beta:'Fixed Weibull shape β',normal_sigma:'Fixed Normal σ',lognormal_sigma:'Fixed Lognormal σ'}).map(([key,label])=><NumericControl key={key} label={label} value={s[key]??''} min={.000001} onChange={v=>set(key,v===''?null:v)}/>)}
      </Disclosure>
      <Disclosure title="Results to show" defaultOpen summary={`${String(s.selected)} · ${String(s.plot_view)}`}>
        <SelectControl label="Model to explore" value={String(s.selected)} options={[...new Set([...Object.keys(run?.result.fits||{}),...models])]} onChange={v=>set('selected',v)}/>
        <NumericControl label={'Estimate survival at ('+String(s.unit)+')'} value={s.mission} min={0} max={1e12} onChange={v=>set('mission',v)}/>
        <label>Failure percentiles (%)<input value={String(s.life_percentiles)} onChange={e=>set('life_percentiles',e.target.value)}/></label>
        <SelectControl label="Chart" value={String(s.plot_view)} options={config.plots} onChange={v=>set('plot_view',v)}/>
        {diagnostic&&<SelectControl label="Reference" value={String(s.diagnostic_reference)} options={['Observed data',...Object.keys(run?.result.fits||{})]} onChange={v=>set('diagnostic_reference',v)}/>}
        {s.plot_view==='Censor-aware histogram'&&<NumericControl label="Histogram bins" value={s.histogram_bins} min={3} max={60} step="1" onChange={v=>set('histogram_bins',v)}/>}
        {s.plot_view==='Likelihood contours'&&<NumericControl label="Parameter range" value={s.contour_span} min={.25} max={3} step="0.25" onChange={v=>set('contour_span',v)}/>}
        {plotOptions.map(([key,label])=><label className="checkbox-label" key={key}><input type="checkbox" checked={!!s[key]} disabled={plotDisabled(key)} onChange={e=>set(key,e.target.checked)}/>{label}</label>)}
        {ci&&spec?.curve_ci&&!!s.show_fitted_ci&&<SelectControl label="Confidence bounds on" value={String(s.ci_orientation)} options={['Reliability','Time']} onChange={v=>set('ci_orientation',v)}/>}
      </Disclosure>
      <Disclosure title="Requirement" summary="Allocated reliability target">
        <AllocationRequirement inputs={s} kind="life" runs={runs} ownerId={ownerId} dependencies={dependencies} setDependencies={setDependencies} patch={patch} run={ready?run:undefined}/>
      </Disclosure>
      <Disclosure title="Engineering evidence" summary={evidence.origin||'Unspecified'}>
        <SelectControl label="Evidence origin" value={evidence.origin} options={config.origins} onChange={origin=>set('engineering_evidence',{...evidence,origin})}/>
        {Object.entries(config.evidence_fields).map(([key,label])=><label key={key}>{label}<textarea rows={2} maxLength={2000} value={evidence[key]||''} onChange={e=>set('engineering_evidence',{...evidence,[key]:e.target.value})}/></label>)}
      </Disclosure>
      <Disclosure title="Goodness-of-fit tests" summary={`${String(s.gof_replicates)} bootstrap replicates`}>
        <SelectControl label="Censoring design" value={String(s.gof_design)} options={['Not specified','Common fixed end']} onChange={v=>set('gof_design',v)}/>
        <SelectControl label="Bootstrap replicates" value={String(s.gof_replicates)} options={['199','499','999','1999']} onChange={v=>set('gof_replicates',Number(v))}/>
        <NumericControl label="Simulation seed" value={s.gof_seed} min={0} max={2**32-1} step="1" onChange={v=>set('gof_seed',v)}/>
        {eligible&&<p className="field-help">{eligible}</p>}
        <Button disabled={!ready||!!eligible} onClick={()=>setValue('gof_request',JSON.stringify([s.selected,...config.fit_keys.map(k=>s[k]),s.gof_design,s.gof_replicates,s.gof_seed,s.life_percentiles]))}>Run goodness-of-fit tests</Button>
      </Disclosure>
    </div>;
  }}</LiveAnalysis>;
}
