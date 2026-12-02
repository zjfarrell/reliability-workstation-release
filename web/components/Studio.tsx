import FmeaWork from './FmeaWork';
import type {Project, SavedRun} from '../../services/project-api/store';
import {scopeChanged} from '../../packages/fmea-domain/analysis-context';
import {navigate, pageUrl} from '../navigation';
import {apiFetch as fetch} from '../api';
import { useState, useEffect, useRef, useMemo, type ReactNode } from 'react';
import { useVirtualizer } from '@tanstack/react-virtual';
import { ArrowRight, ArrowUpRight, Check, ChevronRight, CircleHelp, Download, FileText, GitBranch, History, Layers3, Link2, ListChecks, Loader2, Network, PanelRightClose, PanelRightOpen, Plus, Search, ShieldCheck, Table2, X, AlertTriangle, CheckCircle2, ExternalLink, FlaskConical } from 'lucide-react';
import { type Workspace, type Row, type Kind, type Field, type Group, type Risk, fields, kinds, kindNames, kindRefs, focusFields, columnConnections, criticality, softwareOccurrence } from '../../packages/fmea-domain/schema';
import type { Command } from '../../packages/fmea-domain/commands';
import RevisionHistory from './RevisionHistory';
import { Tabs } from '../ui';
import { activeRows, automaticLinks, familyRows, familyTitle, sharedWith, associatedDesign, operationFor, counterpartFor } from '../../packages/fmea-domain/auto-sync';

type Conflict={ rowId:string;field:string;current:string;currentVersion:number;proposed:string };
type View='overview'|'technical'|'criticality'|'actions'|'all';
const riskClass=(r:Risk)=>r.toLowerCase();
const isProcess=(kind:Kind)=>['PFD','PFMEA','CP'].includes(kind);
const showsDesign=(kind:Kind)=>isProcess(kind)||kind==='SwFMEA';
const associatedItemColumn:Field={key:'associatedItem',label:'Associated item',group:'scope',ref:'Linked design item',width:180};
const kindIcon={DFMEA:Layers3,PFMEA:WorkflowIcon,SupFMEA:ShieldCheck,SwFMEA:FileText,PFD:Network,CP:ListChecks};
function WorkflowIcon(props:{size?:number}){return <GitBranch {...props}/>;}

export default function Studio({userName, project, runs, scopeId, onSaved, embedded=false}:{userName:string;project:Project;runs:SavedRun[];scopeId?:string;onSaved:()=>unknown;embedded?:boolean}) {
  const scopePart=project.parts.find(part=>part.id===scopeId);
  const scopeName=scopePart?.name || project.systems.find(system=>system.id===scopeId)?.name;
  const familyId=scopePart?.id;
  const unsupportedScope=!!scopeId&&!scopePart&&scopeId!==project.fmea.system_id;
  const scopedRows=(workspace:Workspace)=>activeRows(workspace).filter(row=>!unsupportedScope&&(!scopePart || project.fmea.family_parts[row.familyId || '']===scopePart.id));
  const initialParams=new URLSearchParams(window.location.search);
  const [state,setState]=useState<Workspace|null>(null),[kind,setKind]=useState<Kind>(kinds.includes(initialParams.get('kind') as Kind)?initialParams.get('kind') as Kind:'DFMEA');
  const [view,setView]=useState<View>((initialParams.get('columns') as View)||'overview'),[search,setSearch]=useState(initialParams.get('q')||''),[riskFilter,setRiskFilter]=useState(initialParams.get('risk')||'All criticalities');
  const [selected,setSelected]=useState(initialParams.get('row') || 'DF-001'),[panel,setPanel]=useState(true),[panelTab,setPanelTab]=useState('Context');
  const [screen,setScreen]=useState<'analysis'|'links'|'history'>('analysis');
  const [error,setError]=useState(''),[toast,setToast]=useState(''),[saving,setSaving]=useState(0),[online,setOnline]=useState(true);
  const [modal,setModal]=useState<'baseline'|'standard'|'demo'|null>(null);
  const [conflict,setConflict]=useState<Conflict|null>(null);
  const [snapshot,setSnapshot]=useState<Workspace|null>(null),[snapshotLoading,setSnapshotLoading]=useState(false);
  const [editor,setEditor]=useState<{id:string;field:string;value:string;expectedVersion:number}|null>(null);
  const currentRef=useRef<Workspace|null>(null);const busyRef=useRef(0);const searchRef=useRef<HTMLInputElement>(null);
  const tableRef=useRef<HTMLDivElement>(null);
  function accept(next:Workspace){if(!currentRef.current||next.revision>=currentRef.current.revision){currentRef.current=next;setState(next);}}
  useEffect(()=>{
    let stopped=false;
    const load=async()=>{
      try {
        const response=await fetch('/api/workspace',{cache:'no-store'});
        const data=await response.json() as Workspace & {error?:string};if(!response.ok)throw new Error(data.error);
        if(!stopped){accept(data);setOnline(true);setError('');}
      }catch(e){if(!stopped){setOnline(false);if(!currentRef.current)setError((e as Error).message);}}
    };
    void load();
    const interval=setInterval(()=>void (async()=>{
      if(stopped||document.hidden||busyRef.current)return;
      try{
        const r=await fetch('/api/workspace?head=1',{cache:'no-store'});if(!r.ok)throw new Error();
        const data=await r.json() as {revision:number};setOnline(true);
        if(!currentRef.current||data.revision>currentRef.current.revision)await load();
      }catch{if(!stopped)setOnline(false);}
    })(),1500);
    return()=>{stopped=true;clearInterval(interval);};
  },[]);
  useEffect(()=>{if(window.innerWidth<1100)setPanel(false);},[]);
  useEffect(()=>{if(!toast)return;const t=setTimeout(()=>setToast(''),4500);return()=>clearTimeout(t);},[toast]);
  useEffect(()=>{const key=(e:KeyboardEvent)=>{if((e.metaKey||e.ctrlKey)&&e.key==='k'){e.preventDefault();searchRef.current?.focus();}if(e.key==='Escape'){setModal(null);setEditor(null);setConflict(null);}};window.addEventListener('keydown',key);return()=>window.removeEventListener('keydown',key);},[]);
  async function command(data:Omit<Command,'id'> & {id?:string}, message?:string):Promise<Workspace|null> {
    busyRef.current++;setSaving(n=>n+1);setError('');
    try{
      const response=await fetch('/api/workspace',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...data,id:data.id||crypto.randomUUID()})});
      const result=await response.json() as Workspace & {error?:string;detail?:Conflict};
      if(!response.ok){
        if(response.status===409&&result.detail?.field){setConflict(result.detail);return null;}
        throw new Error(result.error||'Could not save this change.');
      }
      accept(result);setOnline(true);if(message)setToast(message);return result;
    }catch(e){setError((e as Error).message);return null;}
    finally{busyRef.current--;setSaving(n=>n-1);}
  }
  useEffect(()=>{
    const params=new URLSearchParams(window.location.search);
    params.set('kind',kind); params.set('row',selected); params.set('columns',view);
    if(search)params.set('q',search);else params.delete('q');
    if(riskFilter!=='All criticalities')params.set('risk',riskFilter);else params.delete('risk');
    window.history.replaceState(null,'','?'+params);
    sessionStorage.setItem('fmea-return:'+project.id+':'+selected,'?'+params);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- the parent remounts this component by key when these change
  },[kind,selected,view,search,riskFilter]);
  async function refreshLinkedWork(){
    const response=await fetch('/api/workspace');
    if(response.ok)accept(await response.json());
    await onSaved();
  }
  const shown=snapshot||state;
  const selectedRow=shown&&scopedRows(shown).find(r=>r.id===selected&&r.kind===kind)||shown&&scopedRows(shown).find(r=>r.kind===kind);
  const visibleRows=useMemo(()=>(shown?scopedRows(shown).filter(r=>r.kind===kind):[])
    .filter(r=>!search||[r.id,familyTitle(shown!,r),associatedDesign(shown!,r)?.values.itemId,...Object.values(r.values)].join(' ').toLowerCase().includes(search.toLowerCase()))
    .filter(r=>riskFilter==='All criticalities'||criticality(r)===riskFilter)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- scopedRows is derived from shown, kind and scope
    .sort((a,b)=>isProcess(kind)?(a.values.itemId||'~').localeCompare(b.values.itemId||'~',undefined,{numeric:true})||a.id.localeCompare(b.id):kind==='SwFMEA'?Number(b.values.allocation==='Allocated')-Number(a.values.allocation==='Allocated'):0),[shown,kind,search,riskFilter]);
  const connections=useMemo(()=>columnConnections(kind),[kind]);
  const columns=useMemo(()=>{
    const all=fields[kind],keep=view==='technical'?['scope','technical']:['scope',view];
    const selected=view==='overview'?focusFields(kind):view==='all'?all:all.filter(f=>keep.includes(f.group)&&(f.group!=='scope'||['item','itemId','function'].includes(f.key)));
    return showsDesign(kind)?[associatedItemColumn,...selected]:selected;
  },[kind,view]);
  const widths=columns.map(f=>f.width||(f.options?100:180));
  const grid='65px '+widths.map(w=>w+'px').join(' ')+(kind==='PFD'||kind==='CP'?'':' 95px')+' 55px';
  const tableWidth=65+widths.reduce((a,b)=>a+b,0)+(kind==='PFD'||kind==='CP'?0:95)+55;
  const virtualizer=useVirtualizer({count:visibleRows.length,getScrollElement:()=>tableRef.current,estimateSize:()=>76,overscan:5});
  // eslint-disable-next-line react-hooks/exhaustive-deps -- scrolls only when the selection or tab changes
  useEffect(()=>{const index=visibleRows.findIndex(r=>r.id===selected);if(index>=0)virtualizer.scrollToIndex(index,{align:'auto'});},[selected,kind]);
  function switchKind(next:Kind){if(tableRef.current)tableRef.current.scrollLeft=0;setKind(next);setScreen('analysis');setView('overview');setSearch('');setRiskFilter('All criticalities');const origin=shown?.rows.find(r=>r.id===selected);const row=shown&&((origin?counterpartFor(shown,origin,next):undefined)||scopedRows(shown).find(r=>r.kind===next));if(row)setSelected(row.id);}
  function selectRow(row:Row){setSelected(row.id);}
  function jumpTo(id:string){const row=shown?.rows.find(r=>r.id===id);if(row){switchKind(row.kind);setSelected(id);setPanel(true);}}
  async function edit(rowId:string,field:string,value:string,expectedVersion:number){return command({type:'edit',edits:[{rowId,field,value,expectedVersion}]});}
  function finishEdit(){if(!editor)return;const e=editor;setEditor(null);void edit(e.id,e.field,e.value,e.expectedVersion);}
  async function addRow(){const next=await command({type:'add',kind},'Entry added across all analyses');if(next){const row=next.rows.find(r=>r.id===next.events.at(-1)?.rowId)!;setSelected(row.id);setPanel(true);setPanelTab('Details');}}
  async function openRevision(rev:number){setSnapshotLoading(true);try{const r=await fetch('/api/workspace?revision='+rev);if(!r.ok)throw new Error('Could not open this revision.');setSnapshot(await r.json());setScreen('analysis');}catch(e){setError((e as Error).message);}finally{setSnapshotLoading(false);}}
  function exportCSV(){
    if(!shown)return;const defs=fields[kind];const esc=(s:string)=>'"'+(/^[=+@\-\t\r]/.test(s)?"'":'')+s.replaceAll('"','""')+'"';
    const rows=scopedRows(shown).filter(r=>r.kind===kind);const text=[['Record ID',...(showsDesign(kind)?['Associated item','Design item ID']:[]),...defs.map(f=>f.label),'Criticality'].map(esc).join(','),...rows.map(r=>[r.id,...(showsDesign(kind)?[associatedDesign(shown,r)?.values.item||'',associatedDesign(shown,r)?.values.itemId||'']:[]),...defs.map(f=>r.values[f.key]||''),criticality(r)].map(esc).join(','))].join('\r\n');
    const url=URL.createObjectURL(new Blob(['\uFEFF'+text],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download='Reliability-'+kind+'-r'+shown.revision+'.csv';a.click();URL.revokeObjectURL(url);setToast('Analysis exported');
  }
  const kindRows=(shown?scopedRows(shown).filter(r=>r.kind===kind):[])||[];
  const highCount=kindRows.filter(r=>criticality(r)==='High').length;
  const status=saving?'Saving…':!online?'Connection interrupted':'All changes saved';
  return <div className={'app-shell'+(embedded?' studio-embedded':'')}>
    {!embedded&&<aside className="sidebar">
      <a className="brand" href="/" aria-label="Reliability Workstation home"><span className="brand-mark"><span/><span/><span/></span>FMEA</a>
      <div className="project-card"><div className="project-monogram">{project.name.slice(0,2).toUpperCase()}</div><div><strong>{project.name}</strong><span>{scopeName||'System analysis'}</span></div></div>
      <div className="nav-label">ANALYSES <span>{shown?scopedRows(shown).length:'—'}</span></div>
      <nav aria-label="Analysis types">{kinds.map(k=>{const Icon=kindIcon[k];return <button key={k} aria-label={kindNames[k]} title={kindNames[k]} onClick={()=>switchKind(k)} className={'nav-item '+(kind===k&&screen==='analysis'?'active':'')}><Icon size={17}/><span>{kindNames[k]}</span><span className="nav-count">{shown?scopedRows(shown).filter(r=>r.kind===k).length:0}</span></button>;})}</nav>
      <div className="nav-divider"/><div className="nav-label">CONNECTED WORK</div><button className="nav-item" onClick={()=>navigate(pageUrl({view:'analyses',part:scopeId}))}><FlaskConical size={17}/><span>Analyses &amp; results</span><ArrowUpRight size={13}/></button>
      <button className={'nav-item '+(screen==='links'?'active':'')} aria-label="Traceability" title="Traceability" onClick={()=>setScreen('links')}><GitBranch size={17}/><span>Traceability</span></button>
      <button className={'nav-item '+(screen==='history'?'active':'')} aria-label="Revision history" title="Revision history" onClick={()=>setScreen('history')}><History size={17}/><span>Revision history</span></button>
      <div className="sidebar-bottom">
        <button className="standard-card" onClick={()=>setModal('standard')}><ShieldCheck size={19}/><div><strong>SAE1025 · Jan 2026</strong><span>View analysis profile <ArrowUpRight size={11}/></span></div></button>
        <button className="sidebar-help" onClick={()=>setModal('demo')}><FlaskConical size={16}/> Prototype guide <ArrowUpRight size={13}/></button>
        <div className="profile"><span className="avatar">{userName[0]?.toUpperCase()||'Y'}</span><div><strong>{userName}</strong><span>{userName==='Local user'?'Local session':'Signed in'}</span></div></div>
      </div>
    </aside>}
    <main className="main-shell">
      <header className="topbar">{embedded?<Tabs size="sm" label="FMEA views" value={screen==='analysis'?kind:screen} onChange={id=>{if((kinds as readonly string[]).includes(id))switchKind(id as Kind);else setScreen(id as 'links'|'history');}} items={[...kinds.map(k=>({id:k as string,label:kindNames[k].replace(' FMEA',''),count:shown?scopedRows(shown).filter(r=>r.kind===k).length:0})),{id:'links',label:'Traceability'},{id:'history',label:'History'}]}/>:<div className="breadcrumbs"><span>Projects</span><ChevronRight size={13}/><span>{project.name}</span><ChevronRight size={13}/><strong>{screen==='analysis'?kind:screen==='links'?'Traceability':'History'}</strong></div>}<div className="topbar-right"><span className={'save-state '+(!online?'offline':'')}>{saving?<Loader2 size={13} className="spin"/>:online?<CheckCircle2 size={13}/>:<AlertTriangle size={13}/>}<span>{status}</span></span>{project.source.startsWith('Threadline synthetic')&&<button className="demo-pill" onClick={()=>setModal('demo')}><span/>Sample project</button>}<button className="icon-button" title="Prototype guide" aria-label="Prototype guide" onClick={()=>setModal('demo')}><CircleHelp size={18}/></button></div></header>
      {snapshot&&<div className="revision-banner"><History size={16}/>Viewing revision {snapshot.revision} · read only <button onClick={()=>setSnapshot(null)}>Return to current analysis <ArrowRight size={14}/></button></div>}
      {error&&<div role="alert" className="error-banner"><AlertTriangle size={16}/><span>{error}</span><button className="icon-button" onClick={()=>setError('')} aria-label="Dismiss error"><X size={16}/></button></div>}
      {!shown?<div className="loading-state"><Loader2 className="spin"/><h2>Loading workspace…</h2>{error&&<button className="button" onClick={()=>location.reload()}>Try again</button>}</div>:<>
      <div className="page-heading"><div>
        {screen==='analysis'&&!embedded&&<div className="eyebrow">{scopeName||project.name}</div>}
        <h1>{screen==='analysis'?kindNames[kind]:screen==='links'?'Traceability':'Revision history'}</h1>
      </div><div className="heading-actions">{screen==='analysis'?<><button className="button secondary" onClick={exportCSV}><Download size={15}/>Export</button><button className="button primary" onClick={addRow} disabled={!!snapshot||!!familyId||unsupportedScope} title={familyId?'Add new entries from the System FMEA view':undefined}><Plus size={16}/>Add row</button></>:<button className="button secondary" onClick={()=>setModal('baseline')} disabled={!!snapshot}><GitBranch size={16}/>Capture baseline</button>}</div></div>
      {screen==='analysis'?<>
        <div className="analysis-summary"><span><strong>{kindRows.length}</strong> {kind==='PFD'?'operations':kind==='CP'?'control entries':kind==='SwFMEA'?'software entries':'failure entries'}</span>{!['PFD','CP'].includes(kind)&&<><i/><span><span className="tiny-dot high"/><strong>{highCount}</strong> high criticality</span><i/><span><strong>{kindRows.filter(r=>criticality(r)==='Unrated').length}</strong> awaiting assessment</span></>}{kind==='SwFMEA'&&<><i/><span><strong>{kindRows.filter(r=>r.values.allocation==='Allocated').length}</strong> allocated</span><i/><span><strong>{kindRows.filter(r=>r.values.allocation==='Needs allocation review').length}</strong> scope reviews</span></>}<i/><button onClick={()=>setScreen('links')}><Link2 size={14}/><strong>{new Set(kindRows.map(r=>r.familyId||familyRows(shown,r)[0]?.id||r.id)).size}</strong> connected entries</button>{!snapshot&&<span className="auto-sync-label"><CheckCircle2 size={13}/>Automatically connected</span>}<span className="summary-end">{kindRefs[kind]}<span>·</span> Revision {shown.revision}</span></div>
        <div className={'analysis-body '+(panel?'with-panel':'')}>
          <section className="table-section">
            <div className="table-toolbar"><div className="search-box"><Search size={15}/><input ref={searchRef} value={search} onChange={e=>setSearch(e.target.value)} placeholder="Find in this analysis…" aria-label="Search analysis"/><kbd>⌘ K</kbd></div><div className="table-controls"><select value={riskFilter} onChange={e=>setRiskFilter(e.target.value)} aria-label="Filter criticality"><option>All criticalities</option><option>High</option><option>Medium</option><option>Low</option><option>Unrated</option></select><button className={'icon-button '+(panel?'selected':'')} title={panel?'Hide context':'Show context'} aria-label={panel?'Hide context':'Show context'} onClick={()=>setPanel(!panel)}>{panel?<PanelRightClose size={17}/>:<PanelRightOpen size={17}/>}</button></div></div>
            <div className="viewbar"><div className="view-tabs">{(['overview','technical','criticality','actions','all'] as View[]).map(v=><button key={v} className={view===v?'active':''} onClick={()=>setView(v)}>{v==='overview'?<Table2 size={14}/>:null}{({overview:'Focus view',technical:'Technical analysis',criticality:'Criticality',actions:kind==='SupFMEA'?'Support outputs':'Actions',all:'All fields'})[v]}</button>)}</div></div>
            <div className="table-scroll" ref={tableRef}>
              <div role="table" aria-label={kindNames[kind]+' analysis'} style={{minWidth:tableWidth}}>
                <div className="grid-header" role="row" style={{gridTemplateColumns:grid}}>
                  <div role="columnheader" className="id-header">ID</div>{columns.map(f=>{const link=connections[f.key];const description=link?[link.shared.length?'Shared with '+link.shared.map(k=>kindNames[k]).join(', ')+'. Edits update connected rows; retained local differences remain separate.':'',link.inputFrom.length?'Live input from '+link.inputFrom.map(k=>kindNames[k]).join(', ')+'. Editing creates an independent assessment.':'',link.inputTo.length?'Feeds live inputs in '+link.inputTo.map(k=>kindNames[k]).join(', ')+'.':''].filter(Boolean).join(' '):'';return <div role="columnheader" key={f.key} title={f.label+' · SAE1025 '+f.ref+(description?' · '+description:'')}>{f.short||f.label}<span>{f.options&&f.options.includes('5')?'1–5':f.group==='scope'?'SCOPE':f.ref}</span>{link&&<span className={'column-connection '+(link.shared.length?'shared':'input')}><Link2 size={10}/>{link.shared.length?'Shared':'Live input'}</span>}</div>;})}{!['PFD','CP'].includes(kind)&&<div role="columnheader">Criticality<span>{kind==='DFMEA'||kind==='PFMEA'?'SOD · E.1':'SO · E.2'}</span></div>}<div role="columnheader"><Link2 size={13}/></div>
                </div>
                <div style={{height:virtualizer.getTotalSize(),position:'relative'}}>
                  {virtualizer.getVirtualItems().map(v=>{const row=visibleRows[v.index];return <div role="row" aria-selected={selectedRow?.id===row.id} key={row.id} className={'grid-row '+(selectedRow?.id===row.id?'row-selected':'')} style={{gridTemplateColumns:grid,height:v.size,position:'absolute',top:v.start,width:'100%'}} onClick={()=>selectRow(row)}>
                    <button role="cell" className="row-id" onClick={()=>{selectRow(row);setPanel(true);}}>{row.id}<span className="row-index">{String(v.index+1).padStart(2,'0')}</span></button>
                    {columns.map(f=><div role="cell" className={'data-cell '+(f.options&&f.options.includes('5')?'score-cell':'')} key={f.key}>{f.key==='associatedItem'?<button title="Open the linked design item" disabled={!associatedDesign(shown,row)} onClick={e=>{e.stopPropagation();const design=associatedDesign(shown,row);if(design)jumpTo(design.id);}}><strong>{associatedDesign(shown,row)?.values.item||'Item not defined'}</strong><small>{associatedDesign(shown,row)?.values.itemId||'Define the linked design item'}</small></button>:editor?.id===row.id&&editor.field===f.key?<CellInput field={f} value={editor.value} onChange={value=>setEditor({...editor,value})} onCommit={finishEdit} onCancel={()=>setEditor(null)}/>:<button title={(row.values[f.key]||'Empty')+(sharedWith(shown,row.id,f.key).length>1?' · Shared: edits update connected analyses':' · Analysis-specific field')+' · Double-click or press Enter to edit'} onDoubleClick={()=>!snapshot&&setEditor({id:row.id,field:f.key,value:row.values[f.key]||'',expectedVersion:row.fieldVersions[f.key]||0})} onKeyDown={e=>{if(e.key==='Enter'&&!snapshot){e.preventDefault();setEditor({id:row.id,field:f.key,value:row.values[f.key]||'',expectedVersion:row.fieldVersions[f.key]||0});}}}>{f.key==='itemId'&&isProcess(kind)?<><strong>{row.values.itemId||'—'}</strong><small>{kind==='PFD'?'Process step':operationFor(shown,row)?.id||'No process step'}</small></>:f.key==='item'?<><strong>{row.values.item||<span className="empty-value">{kind==='SwFMEA'?'Allocation review':'Add item'}</span>}</strong><small>{row.values.itemId|| (kind==='SwFMEA'?row.values.allocation:'')}</small></>:f.key==='owner'?<span className="owner-cell">{row.values.owner&&<span className="mini-avatar">{row.values.owner.split(' ').map(s=>s[0]).join('')}</span>}{row.values.owner.split(' ')[0]||'—'}</span>:f.options&&f.options.includes('5')?<span className={'score '+(Number(row.values[f.key])>=4?'elevated':'')}>{row.values[f.key]||'—'}</span>:row.values[f.key]||<span className="empty-value">—</span>}</button>}</div>)}
                    {!['PFD','CP'].includes(kind)&&<div role="cell" className="risk-cell"><RiskBadge row={row}/></div>}
                    <button role="cell" className="row-link" title="View linked FMEA rows" onClick={()=>{selectRow(row);setPanel(true);setPanelTab('Links');}}><Link2 size={14}/><span>{familyRows(shown,row).length-1||'—'}</span></button>
                  </div>;})}
                </div>
              </div>
              {!visibleRows.length&&<div className="empty-state"><Search size={24}/><h3>{kindRows.length?'No matching entries':'No entries'}</h3><p>{kindRows.length?'Try another search or clear the criticality filter.':unsupportedScope?'This System has no associated FMEA study. Choose the project FMEA scope to view existing entries.':'New rows appear in all six analyses.'}</p><button className="button secondary" onClick={()=>{if(kindRows.length){setSearch('');setRiskFilter('All criticalities');}else void addRow();}} disabled={(!!snapshot||unsupportedScope)&&!kindRows.length}>{kindRows.length?'Clear filters':'Add the first row'}</button></div>}
            </div>
            <footer className="table-footer"><span>{visibleRows.length} of {kindRows.length} entries</span><span>{snapshot?'Historical snapshot · read only':'Shared fields sync automatically · Enter to save · Shift+Enter for a new line'}</span></footer>
          </section>
          {panel&&selectedRow&&<aside className="context-panel"><div className="context-header"><div><span className="eyebrow">{selectedRow.id} <span>·</span> ROW CONTEXT</span><h2>{isProcess(kind)?associatedDesign(shown,selectedRow)?.values.item||familyTitle(shown,selectedRow):selectedRow.values.item||selectedRow.values.function||familyTitle(shown,selectedRow)}</h2>{isProcess(kind)&&<div className="operation-origin"><span>{associatedDesign(shown,selectedRow)?.values.itemId||'No design item assigned'}</span>{operationFor(shown,selectedRow)&&<button onClick={()=>jumpTo(operationFor(shown,selectedRow)!.id)}>{operationFor(shown,selectedRow)!.id} · Operation {operationFor(shown,selectedRow)!.values.itemId||'not defined'} <ArrowUpRight size={11}/></button>}<p>{selectedRow.values.function}</p></div>}</div><button className="icon-button" aria-label="Close context panel" onClick={()=>setPanel(false)}><X size={16}/></button></div><div className="panel-tabs">{['Context','Details','Links'].map(t=><button className={panelTab===t?'active':''} key={t} onClick={()=>setPanelTab(t)}>{t}{t==='Links'&&<span>{familyRows(shown,selectedRow).length-1}</span>}</button>)}</div><div className="panel-content" key={selectedRow.id}>
            <FmeaWork row={selectedRow} state={shown} project={project} runs={snapshot?runs.filter(run=>run.input_revision<=snapshot.revision):runs} readOnly={!!snapshot} onSaved={refreshLinkedWork}/>{panelTab==='Context'?<Context row={selectedRow} state={shown} onJump={jumpTo} onDetails={()=>setPanelTab('Details')}/>:panelTab==='Details'?<Details row={selectedRow} state={shown} onEdit={edit} onJoin={async(field,sourceId)=>{await command({type:'joinShared',rowId:selectedRow.id,field,sourceId,expectedRevision:shown.revision},'Field reconnected');}} readOnly={!!snapshot}/>:<RowLinks row={selectedRow} state={shown} onJump={jumpTo}/>}
          </div></aside>}
        </div>
      </>:screen==='links'?<div className="content-page">
        {snapshot&&<div className="quiet-note"><CheckCircle2 size={19}/><p>Relationships recorded in this historical revision.</p></div>}
        <div className="family-list">{[...new Set(scopedRows(shown).map(r=>r.familyId||familyRows(shown,r)[0]?.id||r.id))].map(id=>{const representative=scopedRows(shown).find(r=>(r.familyId||r.id)===id)!,rows=familyRows(shown,representative),first=rows[0];return <div className="family-card" key={id}><div><span className="eyebrow">{id}</span><h3>{familyTitle(shown,first)}</h3><small>{rows.length} connected rows · {new Set(rows.map(r=>r.kind)).size} analyses</small></div><div className="family-kind-links">{kinds.map(k=><div key={k}><strong>{k}</strong>{rows.filter(r=>r.kind===k).map(r=><button key={r.id} onClick={()=>jumpTo(r.id)}>{r.id}<ArrowUpRight size={12}/></button>)}</div>)}</div></div>;})}</div>
      </div>:<RevisionHistory events={shown.events} baselines={state?.baselines || []} openRevision={openRevision}/>}
      </>}
    </main>
    {error&&modal&&<div className="toast error-toast" role="alert"><AlertTriangle size={16}/>{error}</div>}
    {toast&&<div className="toast" role="status"><CheckCircle2 size={16}/>{toast}</div>}
    {snapshotLoading&&<div className="toast"><Loader2 className="spin" size={16}/>Opening revision…</div>}
    {modal==='standard'&&<StandardModal close={()=>setModal(null)}/>}
    {modal==='baseline'&&<NameModal title="Capture a baseline" label="Baseline name" placeholder="Design review · November 2026" note="A baseline names the current revision for comparison. Approval is a separate step." close={()=>setModal(null)} save={async name=>{if(await command({type:'baseline',name},'Baseline captured'))setModal(null);}}/>}
    {conflict&&<Modal title="This field changed" eyebrow="RESOLVE A CONCURRENT EDIT" close={()=>setConflict(null)}><p className="modal-intro">Another edit was saved while you were working on <strong>{conflict.rowId}</strong>. Choose which value to keep.</p><div className="conflict-values"><div><label>Current saved value</label><p>{conflict.current||'(empty)'}</p></div><div><label>Your proposed value</label><p>{conflict.proposed||'(empty)'}</p></div></div><div className="modal-actions"><button className="button secondary" onClick={async()=>{const r=await fetch('/api/workspace');if(r.ok)accept(await r.json());setConflict(null);}}>Keep current value</button><button className="button primary" onClick={async()=>{const c=conflict;setConflict(null);await edit(c.rowId,c.field,c.proposed,c.currentVersion);}}>Save my value</button></div></Modal>}
    {modal==='demo'&&<Modal title="Prototype guide" close={()=>setModal(null)}><p className="modal-intro">This workspace contains fictional thermal-management examples. Edits and history are saved on the server.</p><div className="guide-step"><span>1</span><div><strong>Editing rows</strong><p>Double-click a cell or select a row and open Details. Switch views to reveal the full SAE1025 field set.</p></div></div><div className="guide-step"><span>2</span><div><strong>Linked rows</strong><p>New rows appear in all six analyses. Editing a shared field updates its linked rows.</p></div></div><div className="guide-step"><span>3</span><div><strong>Simultaneous editing</strong><p>Open a second window and edit the same field in both. Save one, then the other to see the conflict.</p></div></div><p className="form-hint">This local integration records edits as Local user. Other-window updates are checked every 1.5 seconds.</p><div className="modal-actions"><a className="button secondary" href="/?editor=second" target="_blank" rel="noreferrer"><ExternalLink size={15}/>Open another window</a><button className="button primary" onClick={()=>setModal(null)}>Done</button></div></Modal>}
  </div>;
}

function RiskBadge({row}:{row:Row}){const risk=criticality(row);return <span title={row.kind==='SwFMEA'&&risk==='Unrated'&&!row.values.occurrenceMapping?'Software criticality requires an approved occurrence mapping and rank.':undefined} className={'risk-badge '+riskClass(risk)}><span/>{risk}</span>;}
function CellInput({field,value,onChange,onCommit,onCancel}:{field:Field;value:string;onChange:(v:string)=>void;onCommit:()=>void;onCancel:()=>void}){
  const ref=useRef<HTMLTextAreaElement>(null);useEffect(()=>{ref.current?.select();},[]);
  return field.options?<select autoFocus className="cell-editor" value={value} onChange={e=>onChange(e.target.value)} onBlur={onCommit} onKeyDown={e=>{if(e.key==='Enter')onCommit();if(e.key==='Escape')onCancel();}} aria-label={field.label}>{field.options.map(o=><option key={o} value={o}>{o||'—'}</option>)}</select>:<textarea ref={ref} autoFocus className="cell-editor" rows={3} value={value} onChange={e=>onChange(e.target.value)} onBlur={onCommit} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();onCommit();}if(e.key==='Escape'){e.preventDefault();onCancel();}}} aria-label={field.label} title="Enter to save · Shift+Enter for a new line"/>;
}
function Details({row,state,onEdit,onJoin,readOnly}:{row:Row;state:Workspace;onEdit:(id:string,key:string,value:string,version:number)=>unknown;onJoin:(field:string,sourceId:string)=>void;readOnly:boolean}){
  const [group,setGroup]=useState<Group>('technical');
  return <><div className="detail-group-tabs">{(['scope','technical','criticality','actions'] as Group[]).map(g=><button className={group===g?'active':''} key={g} onClick={()=>setGroup(g)}>{({scope:'Scope',technical:'Analysis',criticality:'Ratings',actions:row.kind==='SupFMEA'?'Outputs':'Actions'})[g]}</button>)}</div>{row.kind==='SwFMEA'&&group==='criticality'&&<div className="callout"><strong>C.2 raw occurrence: {softwareOccurrence(row)??'Not assessed'}</strong><p>Existence × manifestation × prevention × detection ÷ 4. A project-approved mapping to the 1–5 SO scale is required; no automatic rounding is applied.</p></div>}{fields[row.kind].filter(f=>f.group===group).map(f=><DraftField key={row.id+f.key} row={row} state={state} field={f} save={onEdit} onJoin={onJoin} disabled={readOnly}/>)}{group==='criticality'&&<div className="rating-result"><span>Current criticality</span><RiskBadge row={row}/><small>SAE1025 Appendix E example matrix.</small></div>}</>;
}
function DraftField({row,state,field,save,onJoin,disabled}:{row:Row;state:Workspace;field:Field;save:(id:string,key:string,value:string,version:number)=>unknown;onJoin:(field:string,sourceId:string)=>void;disabled:boolean}){
  const [value,setValue]=useState(row.values[field.key]||'');const focused=useRef(false);const base=useRef({value,version:row.fieldVersions[field.key]||0});const cancel=useRef(false);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- resyncs only when the saved value changes
  useEffect(()=>{if(!focused.current)setValue(row.values[field.key]||'');},[row.values[field.key]]);
  const focus=()=>{focused.current=true;cancel.current=false;base.current={value:row.values[field.key]||'',version:row.fieldVersions[field.key]||0};};
  const blur=()=>{focused.current=false;if(cancel.current){setValue(row.values[field.key]||'');return;}if(value!==base.current.value)save(row.id,field.key,value,base.current.version);};
  const peers=sharedWith(state,row.id,field.key);const source=automaticLinks(state).find(l=>l.targetId===row.id&&l.mapping.some(m=>m.to===field.key&&m.mode==='copy'));
  return <label className="detail-field"><span>{field.label}<small>{field.ref}</small></span>{peers.length>1?<em className="shared-field-note"><Link2 size={11}/>Shared across {peers.length} linked rows · edit in any view</em>:row.unsharedFields?.includes(field.key)?<em className="local-field-note">Existing differing value retained{source&&!disabled&&<button type="button" onClick={()=>onJoin(field.key,source.sourceId)}>Use shared value from {source.sourceId}</button>}</em>:row.inheritedFields?.includes(field.key)?<em>Live draft input · editing makes this an independent assessment</em>:null}{field.options?<select disabled={disabled} value={value} onFocus={focus} onChange={e=>setValue(e.target.value)} onBlur={blur}>{field.options.map(o=><option key={o} value={o}>{o||'Not assessed'}</option>)}</select>:<textarea disabled={disabled} rows={value.length>100?4:2} value={value} placeholder="Add details…" onFocus={focus} onChange={e=>setValue(e.target.value)} onBlur={blur} onKeyDown={e=>{if(e.key==='Escape'){cancel.current=true;e.currentTarget.blur();}if(e.key==='Enter'&&(e.metaKey||e.ctrlKey))e.currentTarget.blur();}}/>}{field.hint&&<em>{field.hint}</em>}</label>;
}
function Context({row,state,onJump,onDetails}:{row:Row;state:Workspace;onJump:(id:string)=>void;onDetails:()=>void}){
  const evidence=state.evidence.filter(e=>row.evidenceIds.includes(e.id)||e.items.includes(associatedDesign(state,row)?.values.itemId||row.values.itemId));
  const related=state.rows.filter(r=>r.id!==row.id&&r.kind===row.kind&&state.evidence.some(e=>e.items.includes(row.values.itemId)&&e.items.includes(r.values.itemId)));
  return <>{row.kind==='SwFMEA'&&<SoftwareScope row={row} state={state} onJump={onJump}/>}<div className="context-risk"><RiskBadge row={row}/><span>{row.kind==='PFD'||row.kind==='CP'?'Process definition':row.values.status||'Draft'}</span></div><div className="context-block"><label>{row.kind==='PFD'||row.kind==='CP'?'REQUIREMENT':'FAILURE MODE'}</label><p>{row.values.failureMode||(row.values.allocation==='Needs allocation review'?'Confirm a software function before defining software failures.':row.values.requirement)||row.values.productCharacteristic||(isProcess(row.kind)?'Define the process requirement.':row.values.allocation==='Needs allocation review'?'Confirm a software function before defining software failures.':'Add a failure mode to start the analysis.')}</p></div><div className="effect-chain"><label>EFFECT PATH</label>{[['Local',row.values.localEffect||row.values.processEffect],['Next level',row.values.nextEffect],['End effect',row.values.endEffect]].filter(([,v])=>v).map(([label,value])=><div key={label}><span className="chain-point"/><small>{label}</small><p>{value}</p></div>)}</div>{row.kind==='SwFMEA'&&row.values.failureMode&&<div className="software-response">{[['DETECTED IN OPERATION',row.values.failureDetection],['COMPENSATING RESPONSE',row.values.compensation],['EFFECT AFTER RESPONSE',row.values.reevaluatedEffect]].filter(([,v])=>v).map(([label,value])=><div className="context-block" key={label}><label>{label}</label><p>{value}</p></div>)}</div>}<button className="text-button" onClick={onDetails}>Open all analysis fields <ArrowRight size={14}/></button><div className="section-rule"/><div className="panel-section-heading"><h3>Connected evidence</h3><span>{evidence.length}</span></div>{evidence.map(e=><section className="evidence-card" key={e.id}><h3 className="section-heading"><span className="evidence-icon"><FileText size={17}/></span><span><strong>{e.title}</strong><small>{e.reference} · Rev {e.version} · {e.type}</small></span></h3><p>{e.summary}</p><span className="evidence-footnote">{e.source?<a className="button secondary" href={pageUrl({view:!e.source.workspace||e.source.workspace==='life'?'life':'tools',tool:e.source.workspace==='alt_dual'?'alt':e.source.workspace,part:e.source.partId,run:e.source.runId,fmeaRow:row.id,fmeaKind:row.kind})}>Open saved result <ArrowUpRight size={12}/></a>:'Sample evidence'}</span>{e.source&&(e.source.scope?scopeChanged(e.source.scope,row):e.source.requirement!==(row.values.requirement||'')||e.source.failureMode!==(row.values.failureMode||''))&&<p className="evidence-review">Analysis scope changed; review applicability.</p>}</section>)}{!evidence.length&&<p className="muted small-text">No evidence is linked to this entry.</p>}{related.length>0&&<><div className="panel-section-heading related-heading"><h3>Related entries</h3><Network size={15}/></div>{related.slice(0,3).map(r=><button className="related-row" key={r.id} onClick={()=>onJump(r.id)}><span>{r.id}</span><strong>{r.values.item||r.values.failureMode}</strong><ArrowUpRight size={13}/></button>)}<p className="form-hint">Connections are based on shared evidence references.</p></>}<div className="section-rule"/><RowLinks row={row} state={state} onJump={onJump}/>{row.values.allocationBasis&&<details><summary>Allocation basis &amp; assumptions</summary><p>{row.values.allocationBasis}</p></details>}</>;
}
function SoftwareScope({row,state,onJump}:{row:Row;state:Workspace;onJump:(id:string)=>void}){
  const design=associatedDesign(state,row);
  return <div className="software-scope"><div className="panel-section-heading"><h3>{row.values.allocation||'Software allocation'}</h3><GitBranch size={15}/></div>{design&&<><button className="text-button" onClick={()=>onJump(design.id)}>{design.values.item} · {design.values.itemId} <ArrowUpRight size={13}/></button><div className="context-block"><label>LIVE DESIGN REQUIREMENT</label><p>{design.values.requirement||'Not yet defined'}</p></div></>}<p className="form-hint">{row.values.allocation==='Allocated'?'Example software assessment · validate requirements and controls with the project team.':'Design inputs stay linked while the software scope is reviewed.'}</p></div>;
}
function RowLinks({row,state,onJump}:{row:Row;state:Workspace;onJump:(id:string)=>void}){
  const rows=familyRows(state,row),incoming=automaticLinks(state).filter(l=>l.targetId===row.id);
  return <><div className="panel-section-heading"><h3>Linked FMEA rows</h3><CheckCircle2 size={16}/></div><p className="panel-subtitle">{state.syncVersion?'Edit a shared field in any linked row.':'Relationships recorded in this historical revision.'}</p><div className="connected-views">{kinds.map(kind=><div key={kind}><strong>{kindNames[kind]}</strong>{rows.filter(r=>r.kind===kind).map(r=><button key={r.id} title={isProcess(r.kind)?r.values.function:r.values.item} disabled={r.id===row.id} onClick={()=>onJump(r.id)}>{r.id}{isProcess(r.kind)&&r.values.itemId&&<small> · {r.values.itemId}</small>}{r.id===row.id?<Check size={12}/>:<ArrowUpRight size={12}/>}</button>)}</div>)}</div>{incoming.some(l=>l.mapping.some(m=>m.mode!=='copy'))&&<><div className="panel-section-heading"><h3>Live engineering inputs</h3><GitBranch size={16}/></div><p className="panel-subtitle">Source edits update live inputs. Local assessments are independent.</p>{incoming.map(link=>{const source=state.rows.find(r=>r.id===link.sourceId)!;return <section className="live-inputs" key={link.id}><h3 className="section-heading">{source.id} · {kindNames[source.kind]}</h3>{link.mapping.filter(m=>m.mode!=='copy').map((m,i)=><div key={i}><strong>{fields[source.kind].find(f=>f.key===m.from)?.label} → {fields[row.kind].find(f=>f.key===m.to)?.label}</strong><p>{source.values[m.from]||'Not yet defined'}</p><small>{m.ref} · {m.mode==='context'?'Context only':row.localFields?.includes(m.to)?'Receiving assessment kept separate':'Live draft input'}</small></div>)}</section>;})}</>}</>;
}
function Modal({title,eyebrow,close,children,wide=false}:{title:string;eyebrow?:string;close:()=>void;children:ReactNode;wide?:boolean}){
  const ref=useRef<HTMLDivElement>(null);
  useEffect(()=>{const before=document.activeElement as HTMLElement;ref.current?.focus();return()=>before?.focus?.();},[]);
  return <div className="modal-overlay" onMouseDown={e=>{if(e.target===e.currentTarget)close();}}><div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title} className={'modal '+(wide?'modal-wide':'')} onKeyDown={e=>{if(e.key==='Escape')close();if(e.key==='Tab'){const els=ref.current?.querySelectorAll<HTMLElement>('button:not(:disabled),a[href],input:not(:disabled),select:not(:disabled),textarea:not(:disabled)');if(!els?.length)return;const first=els[0],last=els[els.length-1];if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}else if(!e.shiftKey&&(document.activeElement===last||document.activeElement===ref.current)){e.preventDefault();first.focus();}}}}><div className="modal-heading"><div>{eyebrow&&<div className="eyebrow">{eyebrow}</div>}<h2>{title}</h2></div><button className="icon-button" onClick={close} aria-label="Close dialog"><X size={20}/></button></div>{children}</div></div>;
}
function NameModal({title,label,placeholder,note,close,save}:{title:string;label:string;placeholder:string;note:string;close:()=>void;save:(s:string)=>Promise<void>}){
  const [name,setName]=useState(''),[busy,setBusy]=useState(false);
  return <Modal title={title} close={close}><p className="modal-intro">{note}</p><label className="form-label">{label}</label><input className="form-input" value={name} maxLength={100} onChange={e=>setName(e.target.value)} placeholder={placeholder}/><div className="modal-actions"><button className="button secondary" onClick={close}>Cancel</button><button className="button primary" disabled={!name.trim()||busy} onClick={async()=>{setBusy(true);try{await save(name);}finally{setBusy(false);}}}>Capture baseline</button></div></Modal>;
}
function StandardModal({close}:{close:()=>void}){
  return <Modal title="SAE1025 analysis profile" eyebrow="ISSUED JANUARY 2026" close={close} wide><p className="modal-intro">This prototype uses the supplied standard’s data elements and linkage guidance. Automatically creating placeholders in all six views is an application workflow choice, including the software view; it is not a requirement that every item has a software failure. The initial profile uses the illustrative criticality matrices in Appendix E.</p><div className="standard-summary"><div><strong>1–5</strong><span>Severity, occurrence<br/>and discovery ratings</span></div><div><strong>SOD / SO</strong><span>Matrix-based criticality<br/>by analysis type</span></div><div><strong>6 analyses</strong><span>Automatic rows<br/>and shared values</span></div></div><div className="profile-table">{[['Design FMEA','§6 · Figures 7, 9, 11','Separate local, next-level, pre-compensation and reevaluated end effects. SOD criticality.'],['Process FMEA','§9 · Figures 37, 39, 41','Operation scope comes from the PFD. Process and product effects remain separate. SOD criticality.'],['Supportability FMEA','§7 · Figures 17, 19','Includes functional failure, prediction, maintenance concept and quantitative failure rate. SO criticality.'],['Software FMEA','§8 · Appendix C.2','Records existence, manifestation, prevention and detection inputs. The raw occurrence formula needs a project-approved mapping to the 1–5 SO matrix.'],['Linked analyses','Appendix J · pp.132–137','Shared fields stay synchronized and related rows appear automatically. Multiple PFD requirements create separate process and control-plan rows. Engineering judgments stay analysis-specific.'],['Process flow / control plan','Appendices H, J and K','Operations, requirements, characteristics and controls retain their cross-analysis identifiers.']].map(([name,ref,desc])=><div key={name}><strong>{name}<small>{ref}</small></strong><p>{desc}</p></div>)}</div><div className="callout"><strong>Ground rules for this prototype</strong><p>Example matrices are used without project tailoring. Rows and evidence are fictional. Quantitative criticality (Appendix A), formal approval controls, complete FMEA planning and controlled document management remain outside this first prototype.</p><p>Some figures and cross-references differ from the prose. Field references follow the corresponding written clauses. Software occurrence is not silently rounded or capped.</p></div><div className="modal-actions"><button className="button primary" onClick={close}>Back to the analysis</button></div></Modal>;
}
