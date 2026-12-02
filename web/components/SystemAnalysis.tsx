import SystemDiagram, {type Uncertainty} from './SystemDiagram';
import SystemDesigner from '../analysis/SystemDesigner';
import PhaseResults from '../analysis/PhaseResults';
import {ImportanceResults} from '../analysis/ImportanceResults';
import {convertSpares,embedMission,missionIssues,missionLength,missionStale,pruneModes,upgradeDraft,type Mission} from '../analysis/mission';
import {walk, type SystemNode as TreeNode} from '../analysis/systemTree';
import {latestDesignRun, readTrail, stalePins, startingDesign, updateAllPins} from '../analysis/subsystems';
import {itemUrl, navigate, pageUrl, resultUrl} from '../navigation';
import AllocationRequirement from './AllocationRequirement';
import {Banner, Button, Panel, Tabs} from '../ui';
import {apiFetch as fetch} from '../api';
import {useEffect,useRef,useState} from 'react';
import type {Project,SavedRun} from '../../services/project-api/store';
import LiveAnalysis,{NumericControl,SelectControl,type Controls,type Values,type References} from './LiveAnalysis';
export type SystemsConfig={values:Values;plots:string[];methods:Record<string,string>;grades:Record<string,[string,string]>};
type Ref={run_id:string;model:string};
export type SystemNode=TreeNode;
type Source=Ref&{kind:string;owner_id:string;name:string;created_at:string;unit:string};
type Group={id:string;part:string;revision:string;instances:string[];condition_label:string};
type Rule={fixed?:number|string|null;[key:string]:number|string|null|undefined};
type Node=SystemNode;
async function request<T>(url:string,body?:object):Promise<T>{const r=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:undefined),value=await r.json();if(!r.ok)throw Error(value.error||'Request failed.');return value;}
/** The System page's design tabs each show one view of the design; elsewhere the views are tabs inside the panel. */
export type DesignView='design'|'calculated';
export default function SystemAnalysis({id,title,config,project,runs,initialRun,onSaved,view}:{id:string;title:string;config:SystemsConfig;project:Project;runs:SavedRun[];initialRun?:string;onSaved:()=>unknown;view?:DesignView}){
  const [selected,setSelected]=useState('');
  const [uncertainty,setUncertainty]=useState<Uncertainty>();
  useEffect(()=>setUncertainty(undefined),[id]);
  const [sources,setSources]=useState<Source[]>([]),[error,setError]=useState('');
  useEffect(()=>{void request<{sources:Source[]}>('/api/mission-models').then(r=>setSources(r.sources.filter(s=>['life','alt'].includes(s.kind)))).catch(e=>setError(e.message));},[runs.length]);
  return <>{error&&<p role="alert">{error}</p>}<LiveAnalysis key={id} id={id} title={title} owner="system" compact={!!view&&view!=='calculated'} heading={!view} values={config.values} project={project} runs={runs} initialRun={initialRun} onSaved={onSaved} explanations={id!=='system_comparison'&&uncertainty?.status&&<details className="system-calculations"><summary>Uncertainty details</summary><p>{uncertainty.status==='available'?'Approximate confidence intervals from saved fit covariance':'System confidence intervals unavailable'}</p>{uncertainty.target_lower!=null&&uncertainty.target_upper!=null&&<p>Reliability interval: {(uncertainty.target_lower*100).toPrecision(6)}% to {(uncertainty.target_upper*100).toPrecision(6)}%.</p>}{[...uncertainty.issues||[],...uncertainty.notes||[]].map((text,i)=><p key={i}>{text}</p>)}</details>} overview={controls=>id!=='system_comparison'&&controls.dependencies.tree?<SystemWorkspace controls={controls} fixed={view} allocation={id==='system_allocation'} project={project} runs={runs} sources={sources} selected={selected} onSelect={setSelected} onUncertainty={setUncertainty}/>:null} resultFooter={run=>id==='system_allocation'?<LinkedRequirements allocation={run} runs={runs}/>:null}>{controls=><SystemControls {...controls} selected={selected} onSelect={setSelected} id={id} config={config} project={project} runs={runs} sources={sources}/>}</LiveAnalysis></>;
}
function LinkedRequirements({allocation,runs}:{allocation:SavedRun;runs:SavedRun[]}){
  const linked=runs.filter(r=>(r.allocation_requirement as {allocation_run_id?:string}|undefined)?.allocation_run_id===allocation.id);
  const subsystems=(allocation.result.groups as {id:string;kind?:string;system_id?:string;part:string;reliability:number}[]|undefined||[]).filter(g=>g.kind==='subsystem'&&g.system_id);
  return <section>{subsystems.length>0&&<><h3>Subsystem targets</h3><ul className="ms-issues">{subsystems.map(g=><li key={g.id}>{g.part} · {(g.reliability*100).toPrecision(6)}% <button type="button" className="ms-link" onClick={()=>navigate(itemUrl(g.system_id!,'analyses'))}>Open {g.part}</button></li>)}</ul></>}<h3>Linked requirement evidence</h3>{linked.length?<div className="workspace-table-wrap" role="region" aria-label="Linked requirement evidence" tabIndex={0}><table className="workspace-table"><thead><tr><th>Item</th><th>Analysis</th><th>Assessment</th><th/></tr></thead><tbody>{linked.map(run=><tr key={run.id}><td>{run.owner.name}</td><td>{run.analysis_name}</td><td>{String((run.allocation_assessment as {status?:string}|undefined)?.status||'Not evaluated')}</td><td><a className="button secondary" href={resultUrl(run)}>Open result</a></td></tr>)}</tbody></table></div>:<p>No evidence linked yet.</p>}</section>;
}
function SystemControls({id,config,project,runs,inputs:s,set,patch,dependencies,setDependencies,ownerId,run,ready}:Controls&{selected:string;onSelect:(id:string)=>void;id:string;config:SystemsConfig;project:Project;runs:SavedRun[];sources:Source[]}){
  const allocation=id==='system_allocation',compare=id==='system_comparison',tree=dependencies.tree as unknown as Node|undefined,designs=(dependencies.designs as unknown as string[])||[];
  const [groups,setGroups]=useState<Group[]>([]),[error,setError]=useState('');
  const mission=dependencies.mission as unknown as Mission|undefined,length=mission?missionLength(mission,String(s.unit)):undefined;
  const missions=(project.missions||[]).filter(entry=>!entry.archived||entry.id===mission?.id),profiles=project.profiles||[];
  const chooseMission=(id:string)=>{const {mission:_,...rest}=dependencies,chosen=missions.find(entry=>entry.id===id);setDependencies((chosen?{...rest,mission:embedMission(chosen,profiles)}:rest) as unknown as References);};
  const missionProblems=mission&&tree?missionIssues(mission,tree,String(s.unit),runs):[];
  // A new design or allocation starts from the System's latest saved design.
  // eslint-disable-next-line react-hooks/exhaustive-deps -- seeds a starting design once per comparison mode
  useEffect(()=>{if(!compare&&!tree)setDependencies({...dependencies,...startingDesign(runs,ownerId,allocation)} as unknown as References);},[compare,tree]);
  const treeSignature=JSON.stringify(tree);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on a signature of the inputs it reads
  useEffect(()=>{if(!allocation||!tree)return;let active=true;setError('');const timer=setTimeout(()=>{void request<{groups:Group[]}>('/api/system/context',{dependencies:{tree}}).then(r=>{if(active){setGroups(r.groups);const ids=new Set(r.groups.map(g=>g.id));const rules=s.rules as Record<string,Rule>;if(Object.keys(rules).some(k=>!ids.has(k)))set('rules',Object.fromEntries(Object.entries(rules).filter(([k])=>ids.has(k))));}}).catch(e=>{if(active){setError(e.message);setGroups([]);}});},200);return()=>{active=false;clearTimeout(timer);};},[allocation,treeSignature]);
  const num=(key:string,label:string)=><NumericControl label={label} value={s[key]} onChange={v=>set(key,v)}/>;
  const candidates=[...runs].reverse().filter(r=>r.workspace==='system');
  const rules=s.rules as Record<string,Rule>||{};
  function rule(group:string,key:string,value:number|string|null){set('rules',{...rules,[group]:{...rules[group],[key]:value}});}
  return <>
    {!compare&&<AllocationRequirement kind={allocation?'system_allocation':'system'} inputs={s} runs={runs} ownerId={ownerId} dependencies={dependencies} setDependencies={setDependencies} patch={patch} run={ready?run:undefined}/>}
    <SelectControl label="Exposure unit" value={String(s.unit)} options={['hours','days','months','years','cycles','minutes','seconds']} onChange={v=>patch({unit:v,...(v==='cycles'&&s.plot_view==='FIT'?{plot_view:'Survival'}:{})})}/>{num('confidence',allocation?'Overall demonstration confidence (%)':'Confidence (%)')}
    {!allocation&&!compare&&<label>Mission<select aria-label="Mission" value={mission?mission.id||'saved':''} onChange={e=>{if(e.target.value!=='saved')chooseMission(e.target.value);}}><option value="">Constant operation</option>{missions.map(entry=><option key={entry.id} value={entry.id} disabled={!entry.phases.length}>{entry.name}{entry.number?' · '+entry.number:''}</option>)}{mission&&!mission.id&&<option value="saved">Phases saved with this analysis</option>}</select></label>}
    {mission&&!allocation&&missionStale(mission,missions,profiles)&&<p className="form-hint">This mission has changed. <button type="button" className="ms-link" onClick={()=>chooseMission(mission.id!)}>Update to latest</button></p>}
    {mission&&!allocation&&missionProblems.length>0&&<Banner tone="warning" title="The mission cannot be calculated for this design yet."><ul className="ms-issues">{missionProblems.slice(0,6).map(issue=><li key={issue}>{issue}</li>)}</ul></Banner>}
    {mission&&!allocation?<p className="form-hint">Evaluated at the end of the last phase{length!==undefined?`, ${Number(length.toPrecision(6))} ${s.unit}`:''}.</p>:num('mission',allocation?'Operating life':'System age at evaluation')}
    {!allocation&&<>{!mission&&num('horizon','Plot through')}<SelectControl label="Chart" value={String(s.plot_view)} options={config.plots.filter(v=>v!=='FIT'||s.unit!=='cycles')} onChange={v=>set('plot_view',v)}/><label className="explorer-check"><input type="checkbox" checked={!!s.show_ci} onChange={e=>set('show_ci',e.target.checked)}/>Show confidence bands</label></>}
    {compare?<><h3>Designs to compare</h3>{candidates.map(run=><label className="explorer-check" key={run.id}><input type="checkbox" checked={designs.includes(run.id)} disabled={!designs.includes(run.id)&&designs.length>=4} onChange={e=>{const next=e.target.checked?[...designs,run.id]:designs.filter(r=>r!==run.id);setDependencies({designs:next} as unknown as References);if(!next.includes(String(s.baseline)))set('baseline',next[0]||'');}}/>{run.analysis_name} · {run.owner.name} · {new Date(run.created_at).toLocaleString()}</label>)}<label>Baseline design<select value={String(s.baseline)||designs[0]||''} onChange={e=>set('baseline',e.target.value)}>{designs.map(id=><option key={id} value={id}>{runs.find(r=>r.id===id)?.analysis_name} · {id.slice(0,8)}</option>)}</select></label></>:null}
    {allocation&&<>{num('target','System target reliability (%)')}<label>Allocation method<select value={String(s.method)} onChange={e=>set('method',e.target.value)}>{Object.entries(config.methods).map(([key,label])=><option key={key} value={key}>{label}</option>)}{s.method==='Weighted'&&<option value="Weighted">Legacy custom weights</option>}</select></label><label>Operating conditions<textarea value={String(s.conditions)} onChange={e=>set('conditions',e.target.value)}/></label><label>Success criterion<textarea value={String(s.criterion)} onChange={e=>set('criterion',e.target.value)}/></label><label>Allocation basis / reference<input value={String(s.basis)} maxLength={1000} onChange={e=>set('basis',e.target.value)}/></label>
      {error&&<p role="alert">{error}</p>}{groups.map(g=><fieldset key={g.id}><legend>{g.part}{g.revision?' · '+g.revision:''}</legend><p>{g.instances.join(', ')} · {g.condition_label}</p><label className="explorer-check"><input type="checkbox" checked={rules[g.id]?.fixed!=null} onChange={e=>rule(g.id,'fixed',e.target.checked?99:null)}/>Fix this target</label>{rules[g.id]?.fixed!=null?<NumericControl label="Fixed target (%)" value={rules[g.id].fixed} onChange={v=>rule(g.id,'fixed',v===''?'':Number(v))}/>:<>{s.method==='ARINC'&&<NumericControl label="Historical mission failure probability (%)" value={rules[g.id]?.historical_failure??''} onChange={v=>rule(g.id,'historical_failure',v===''?null:Number(v))}/>}{s.method==='FOO'&&Object.entries(config.grades).map(([key,[label,hint]])=><label key={key} title={hint}>{label}<input type="number" min={1} max={10} step={1} value={rules[g.id]?.[key]??''} onChange={e=>rule(g.id,key,e.target.value===''?null:Number(e.target.value))}/><small>{hint}</small></label>)}{s.method==='Weighted'&&<NumericControl label="Custom weight" value={rules[g.id]?.weight??1} onChange={v=>rule(g.id,'weight',v===''?null:Number(v))}/>}</>}</fieldset>)}
    </>}
  </>;
}
/**
 * Calculated block reliabilities, by node id, when the shown result was calculated from this diagram.
 * The saved tree has subsystem contents inserted, so values are matched by id rather than position.
 */
function blockValues(run:SavedRun|undefined,tree:Node):Record<string,number>|undefined{
  const table=run?.result.comparison as {columns:string[];data:unknown[][]}|undefined;
  const saved=(run?.settings as {tree?:Node}|undefined)?.tree;
  if(!table||!saved)return;
  const nodes=walk(saved),reliability=table.columns.indexOf('Reliability');
  if(reliability<0||table.data.length!==nodes.length)return;
  // Standby members have no reliability of their own; their group does.
  const values=new Map(nodes.map((node,i)=>[node.id,table.data[i][reliability]==null?undefined:Number(table.data[i][reliability])]));
  const editable=walk(tree);
  if(editable.some(node=>!values.has(node.id)))return;
  return Object.fromEntries(editable.flatMap(node=>{const value=values.get(node.id);return value===undefined?[]:[[node.id,value]];}));
}
/** Opens a subsystem's pinned design (or its System when nothing is pinned), extending the breadcrumb trail. */
function openSubsystem(node:Node,ownerId:string,runs:SavedRun[]){
  const trail=[...readTrail(),ownerId].join(',');
  const run=node.source==='design'&&node.reference?runs.find(r=>r.id===node.reference!.run_id):undefined;
  navigate(pageUrl({view:'diagram',part:node.system_id,run:run?.id,trail}));
}
/** Systems the user drilled through to reach this one; each opens that System's newest design. */
function SubsystemTrail({project,runs,ownerId}:{project:Project;runs:SavedRun[];ownerId:string}){
  const trail=readTrail().filter(id=>id!==ownerId);
  if(!trail.length)return null;
  const name=(id:string)=>project.systems.find(s=>s.id===id)?.name||'System';
  return <nav className="sd-trail" aria-label="Subsystem path"><ol>
    {trail.map((id,i)=>{const run=latestDesignRun(runs,id);return <li key={id+i}><a href={pageUrl({view:'diagram',part:id,run:run?.id,trail:trail.slice(0,i).join(',')||undefined})} onClick={event=>{event.preventDefault();navigate(event.currentTarget.getAttribute('href')!);}}>{name(id)}</a></li>;})}
    <li aria-current="page">{name(ownerId)}</li>
  </ol></nav>;
}
/** The full-width design panel: the direct-manipulation editor, or the calculated diagram with equations. */
function SystemWorkspace({controls,fixed,allocation,project,runs,sources,selected,onSelect,onUncertainty}:{controls:Controls;fixed?:DesignView;allocation:boolean;project:Project;runs:SavedRun[];sources:Source[];selected:string;onSelect:(id:string)=>void;onUncertainty:(value:Uncertainty|undefined)=>void}){
  const [chosen,setView]=useState<DesignView>('design'),view=fixed||chosen;
  const tree=controls.dependencies.tree as unknown as Node,mission=controls.dependencies.mission as unknown as Mission|undefined;
  // Upgrading an earlier draft can also reassign its phases to the modes it creates.
  const setTree=(next:Node,phases?:Mission)=>{controls.setDependencies({...controls.dependencies,tree:pruneModes(next),...(phases?{mission:phases}:{})} as unknown as References);};
  const [removedCombinations,setRemovedCombinations]=useState(false);
  useEffect(()=>{const upgraded=upgradeDraft(tree,mission);if(!upgraded)return;setTree(upgraded.tree,upgraded.mission);if(upgraded.removedCombinations)setRemovedCombinations(true);},[tree,mission]);// eslint-disable-line react-hooks/exhaustive-deps
  // Spares that earlier designs put in parallel groups become standby groups once, when a design opens;
  // while editing, the same arrangement is reported instead.
  const [converted,setConverted]=useState<string[]>([]),checked=useRef<string>('');
  useEffect(()=>{const key=controls.run?.id||'draft';if(!tree?.children?.length||checked.current===key)return;checked.current=key;const result=convertSpares(tree);if(!result)return;setTree(result.tree);setConverted(result.converted);},[tree,controls.run?.id]);// eslint-disable-line react-hooks/exhaustive-deps
  const subsystems=walk(tree).filter(node=>node.kind==='subsystem'),stale=stalePins(tree,runs,controls.ownerId);
  const titles:Record<DesignView,string>={design:'Block diagram',calculated:allocation?'Calculated diagram':'System reliability'};
  return <Panel title={fixed?titles[fixed]:'System design'} actions={fixed?undefined:<Tabs size="sm" label="System design views" value={view} onChange={setView} items={[{id:'design',label:titles.design},{id:'calculated',label:titles.calculated}]}/>} flush>
    <SubsystemTrail project={project} runs={runs} ownerId={controls.ownerId}/>
    {converted.length>0&&<div className="ws-panel-pad"><Banner tone="warning" title={`Converted to standby groups: ${converted.join(', ')}`} action={<Button onClick={()=>setConverted([])}>Dismiss</Button>}/></div>}
    {removedCombinations&&<div className="ws-panel-pad"><Banner tone="warning" title="Coupled combinations were removed from this design" action={<Button onClick={()=>setRemovedCombinations(false)}>Dismiss</Button>}>Each group now uses its group type. The saved result keeps its original calculation.</Banner></div>}
    {stale.length>0&&<div className="ws-panel-pad"><Banner tone="warning" title={`${stale.length} of ${subsystems.length} subsystem${subsystems.length===1?'':'s'} use${stale.length===1?'s':''} an older saved source`} action={<Button onClick={()=>setTree(updateAllPins(tree,runs,controls.ownerId))}>Update all to latest</Button>}>{stale.map(node=>node.name).join(', ')}. Results keep the pinned versions until you update them.</Banner></div>}
    {view==='design'?<SystemDesigner tree={tree} onChange={setTree} project={project} runs={runs} ownerId={controls.ownerId} sources={sources} allocation={allocation} selected={selected} onSelect={onSelect} onOpenSubsystem={node=>openSubsystem(node,controls.ownerId,runs)} values={controls.ready?blockValues(controls.run,tree):undefined}/>
      :null}
    {/* Kept mounted so uncertainty details stay current while the editor is shown. */}
    {(!fixed||fixed==='calculated')&&<div className="ws-panel-pad" hidden={view!=='calculated'}><SystemDiagram onUncertainty={onUncertainty} tree={tree} selected={selected} onSelect={onSelect} runId={controls.ready?controls.run?.id:undefined}/></div>}
    {controls.ready && controls.run && view==='calculated' && <><PhaseResults run={controls.run}/>{!allocation&&<ImportanceResults run={controls.run}/>}</>}
  </Panel>;
}
