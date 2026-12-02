import {useState} from 'react';
import {convertMission} from '../units';
import type {SavedRun} from '../../services/project-api/store';
import type {Controls} from './LiveAnalysis';
type Group={id:string;kind?:string;system_id?:string;part_id:string;part:string;revision:string;instances:string[];reliability:number;confidence:number;conditions:Record<string,unknown>;condition_label:string};
/**
 * A target allocated to this owner by a saved allocation: a Part's for its analyses and test plans,
 * or a subsystem's for its System's own allocation and prediction.
 */
export default function AllocationRequirement({kind,runs,ownerId,dependencies,setDependencies,patch,run,inputs}:{kind:'life'|'planning'|'system'|'system_allocation';runs:SavedRun[]}&Pick<Controls,'ownerId'|'dependencies'|'setDependencies'|'patch'|'run'|'inputs'>){
  const [error,setError]=useState('');
  const system=kind==='system'||kind==='system_allocation';
  const mine=(g:Group)=>system?g.kind==='subsystem'&&g.system_id===ownerId:g.part_id===ownerId&&(g.kind||'part')==='part';
  const options=[...runs].reverse().filter(r=>r.workspace==='system_allocation'&&r.owner.id!==ownerId).flatMap(run=>(run.result.groups as Group[]||[]).filter(mine).map(group=>({run,group,key:run.id+'/'+group.id})));
  const value=dependencies.allocation?dependencies.allocation.run_id+'/'+dependencies.allocation.group_id:'';
  const chosen=options.find(o=>o.key===value),assessment=run?.allocation_assessment as {status:string;lower?:number;point?:number;detail?:string}|undefined;
  if(!options.length&&!value)return null;
  function apply(key:string){setError('');try{const option=options.find(o=>o.key===key),next={...dependencies};delete next.allocation;if(option){next.allocation={run_id:option.run.id,group_id:option.group.id};const settings=option.run.settings;const conditions=String(settings.conditions)+(Object.keys(option.group.conditions).length?'; '+option.group.condition_label:'');patch({...(kind==='system_allocation'?{unit:settings.unit,mission:settings.mission,target:option.group.reliability*100,confidence:option.group.confidence*100,conditions:String(settings.conditions),criterion:String(settings.criterion)}:{}),...(kind==='system'?{unit:settings.unit,mission:settings.mission}:{}),...(kind==='planning'?{unit:settings.unit,mission:settings.mission,mode:'Plan a test',reliability:option.group.reliability*100,confidence:option.group.confidence*100,allowed_failures:0,conditions,criterion:settings.criterion}:{}),...(kind==='life'?{mission:convertMission(settings.mission,String(settings.unit),String(inputs.unit)),gof_request:''}:{})});if(kind==='planning')delete next.protocol;}setDependencies(next);}catch(e){setError((e as Error).message);}}
  return <section className="control-section"><h3 className="section-heading">Allocated requirement</h3><label>{system?'Allocated System target':'Saved Part target'}<select value={value} onChange={e=>apply(e.target.value)}><option value="">No allocated requirement</option>{options.map(o=><option key={o.key} value={o.key}>{o.run.owner.name} · {o.group.part} · {(o.group.reliability*100).toPrecision(6)}% · {o.run.id.slice(0,8)}</option>)}</select></label>{chosen&&<><p>{(chosen.group.reliability*100).toPrecision(6)}% reliability at {String(chosen.run.settings.mission)} {chosen.run.settings.unit}, with {(chosen.group.confidence*100).toPrecision(6)}% one-sided confidence.</p><p>{system?'System':'Part'} revision: {chosen.group.revision||'unspecified'}. Instances: {chosen.group.instances.join(', ')}.</p><p>{String(chosen.run.settings.conditions)} · {String(chosen.run.settings.criterion)}</p><button onClick={()=>apply(value)}>Apply allocated targets</button></>}{error&&<p role="alert">{error}</p>}{assessment&&<p><strong>{assessment.status}</strong>{assessment.lower!=null?' · lower bound '+(assessment.lower*100).toPrecision(6)+'%':''}{assessment.detail?' · '+assessment.detail:''}</p>}</section>;
}
