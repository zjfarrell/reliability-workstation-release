import { kinds, fields, mappingFor, type Workspace, type Row, type Kind, type Event, type CellRef, type Link } from './schema';
import { makeRow } from './seed';

export const activeRows = (state:Workspace) => state.rows.filter(r=>!r.retired);
export const automaticLinks = (state:Workspace) => state.links.filter(l=>state.syncVersion?l.automatic:true);
export function familyRows(state:Workspace,row:Row) {
  if(row.familyId)return activeRows(state).filter(r=>r.familyId===row.familyId);
  // Historical snapshots retain their original explicit relationships.
  const ids=new Set([row.id]);let changed=true;
  while(changed){changed=false;for(const link of state.links)if(ids.has(link.sourceId)||ids.has(link.targetId))for(const id of [link.sourceId,link.targetId])if(!ids.has(id)){ids.add(id);changed=true;}}
  return activeRows(state).filter(r=>ids.has(r.id));
}
export function familyTitle(state:Workspace,row:Row) {
  const rows=familyRows(state,row);
  return rows.find(r=>r.kind==='DFMEA'&&r.values.item)?.values.item || rows.find(r=>r.values.item)?.values.item || rows.find(r=>r.values.function)?.values.function || 'New connected entry';
}
export function associatedDesign(state:Workspace,row:Row) {
  return familyRows(state,row).find(r=>r.kind==='DFMEA'&&!!r.values.item);
}
export function operationFor(state:Workspace,row:Row) {
  if(row.kind==='PFD')return row;
  return activeRows(state).find(r=>r.id===(row.requirementSource||automaticLinks(state).find(l=>l.targetId===row.id&&state.rows.find(s=>s.id===l.sourceId)?.kind==='PFD')?.sourceId));
}
export function counterpartFor(state:Workspace,row:Row,kind:Kind) {
  if(row.kind===kind)return row;
  const family=familyRows(state,row),operation=operationFor(state,row);
  if(operation){
    if(kind==='PFD')return operation;
    const counterpart=family.find(r=>r.kind===kind&&r.requirementSource===operation.id&&r.requirementIndex===(row.requirementIndex||0));
    if(counterpart)return counterpart;
  }
  return family.find(r=>r.kind===kind);
}
export function sharedWith(state:Workspace,rowId:string,field:string) {
  return [...new Set((state.sharedFields||[]).filter(g=>g.cells.some(c=>c.rowId===rowId&&c.field===field)).flatMap(g=>g.cells.map(c=>c.rowId)))];
}
const key=(c:CellRef)=>`${c.rowId}:${c.field}:${c.line??''}`;
const add=(values:string[]|undefined,value:string)=>[...new Set([...(values||[]),value])];
const lines=(row:Row)=>(row.values.requirement||'').split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
const rowOf=(s:Workspace,id:string)=>s.rows.find(r=>r.id===id)!;
function valueAt(s:Workspace,c:CellRef) {const r=rowOf(s,c.rowId);return c.line===undefined?r.values[c.field]||'':lines(r)[c.line]||'';}
export function nextRowId(state:Workspace,kind:Kind) {
  const prefix=({DFMEA:'DF',PFMEA:'PF',SupFMEA:'SUP',SwFMEA:'SW',PFD:'PFD',CP:'CP'} as const)[kind];
  return prefix+'-'+String(state.rows.filter(r=>r.kind===kind).reduce((n,r)=>Math.max(n,Number(r.id.split('-').at(-1))||0),0)+1).padStart(3,'0');
}
function put(s:Workspace,c:CellRef,value:string,event:Event,manual=false) {
  const row=rowOf(s,c.rowId);let next=value;
  if(c.line!==undefined){const parts=lines(row);while(parts.length<=c.line)parts.push('');parts[c.line]=value;next=parts.join('\n');}
  const before=row.values[c.field]||'';
  if(before!==next){row.values[c.field]=next;row.fieldVersions[c.field]=event.revision;row.revision=event.revision;event.changes.push({field:row.id+' · '+(fields[row.kind].find(f=>f.key===c.field)?.label||c.field),before,after:next});}
  if(manual){row.localFields=add(row.localFields,c.field);if(row.inheritedFields)row.inheritedFields=row.inheritedFields.filter(f=>f!==c.field);}
}
/** One shared value can be edited from any analysis; propagate in this transaction. */
export function writeConnectedField(s:Workspace,row:Row,field:string,value:string,event:Event) {
  put(s,{rowId:row.id,field},value,event,true);
  if(row.kind==='PFD'&&field==='requirement')return;
  const groups=(s.sharedFields||[]).filter(g=>g.cells.some(c=>c.rowId===row.id&&c.field===field));
  for(const group of groups){const source=group.cells.find(c=>c.rowId===row.id&&c.field===field)!;const incoming=valueAt(s,source);for(const c of group.cells)put(s,c,incoming,event,true);}
}
function create(s:Workspace,kind:Kind,familyId:string,event:Event) {
  const row=makeRow(nextRowId(s,kind),kind);row.familyId=familyId;row.autoCreated=true;row.revision=event.revision;s.rows.push(row);return row;
}
function initializeFamilies(s:Workspace) {
  const parent=new Map(s.rows.map(r=>[r.id,r.id]));
  const find=(id:string):string=>parent.get(id)===id?id:find(parent.get(id)!);
  const join=(a:string,b:string)=>{if(parent.has(a)&&parent.has(b))parent.set(find(b),find(a));};
  for(const l of s.links)join(l.sourceId,l.targetId);
  // Existing operation identity + exact requirement is an explicit scope match, not row position.
  for(const pfd of s.rows.filter(r=>r.kind==='PFD'))for(const pf of s.rows.filter(r=>r.kind==='PFMEA'))if(pfd.values.itemId&&pfd.values.itemId===pf.values.itemId&&pfd.values.requirement===pf.values.requirement)join(pfd.id,pf.id);
  for(const row of s.rows){row.familyId='ENTRY-'+find(row.id);row.localFields=Object.keys(row.values).filter(k=>!!row.values[k]);}
}
/** Preserve branch identities when the process-flow requirement list is reordered. */
function alignRequirements(s:Workspace,pfd:Row,event:Event) {
  const values=lines(pfd);if(!values.length)values.push('');
  const old=pfd.requirements||values.map((value,index)=>({id:`REQ-${pfd.id}-initial-${index}`,value}));
  const used=new Set<string>();
  const next=values.map(value=>{const match=old.find(r=>r.value===value&&!used.has(r.id));if(match)used.add(match.id);return match?{...match}:undefined;});
  const remaining=old.filter(r=>!used.has(r.id));
  // Equal-length edits rename existing entries; insertions/deletions never reuse an unmatched branch.
  for(let index=0;index<values.length;index++)if(!next[index]){
    const previous=values.length===old.length?remaining.shift():undefined;
    next[index]={id:previous?.id||`REQ-${pfd.id}-${event.revision}-${index}`,value:values[index]};
  }
  pfd.requirements=next as {id:string;value:string}[];
  for(const row of s.rows.filter(r=>r.requirementSource===pfd.id)){
    row.requirementId??=old[row.requirementIndex||0]?.id;
    const index=pfd.requirements.findIndex(r=>r.id===row.requirementId);
    const retired=index<0;
    if(row.retired!==retired){row.retired=retired;row.revision=event.revision;}
    if(retired)continue;
    row.requirementIndex=index;
    const field=row.kind==='PFMEA'?'requirement':'productCharacteristic';
    if(!row.unsharedFields?.includes(field))put(s,{rowId:row.id,field},pfd.requirements[index].value,event);
  }
}
function buildLinks(s:Workspace,event:Event) {
  const legacy=s.links.filter(l=>!l.automatic),previous=s.links.filter(l=>l.automatic),links:Link[]=[];
  const connect=(source:Row,target:Row,index?:number)=>{
    if(source.retired||target.retired)return;
    const mapping=mappingFor(source.kind,target.kind);if(!mapping.length)return;
    const id=`AUTO-${source.id}-${target.id}`;if(links.some(l=>l.id===id))return;
    const prior=previous.find(l=>l.id===id);
    links.push({id,sourceId:source.id,targetId:target.id,sourceRevision:source.revision,snapshot:{},mapping,rationale:'Automatically connected analysis views. Shared fields update together; engineering assessments remain specific to their analysis.',createdAt:prior?.createdAt||event.at,reviewedBy:'Automatic synchronization',reviewPending:false,automatic:true,...(index!==undefined?{requirementIndex:index}:{})});
  };
  for(const familyId of new Set(activeRows(s).map(r=>r.familyId).filter(Boolean) as string[])) {
    const all=()=>s.rows.filter(r=>r.familyId===familyId&&!r.retired);
    for(const kind of kinds)if(!all().some(r=>r.kind===kind))create(s,kind,familyId,event);
    const pfds=all().filter(r=>r.kind==='PFD');
    for(const pfd of pfds){
      alignRequirements(s,pfd,event);
      const count=pfd.requirements!.length;
      for(let index=0;index<count;index++)for(const kind of ['PFMEA','CP'] as const){
        const requirement=pfd.requirements![index];const part=requirement.value;const field=kind==='PFMEA'?'requirement':'productCharacteristic';
        let target=s.rows.find(r=>r.familyId===familyId&&r.kind===kind&&r.requirementSource===pfd.id&&r.requirementId===requirement.id);
        if(!target)target=all().find(r=>r.kind===kind&&!r.requirementSource&&legacy.some(l=>l.sourceId===pfd.id&&l.targetId===r.id&&(l.requirementIndex===index||(count===1&&l.requirementIndex===undefined))));
        if(!target&&pfd.values.itemId)target=all().find(r=>r.kind===kind&&!r.requirementSource&&r.values.itemId===pfd.values.itemId&&r.values[field]===part);
        if(!target)target=all().find(r=>r.kind===kind&&!r.requirementSource&&(r.autoCreated||(pfds.length===1&&all().filter(x=>x.kind===kind).length===1)));
        if(!target)target=create(s,kind,familyId,event);
        target.requirementSource=pfd.id;target.requirementIndex=index;target.requirementId=requirement.id;target.retired=false;
        connect(pfd,target,index);
      }
    }
    for(const pf of all().filter(r=>r.kind==='PFMEA')){
      let cp=all().find(r=>r.kind==='CP'&&pf.requirementSource&&r.requirementSource===pf.requirementSource&&r.requirementIndex===pf.requirementIndex);
      if(!cp)cp=all().find(r=>r.kind==='CP'&&[...legacy,...previous].some(l=>l.sourceId===pf.id&&l.targetId===r.id));
      if(!cp)cp=create(s,'CP',familyId,event);
      connect(pf,cp);
    }
    const design=all().find(r=>r.kind==='DFMEA')!;
    for(const other of all())if(['PFMEA','SupFMEA','PFD','SwFMEA'].includes(other.kind))connect(design,other);
  }
  // Give design/shared product fields priority; then operation scope; finally process controls.
  links.sort((a,b)=>kinds.indexOf(rowOf(s,a.sourceId).kind)-kinds.indexOf(rowOf(s,b.sourceId).kind));
  s.links=[...legacy,...links];
}
function bindCopies(s:Workspace,event:Event) {
  const refs=new Map<string,CellRef>(),parent=new Map<string,string>();
  const find=(id:string):string=>parent.get(id)===id?id:find(parent.get(id)!);
  const register=(c:CellRef)=>{const k=key(c);refs.set(k,c);if(!parent.has(k))parent.set(k,k);return k;};
  for(const link of s.links.filter(l=>l.automatic))for(const m of link.mapping.filter(m=>m.mode==='copy')){
    const source=rowOf(s,link.sourceId),target=rowOf(s,link.targetId);
    if(source.unsharedFields?.includes(m.from)||target.unsharedFields?.includes(m.to))continue;
    const a={rowId:source.id,field:m.from,...(source.kind==='PFD'&&m.from==='requirement'?{line:link.requirementIndex||0}:{})};
    const b={rowId:target.id,field:m.to};const ka=register(a),kb=register(b);parent.set(find(kb),find(ka));
  }
  const grouped=new Map<string,CellRef[]>();
  for(const [id,ref]of refs){const group=find(id);grouped.set(group,[...(grouped.get(group)||[]),ref]);}
  s.sharedFields=[];
  for(const cells of grouped.values()){
    const canonical=cells.find(c=>valueAt(s,c)!=='')||cells[0],value=valueAt(s,canonical);
    const compatible=cells.filter(c=>{
      const current=valueAt(s,c);if(current&&current!==value){const r=rowOf(s,c.rowId);r.unsharedFields=add(r.unsharedFields,c.field);return false;}return true;
    });
    if(compatible.length<2)continue;
    const locked=compatible.some(c=>rowOf(s,c.rowId).localFields?.includes(c.field));
    const version=Math.max(...compatible.map(c=>rowOf(s,c.rowId).fieldVersions[c.field]||0));
    for(const c of compatible){put(s,c,value,event,locked);rowOf(s,c.rowId).fieldVersions[c.field]=Math.max(version,rowOf(s,c.rowId).fieldVersions[c.field]||0);}
    s.sharedFields.push({id:compatible.map(key).sort()[0],cells:compatible});
  }
}
function engineeringInputs(s:Workspace,event:Event) {
  const links=s.links.filter(l=>l.automatic),inputs=new Map<string,{row:Row;field:string;values:string[]}>();
  for(const l of links)for(const m of l.mapping.filter(m=>m.mode==='review')){
    const row=rowOf(s,l.targetId);
    if(row.localFields?.includes(m.to)||row.unsharedFields?.includes(m.to))continue;
    // A direct shared value takes precedence over an engineering-input suggestion.
    if(links.some(other=>other.targetId===row.id&&other.mapping.some(x=>x.to===m.to&&x.mode==='copy')))continue;
    const id=row.id+':'+m.to,entry=inputs.get(id)||{row,field:m.to,values:[]};
    const value=rowOf(s,l.sourceId).values[m.from]||'';if(value&&!entry.values.includes(value))entry.values.push(value);inputs.set(id,entry);
  }
  for(const {row,field,values}of inputs.values()){
    const value=values.join('\n'),groups=s.sharedFields?.filter(g=>g.cells.some(c=>c.rowId===row.id&&c.field===field))||[];
    if(groups.some(g=>g.cells.some(c=>rowOf(s,c.rowId).localFields?.includes(c.field))))continue;
    put(s,{rowId:row.id,field},value,event);row.inheritedFields=add(row.inheritedFields,field);
    for(const g of groups)for(const c of g.cells){put(s,c,value,event);rowOf(s,c.rowId).inheritedFields=add(rowOf(s,c.rowId).inheritedFields,c.field);}
  }
}
export function reconcile(s:Workspace,event:Event) {
  // Four bounded passes cover DFMEA → process flow → process FMEA → control plan.
  for(let pass=0;pass<4;pass++){buildLinks(s,event);bindCopies(s,event);engineeringInputs(s,event);}
  for(const l of s.links.filter(l=>l.automatic)){const source=rowOf(s,l.sourceId);l.sourceRevision=source.revision;l.snapshot={...source.values};}
}
export function upgradeWorkspace(input:Workspace):Workspace {
  if(input.syncVersion===1)return input;
  const s=structuredClone(input),revision=s.revision+1;
  const event:Event={id:'EV-'+revision,revision,author:'Workstation',principal:'system',at:new Date().toISOString(),description:'Connected existing analyses for automatic synchronization',changes:[],commandId:'automatic-sync-v1'};
  initializeFamilies(s);s.syncVersion=1;reconcile(s,event);s.revision=revision;s.events.push(event);return s;
}
