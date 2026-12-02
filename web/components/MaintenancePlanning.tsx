import type {Project,SavedRun} from '../../services/project-api/store';
import LiveAnalysis,{NumericControl,SelectControl,type Controls,type Values} from './LiveAnalysis';
export type MaintenanceConfig = {values:Values;policies:string[];units:string[]};
export default function MaintenancePlanning({config,project,runs,initialRun,onSaved}:{config:MaintenanceConfig;project:Project;runs:SavedRun[];initialRun?:string;onSaved:()=>unknown}) {
  return <LiveAnalysis id="maintenance" title="Maintenance Planning" values={config.values} project={project} runs={runs} initialRun={initialRun} onSaved={onSaved}>{controls=><MaintenanceControls {...controls} config={config} runs={runs}/>}</LiveAnalysis>;
}
function MaintenanceControls({config,runs,inputs:s,set,patch,dependencies,setDependencies,ownerId}:Controls&{config:MaintenanceConfig;runs:SavedRun[]}) {
  const minimal=s.maintenance_policy!=='Age replacement',key=minimal?'minimal_source':'source';
  const sources=runs.filter(r=>minimal?r.workspace==='repairable'&&!!r.result.model:(r.workspace||'life')==='life'&&r.owner.id===ownerId&&!!r.result.fits.Weibull);
  const source=sources.find(r=>r.id===dependencies[key]?.run_id);
  const unitKey=minimal?'minimal_unit':'unit';
  const num=(key:string,label:string)=><NumericControl label={label} min={1e-9} value={s[key]} onChange={v=>set(key,v)}/>;
  return <><SelectControl label="Maintenance policy" value={String(s.maintenance_policy)} options={config.policies} onChange={v=>set('maintenance_policy',v)}/>
    <label>Model source<select value={source?.id||''} onChange={e=>{const found=sources.find(r=>r.id===e.target.value),next={...dependencies};delete next[key];if(found){next[key]={run_id:found.id,...(!minimal?{model:'Weibull'}:{})};const unit=found.settings.unit;if(unit!==s[unitKey])patch({[unitKey]:unit,[minimal?'minimal_interval':'current_interval']:minimal?Math.exp(Math.log(Number((found.result.model as Record<string,unknown>).reference))-Number((found.result.model as Record<string,unknown>).log_mcf)/Number((found.result.model as Record<string,unknown>).beta)):found.result.fits.Weibull.parameters.alpha});}setDependencies(next);}}><option value="">{minimal?'Specified power-law parameters':'Specified Weibull parameters'}</option>{sources.map(r=><option key={r.id} value={r.id}>{r.analysis_name} · {r.owner.name} · {r.id.slice(0,8)}</option>)}</select></label>
    {source?<p className="field-help">Pinned {minimal?'power-law recurrent-event':'Weibull lifetime'} model · {source.owner.name} · {source.settings.unit}</p>:<div className="form-pair">{num(minimal?'minimal_alpha':'alpha',minimal?'Characteristic age η':'Weibull scale α')}{num(minimal?'minimal_beta':'beta',minimal?'Power-law exponent β':'Weibull shape β')}</div>}
    <SelectControl label="Operating time unit" value={String(s[unitKey])} options={config.units} disabled={!!source} onChange={v=>set(unitKey,v)}/><label>Currency / cost unit<input value={String(s.currency)} maxLength={20} onChange={e=>set('currency',e.target.value)}/></label>
    {minimal?<>{num('minimal_scheduled_cost','Scheduled replacement cost')}{num('minimal_repair_cost','Minimal repair cost per failure')}{num('minimal_interval','Current scheduled interval')}</>:<>{num('preventive_cost','Preventive replacement cost')}{num('corrective_cost','Corrective replacement cost')}{num('current_interval','Current replacement interval')}</>}
  </>;
}
