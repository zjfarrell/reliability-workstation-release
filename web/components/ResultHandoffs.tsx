import {useState} from 'react';
import {apiFetch} from '../api';
import type {Asset,SavedRun} from '../../services/project-api/store';
export default function ResultHandoffs({run}:{run:SavedRun}){
  const [group,setGroup]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const allocation=run.workspace==='system_allocation',mission=run.workspace==='mission'&&run.result.metric==='Reliability',mechanism=run.workspace==='physics_mechanism'&&['Arrhenius','Hallberg–Peck','Black’s equation'].includes(String(run.settings.mechanism));
  if(!allocation&&!mission&&!mechanism)return null;
  const groups=run.result.groups as {id:string;part:string}[]||[];
  async function create(operation:string,kind?:string,all=false){setError('');setBusy(true);try{const r=await apiFetch('/api/handoffs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:crypto.randomUUID(),run_id:run.id,operation,kind,group_ids:all?groups.map(g=>g.id):[group||groups[0]?.id]})}),data=await r.json();if(!r.ok)throw Error(data.error);const asset=data.analyses[0] as Asset,tool=asset.workspace==='alt_dual'?'alt':asset.workspace;window.location.assign('?'+new URLSearchParams({view:tool==='life'?'life':'tools',tool,analysis:asset.id,part:asset.owner_id||''}));}catch(e){setError((e as Error).message);setBusy(false);}}
  return <section><h3>Linked work</h3><fieldset disabled={busy}>{allocation?<><label>Part requirement<select value={group||groups[0]?.id||''} onChange={e=>setGroup(e.target.value)}>{groups.map(g=><option key={g.id} value={g.id}>{g.part}</option>)}</select></label><button onClick={()=>void create('allocation','planning')}>Create Part test plan</button><button onClick={()=>void create('allocation','life')}>Create Part data analysis</button><button onClick={()=>void create('allocation','planning',true)}>Create test plans for all Parts</button></>:mission?<button onClick={()=>void create('mission_plan')}>Create test plan for this mission</button>:<button onClick={()=>void create('mechanism_alt')}>Fit this model from test data → ALT</button>}</fieldset>{error&&<p role="alert">{error}</p>}</section>;
}
