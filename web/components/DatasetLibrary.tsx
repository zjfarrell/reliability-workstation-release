import {useState} from 'react';
import {apiFetch as fetch} from '../api';
import type {Asset,Project} from '../../services/project-api/store';
import type {DatasetReference,Values} from './LiveAnalysis';
export default function DatasetLibrary({project,workspace,inputs,patch,reference,onReference,ownerId,onSaved}:{project:Project;workspace:string;inputs:Values;patch:(v:Partial<Values>)=>void;reference?:DatasetReference;onReference:(v:DatasetReference|undefined)=>void;ownerId:string;onSaved:()=>unknown}){
  const versions=(project.datasets||[]).filter(d=>d.workspace===workspace&&!d.archived),selected=versions.find(d=>d.id===reference?.id&&d.revision===reference.revision);
  const [name,setName]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  async function load(key:string){
    const dataset=versions.find(d=>d.id+'/'+d.revision===key);
    if(!dataset){onReference(undefined);return;}
    setBusy(true);setError('');
    try{
      const metadata=dataset.metadata as Values||{};
      let controls:Values={};
      if(selected?.id===dataset.id&&JSON.stringify(selected.unit_changes)!==JSON.stringify(dataset.unit_changes)){
        const response=await fetch('/api/datasets/transform',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({asset:dataset,metadata,inputs,operation:'convert_controls'})}),data=await response.json();
        if(!response.ok)throw Error(data.error);controls=data.inputs;
      }
      patch({...metadata,...controls,rows:structuredClone(dataset.rows||[]),...('engineering_evidence' in inputs?{engineering_evidence:dataset.engineering_evidence||{origin:'Unspecified'},gof_request:''}:{})});
      onReference({id:dataset.id,revision:dataset.revision});setName(dataset.name);
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  async function save(duplicate:boolean){setBusy(true);setError('');try{const source=!duplicate?selected:undefined;const keys=['unit',...(['alt','alt_dual'].includes(workspace)?['stress_type','stress_unit','stress_name','stress_custom_unit',...(workspace==='alt_dual'?['stress_type2','stress_unit2','stress_name2','stress_custom_unit2']:[])]:[])];const asset:Asset={id:source?.id||crypto.randomUUID(),name:name.trim()||source?.name||'Observations',workspace,revision:source?.revision||0,owner_id:source?.owner_id||ownerId,rows:structuredClone(inputs.rows as Record<string,unknown>[]),metadata:Object.fromEntries(keys.map(k=>[k,inputs[k]])),engineering_evidence:inputs.engineering_evidence||{origin:'Unspecified'}};const r=await fetch('/api/assets/datasets',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:crypto.randomUUID(),asset,expected_version:source?.revision||0})}),data=await r.json();if(!r.ok)throw Error(data.error);onReference({id:data.asset.id,revision:data.asset.revision});setName(data.asset.name);await onSaved();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  return <section className="control-section"><h3 className="section-heading">Dataset library{selected?' · '+selected.name+' v'+selected.revision:''}</h3><fieldset disabled={busy}><label>Saved dataset version<select value={selected?selected.id+'/'+selected.revision:''} onChange={e=>void load(e.target.value)}><option value="">Working observations</option>{[...versions].reverse().map(d=><option key={d.id+'/'+d.revision} value={d.id+'/'+d.revision}>{d.name} · v{d.revision} · {d.rows?.length||0} rows</option>)}</select></label><label>Dataset name<input value={name||selected?.name||''} maxLength={100} onChange={e=>setName(e.target.value)}/></label><button onClick={()=>void save(false)}>{selected?'Save new dataset version':'Save dataset'}</button>{selected&&<button onClick={()=>void save(true)}>Save as new dataset</button>}</fieldset>{error&&<p role="alert">{error}</p>}</section>;
}
