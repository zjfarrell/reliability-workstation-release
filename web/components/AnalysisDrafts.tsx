import {useState} from 'react';
import {apiFetch} from '../api';
import type {Asset,Project} from '../../services/project-api/store';
import type {DatasetReference,References,Values} from './LiveAnalysis';
export type AnalysisDraft={analysisRef?:DatasetReference;datasetRef?:DatasetReference;ownerId:string;name:string;inputs:Values;dependencies:References};
export const latestAssets=(assets:Asset[]=[])=>[...new Map(assets.map(a=>[a.id,a])).values()];
export function assetDraft(asset:Asset,project:Project,defaults:Values):AnalysisDraft{
  const ref=(asset.dataset_reference||(project.legacy_document&&asset.revision===1&&!asset.inputs?{id:asset.dataset_id,revision:1}:undefined)) as DatasetReference|undefined;
  const dataset=(project.datasets||[]).filter(d=>d.id===(ref?.id||asset.dataset_id)&&(!ref||d.revision===ref.revision)).at(-1);
  return {analysisRef:{id:asset.id,revision:asset.revision},datasetRef:dataset?{id:dataset.id,revision:dataset.revision}:undefined,ownerId:asset.owner_id||project.parts[0]?.id||project.systems[0]?.id||'',name:asset.name,inputs:Object.fromEntries(Object.entries({...structuredClone(defaults),...asset.settings,...asset.view,...(dataset?{...dataset.metadata as Values,rows:structuredClone(dataset.rows||[]),engineering_evidence:dataset.engineering_evidence||{origin:'Unspecified'}}:{}),...asset.inputs as Values,...(asset.workspace==='alt_dual'?{dual:true}:{})}).filter(([key])=>key in defaults)),dependencies:structuredClone(asset.dependencies||{}) as References};
}
export default function AnalysisDrafts({project,workspace,draft,onLoad,onSaved,onReference}:{project:Project;workspace:string;draft:AnalysisDraft;onLoad:(a:Asset)=>void;onSaved:()=>unknown;onReference:(r:DatasetReference)=>void}){
  const items=latestAssets(project.analyses).filter(a=>(a.workspace===workspace||workspace==='alt'&&a.workspace==='alt_dual')&&!a.archived&&a.owner_id===draft.ownerId);
  const selected=items.find(a=>a.id===draft.analysisRef?.id);
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  async function save(copy:boolean){setBusy(true);setError('');try{const asset={fmea_origin:selected?.fmea_origin,id:copy?crypto.randomUUID():draft.analysisRef?.id||crypto.randomUUID(),name:copy?draft.name.slice(0,95)+' copy':draft.name,workspace,owner_id:draft.ownerId,revision:0,inputs:draft.inputs,settings:draft.inputs,dependencies:draft.dependencies,dataset_reference:draft.datasetRef,dataset_id:draft.datasetRef?.id};const r=await apiFetch('/api/assets/analyses',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:crypto.randomUUID(),asset,expected_version:copy?0:draft.analysisRef?.revision||0})}),data=await r.json();if(!r.ok)throw Error(data.error);await onSaved();onLoad(data.asset);onReference({id:data.asset.id,revision:data.asset.revision});}catch(e){setError((e as Error).message);}finally{setBusy(false);}}
  return <section className="ws-drafts">{selected&&<p className="field-help">Current draft: {selected.name}</p>}<label>Open draft<select value={selected?.id||''} onChange={e=>{const asset=items.find(a=>a.id===e.target.value);if(asset)onLoad(asset);}}><option value="">Choose saved inputs</option>{items.map(a=><option key={a.id} value={a.id}>{a.name} · v{a.revision}</option>)}</select></label><div className="result-actions"><button disabled={busy||!draft.ownerId} onClick={()=>void save(false)}>Save inputs</button><button disabled={busy||!draft.ownerId} onClick={()=>void save(true)}>Save inputs as copy</button></div>{error&&<p role="alert">{error}</p>}</section>;
}
