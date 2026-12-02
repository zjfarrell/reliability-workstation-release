import EvidenceLink from './EvidenceLink';
import AnalysisOrigin from './AnalysisOrigin';
import ResultExplanations from './ResultExplanations';
import ResultHandoffs from './ResultHandoffs';
import AnalysisDrafts from './AnalysisDrafts';
import type { ReactNode } from 'react';
import { useItemScope } from '../item-scope';
import type { Project, SavedRun } from '../../services/project-api/store';
import { ResultView } from './Workbench';
import { useAnalysisSession, type Controls, type Values } from '../analysis/useAnalysisSession';
import { Badge, Banner, Button, Disclosure, EmptyState, Field, Select, TextInput } from '../ui';

export type { Controls, DatasetReference, Reference, References, Values } from '../analysis/useAnalysisSession';

/** The current analysis screen: owner and saved-result pickers, action bar, inputs column and results. */
export default function LiveAnalysis({id,title,values,project,runs,initialRun,onSaved,children,fitKeys,initialOwnerId,startFresh=false,resultFooter,overview,explanations,compact=false,heading=true}:{id:string;title:string;values:Values;project:Project;runs:SavedRun[];initialRun?:string;onSaved:()=>unknown;children:(controls:Controls)=>ReactNode;owner?:'part'|'system';fitKeys?:string[];initialOwnerId?:string;startFresh?:boolean;resultFooter?:(run:SavedRun)=>ReactNode;overview?:(controls:Controls)=>ReactNode;explanations?:ReactNode;compact?:boolean;heading?:boolean}) {
  const scopedItem=useItemScope();
  const session=useAnalysisSession({id,title,values,project,runs,initialRun,initialOwnerId,startFresh,fitKeys,onSaved});
  const {draft,update,controls,result,ready,status,error,saveError,saving,savedRuns,systemOnly,owners}=session;
  const state = status ? {tone: 'info' as const, text: 'Calculating…'} : error ? {tone: 'warning' as const, text: 'Check inputs'} : !ready ? {tone: 'warning' as const, text: 'Inputs changed'} : result?.saved ? {tone: 'success' as const, text: 'Saved result'} : {tone: 'info' as const, text: 'Live preview'};
  return <div className="live-analysis ws-analysis"><AnalysisOrigin origin={session.origin} project={project}/>
    <div className="ws-analysis-head">{heading?<h2>{title}</h2>:<span/>}<div className="ws-analysis-pickers">
      {!(scopedItem&&draft.ownerId===scopedItem)&&<Field label={systemOnly?'System':'Part / System'} inline><Select value={draft.ownerId} onChange={e=>session.changeOwner(e.target.value)} options={owners.map(p=>({value:p.id,label:p.number+' · '+p.name}))}/></Field>}
      <Field label="Saved analysis" inline><Select value={ready&&result?.saved?result.run.id:''} onChange={e=>session.openSavedRun(e.target.value)} options={[{value:'',label:'Unsaved preview'},...savedRuns.map(r=>({value:r.id,label:r.analysis_name+' · '+new Date(r.created_at).toLocaleString()}))]}/></Field>
    </div></div>
    {overview?.(controls)}
    <div className="ws-action-bar" role="region" aria-label="Analysis actions">
      {fitKeys&&<Button variant="primary" disabled={!!status} onClick={session.runFit}>Run analysis</Button>}
      {fitKeys&&!!status&&<Button onClick={session.cancel}>Cancel</Button>}
      <Badge tone={state.tone}>{state.text}</Badge>
      <span className="ws-action-spacer"/>
      <Field label="Result name" inline><TextInput maxLength={100} value={draft.name} onChange={e=>update({name:e.target.value})}/></Field>
      <Button variant={ready&&!result?.saved?'primary':'secondary'} disabled={!ready||saving||result?.saved} onClick={()=>void session.save()}>{result?.saved&&ready?'Saved':saving?'Saving…':'Save current result'}</Button>
    </div>
    {saveError&&<Banner tone="danger" title="Could not save the result.">{saveError}</Banner>}
    {/* Compact screens edit the design only; inputs and results are on the full screen. */}
    {compact?<div className="ws-compact-status"><div className="preview-status" role="status">{status||(ready?(result?.saved?'Saved result · original inputs':'Live preview · not saved'):'')}</div>{error&&<div role="alert" className="calculation-error">{error}<Button onClick={session.retry}>Retry</Button></div>}<div hidden>{children(controls)}</div></div>:<>
    <div className="tool-layout ws-analysis-layout"><section className="tool-inputs" aria-label="Inputs"><Disclosure title="Saved inputs" summary={draft.analysisRef?'Input version '+draft.analysisRef.revision:'Not saved'}><AnalysisDrafts project={project} workspace={id} draft={draft} onSaved={onSaved} onReference={analysisRef=>update({analysisRef})} onLoad={session.loadAsset}/></Disclosure>{children(controls)}
</section>
      <section className="tool-results" aria-label="Results" aria-busy={!!status}><div className="preview-status" role="status">{status||(ready?(result?.saved?'Saved result · original inputs':'Live preview · not saved'):'')}</div>{error&&<div role="alert" className="calculation-error">{error}<Button onClick={session.retry}>Retry</Button></div>}{!result&&!status&&!error&&<EmptyState title="No results yet">{fitKeys?'Choose Run analysis to fit the models to these observations.':'Results appear here as soon as the inputs are complete.'}</EmptyState>}{result&&<div className={!ready?'explorer-updating':''}><ResultView explanations={false} key={result.run.id} run={result.run} jobId={result.saved?undefined:result.jobId} disabled={!ready}/>{ready&&result.saved&&<><ResultHandoffs run={result.run}/>{resultFooter?.(result.run)}</>}{ready&&<EvidenceLink key={'evidence-'+result.run.id} run={result.run} project={project} onSaved={onSaved} saveResult={result.saved?undefined:session.save}/>}</div>}</section>
    </div>
    {(result || explanations) && <footer className="analysis-explanations">
      {result && <ResultExplanations run={result.run}/>}
      {explanations}
    </footer>}</>}
  </div>;
}

export function SelectControl({label,value,options,onChange,disabled=false}:{label:string;value:string;options:string[];onChange:(value:string)=>void;disabled?:boolean}) {return <label>{label}<select value={value} disabled={disabled} onChange={e=>onChange(e.target.value)}>{options.map(o=><option key={o}>{o}</option>)}</select></label>;}
export function NumericControl({label,value,onChange,disabled=false,min,max,step='any'}:{label:string;value:unknown;onChange:(value:number|string)=>void;disabled?:boolean;min?:number;max?:number;step?:string}) {return <label>{label}<input type="number" value={String(value)} disabled={disabled} min={min} max={max} step={step} onChange={e=>onChange(e.target.value===''?'':Number(e.target.value))}/></label>;}
