import { fields, kinds, mappingFor, type Workspace, type Kind, type Event } from './schema';
import { makeRow } from './seed';
import { mappingId, requirementLines, splitRequirement, transferValues, type TransferEntry } from './column-transfer';
import { reconcile, writeConnectedField } from './auto-sync';
export class CommandError extends Error {
  constructor(message: string, public status = 400, public detail?: unknown) { super(message); }
}
type Edit = { rowId: string; field: string; value: string; expectedVersion: number };
export type Command = { id: string; type: 'edit'|'add'|'handoff'|'baseline'|'reviewLink'|'transferColumns'|'joinShared'; actor?: string; edits?: Edit[]; kind?: Kind; rowId?:string; field?:string; sourceId?: string; sourceKind?: Kind; targetKind?: Kind; sourceRevision?: number; values?: Record<string,string>; rationale?: string; name?: string; linkId?: string; expectedRevision?: number; columns?: string[]; entries?: TransferEntry[] };
const clean=(s: unknown,max=4000)=>typeof s==='string' && s.length<=max;
/** A client-chosen identity: a string of letters, digits and hyphens. Non-strings are refused, not coerced. */
export const isId = (value: unknown, max = 100): value is string => typeof value === 'string' && value.length <= max && /^[a-zA-Z0-9-]+$/.test(value);

export function applyCommand(input: Workspace, cmd: Command, principal: string, author: string): Workspace {
  if (!cmd || !clean(cmd.id,100) || !cmd.id) throw new CommandError('A command identifier is required.');
  if (input.events.some(e=>e.commandId===cmd.id)) return input;
  if(input.syncVersion&&['handoff','transferColumns'].includes(cmd.type))throw new CommandError('Analyses now stay connected automatically. Reload the workspace to use the updated view.');
  const state=structuredClone(input); const revision=state.revision+1;
  const event: Event={id:'EV-'+revision,revision,author,principal,at:new Date().toISOString(),description:'',changes:[],commandId:cmd.id};
  if(cmd.type==='edit') {
    if(!Array.isArray(cmd.edits)||!cmd.edits.length||cmd.edits.length>100) throw new CommandError('Provide 1–100 field edits.');
    const seen=new Set<string>();
    for(const edit of cmd.edits) {
      if(!edit||typeof edit!=='object')throw new CommandError('Invalid field or value.');
      const row=state.rows.find(r=>r.id===edit.rowId);
      if(!row) throw new CommandError('This row no longer exists.',404);
      const def=fields[row.kind].find(f=>f.key===edit.field);
      if(!def||!clean(edit.value)||!Number.isInteger(edit.expectedVersion)) throw new CommandError('Invalid field or value.');
      if(def.options&&!def.options.includes(edit.value)) throw new CommandError('Choose a permitted value for '+def.label+'.');
      const keys=[edit.rowId+':'+edit.field,...(state.sharedFields||[]).filter(g=>g.cells.some(c=>c.rowId===edit.rowId&&c.field===edit.field)).flatMap(g=>g.cells.map(c=>c.rowId+':'+c.field))];
      if(keys.some(key=>seen.has(key)))throw new CommandError('A shared field may only appear once in an edit.');keys.forEach(key=>seen.add(key));
      const currentVersion=row.fieldVersions[edit.field]||0;
      if(currentVersion!==edit.expectedVersion) throw new CommandError('This field changed while you were editing.',409,{rowId:row.id,field:edit.field,current:row.values[edit.field]||'',currentVersion,proposed:edit.value});
      if(row.values[edit.field]===edit.value)continue;
      if(state.syncVersion)writeConnectedField(state,row,edit.field,edit.value,event);
      else {event.changes.push({field:def.label,before:row.values[edit.field]||'',after:edit.value});row.values[edit.field]=edit.value;row.fieldVersions[edit.field]=revision;row.revision=revision;}
      event.rowId=row.id;
    }
    if(!event.changes.length)return input;
    event.description='Updated '+event.rowId;
  } else if(cmd.type==='joinShared') {
    if(cmd.expectedRevision!==state.revision)throw new CommandError('The analysis changed. Review the current shared value before reconnecting.',409);
    const row=state.rows.find(r=>r.id===cmd.rowId),source=state.rows.find(r=>r.id===cmd.sourceId);
    const link=state.links.find(l=>l.automatic&&l.sourceId===source?.id&&l.targetId===row?.id&&l.mapping.some(m=>m.to===cmd.field&&m.mode==='copy'));
    const mapping=link?.mapping.find(m=>m.to===cmd.field&&m.mode==='copy');
    if(!row||!source||!mapping||!cmd.field||!row.unsharedFields?.includes(cmd.field))throw new CommandError('This field is not a retained local value with that shared source.');
    const value=source.kind==='PFD'&&mapping.from==='requirement'?requirementLines(source)[link!.requirementIndex||0]||'':source.values[mapping.from]||'';
    row.unsharedFields=row.unsharedFields.filter(f=>f!==cmd.field);writeConnectedField(state,row,cmd.field,value,event);
    event.rowId=row.id;event.description='Reconnected shared field in '+row.id;
  } else if(cmd.type==='add') {
    if(!cmd.kind||!kinds.includes(cmd.kind))throw new CommandError('Choose an analysis type.');
    const row=makeRow(newRowId(state,cmd.kind),cmd.kind);
    if(state.syncVersion){row.familyId='ENTRY-'+row.id;row.localFields=[];}
    row.revision=revision;state.rows.push(row);event.rowId=row.id;event.description='Added '+row.id;
  } else if(cmd.type==='handoff') {
    const source=state.rows.find(r=>r.id===cmd.sourceId);
    if(!source||!cmd.targetKind||!kinds.includes(cmd.targetKind))throw new CommandError('Choose a source and destination.');
    if(source.revision!==cmd.sourceRevision)throw new CommandError('The source changed. Reopen the handoff to review the latest revision.',409);
    const mapping=mappingFor(source.kind,cmd.targetKind);if(!mapping.length)throw new CommandError('No supported linkage for this pair.');
    if(splitRequirement(source,cmd.targetKind,mapping)&&requirementLines(source).length>1)throw new CommandError('Use Transfer columns to give each PFD requirement its own receiving row.');
    if(!clean(cmd.rationale,2000)||!cmd.rationale?.trim())throw new CommandError('Record the engineering judgment for this handoff.');
    const values: Record<string,string>={};
    for(const [key,value] of Object.entries(cmd.values||{})) {
      const def=fields[cmd.targetKind].find(f=>f.key===key);
      if(!def||!clean(value)||(def.options&&!def.options.includes(value)))throw new CommandError('Invalid target field.');
      values[key]=value;
    }
    // Direct-copy fields remain exact at the selected source revision.
    for(const map of mapping)if(map.mode==='copy')values[map.to]=source.values[map.from]||'';
    if((cmd.targetKind==='PFMEA'||cmd.targetKind==='PFD'||cmd.targetKind==='CP')&&(!values.itemId?.trim()||!values.function?.trim()))throw new CommandError('Identify the target operation and its function.');
    if(cmd.targetKind==='PFMEA'&&!values.requirement?.trim())throw new CommandError('Define one process requirement for this row.');
    if(cmd.targetKind==='SupFMEA'&&(!values.maintenanceConcept?.trim()||(!values.functionalFailure?.trim()&&!values.failureMode?.trim())))throw new CommandError('Define the maintenance concept and a functional failure or failure mode.');
    const target=makeRow(newRowId(state,cmd.targetKind),cmd.targetKind,values);target.revision=revision;
    target.fieldVersions=Object.fromEntries(Object.keys(values).map(k=>[k,revision]));
    target.evidenceIds=[...source.evidenceIds];state.rows.push(target);
    state.links.push({id:'LINK-'+revision+'-'+target.id,sourceId:source.id,targetId:target.id,sourceRevision:source.revision,snapshot:{...source.values},mapping,rationale:cmd.rationale!,createdAt:event.at,reviewedBy:author,reviewPending:true});
    event.rowId=target.id;event.description='Linked '+source.id+' → '+target.id;
    event.changes=[{field:'Engineering judgment',before:'',after:cmd.rationale!}];
  } else if(cmd.type==='transferColumns') {
    if (cmd.expectedRevision !== input.revision) throw new CommandError('The analysis changed while this transfer was open. Reopen Transfer columns to preview the current values.',409);
    if (!cmd.sourceKind || !cmd.targetKind || !kinds.includes(cmd.sourceKind) || !kinds.includes(cmd.targetKind)) throw new CommandError('Choose the source and receiving analyses.');
    if (!clean(cmd.rationale,2000) || !cmd.rationale?.trim()) throw new CommandError('Record the column transfer rationale.');
    const allowed = mappingFor(cmd.sourceKind,cmd.targetKind);
    if (!Array.isArray(cmd.columns) || !cmd.columns.length || new Set(cmd.columns).size !== cmd.columns.length || cmd.columns.some(id=>!allowed.some(m=>mappingId(m)===id))) throw new CommandError('Choose supported column mappings.');
    const maps = allowed.filter(m=>cmd.columns!.includes(mappingId(m)));
    const writable = maps.filter(m=>m.mode!=='context');
    if (!writable.length) throw new CommandError('Choose at least one column to populate. Context alone does not populate a column.');
    if (!Array.isArray(cmd.entries) || !cmd.entries.length || cmd.entries.length>250) throw new CommandError('Transfer 1–250 receiving rows at a time.');
    const destinations = new Set<string>();
    let created=0, updated=0;
    for (const [index,entry] of cmd.entries.entries()) {
      if (!entry || typeof entry !== 'object') throw new CommandError('Invalid receiving row.');
      const source = input.rows.find(r=>r.id===entry.sourceId && r.kind===cmd.sourceKind);
      if (!source || source.revision!==entry.sourceRevision) throw new CommandError('A source row changed. Reopen the column preview.',409);
      const lines = requirementLines(source);
      const split = splitRequirement(source,cmd.targetKind,maps);
      if (split && lines.length>1 && entry.requirementIndex===undefined) throw new CommandError('Give each process-flow requirement a separate receiving row.');
      if (entry.requirementIndex!==undefined && (!split || !Number.isInteger(entry.requirementIndex) || entry.requirementIndex<0 || entry.requirementIndex>=lines.length)) throw new CommandError('Invalid process-flow requirement selection.');
      const prior = entry.targetId ? state.rows.find(r=>r.id===entry.targetId && r.kind===cmd.targetKind) : undefined;
      if (entry.targetId && (!prior || prior.revision!==entry.targetRevision)) throw new CommandError('A receiving row changed. Reopen the column preview.',409);
      if (prior && destinations.has(prior.id)) throw new CommandError('A receiving row may appear only once in a transfer. Use separate rows for distinct requirements.');
      if (prior) destinations.add(prior.id);
      const values = {...transferValues(source,writable,entry.requirementIndex)};
      if (!entry.values || typeof entry.values!=='object' || Array.isArray(entry.values)) throw new CommandError('Invalid column values.');
      for (const [key,value] of Object.entries(entry.values)) {
        const def=fields[cmd.targetKind].find(f=>f.key===key);
        if (!writable.some(m=>m.to===key) || !def || !clean(value) || (def.options&&!def.options.includes(value))) throw new CommandError('Only the selected receiving columns can change.');
        values[key]=value;
      }
      // Copies are derived from the authoritative source, not trusted client values.
      Object.assign(values,transferValues(source,writable.filter(m=>m.mode==='copy'),entry.requirementIndex));
      const target=prior || makeRow(newRowId(state,cmd.targetKind),cmd.targetKind);
      for (const [key,value] of Object.entries(values)) {
        const before=target.values[key]||'';
        if (before!==value) {
          event.changes.push({field:target.id+' · '+fields[cmd.targetKind].find(f=>f.key===key)!.label,before,after:value});
          target.values[key]=value;target.fieldVersions[key]=revision;
        }
      }
      target.revision=revision;
      if (!prior) {target.evidenceIds=[...source.evidenceIds];state.rows.push(target);created++;} else updated++;
      state.links.push({id:'COL-'+revision+'-'+index,transferId:'TRANSFER-'+revision,sourceId:source.id,targetId:target.id,sourceRevision:source.revision,snapshot:{...source.values},mapping:maps,rationale:cmd.rationale!,createdAt:event.at,reviewedBy:author,reviewPending:true,requirementIndex:entry.requirementIndex});
    }
    event.description=`Transferred ${writable.length} column mappings · ${cmd.sourceKind} → ${cmd.targetKind} · ${created} new / ${updated} existing rows`;
    event.changes.push({field:'Transfer rationale',before:'',after:cmd.rationale!});
  } else if(cmd.type==='baseline') {
    if(!clean(cmd.name,100)||!cmd.name?.trim())throw new CommandError('Name the baseline.');
    state.baselines.push({id:'BASE-'+revision,name:cmd.name.trim(),revision:input.revision,author,at:event.at});
    event.description='Captured baseline: '+cmd.name.trim();
  } else if(cmd.type==='reviewLink') {
    const link=state.links.find(l=>l.id===cmd.linkId);
    if(!link)throw new CommandError('Link not found.',404);
    const source=state.rows.find(r=>r.id===link.sourceId)!;
    if(source.revision!==cmd.sourceRevision||state.revision!==cmd.expectedRevision)throw new CommandError('The analysis changed during review. Reopen the review.',409);
    if(!clean(cmd.rationale,2000)||!cmd.rationale?.trim())throw new CommandError('Record the review decision.');
    link.snapshot={...source.values};link.sourceRevision=source.revision;link.reviewedBy=author;link.reviewPending=false;link.rationale=cmd.rationale!;
    event.rowId=link.targetId;event.description='Reviewed link '+link.sourceId+' → '+link.targetId;
    event.changes=[{field:'Review decision (target values preserved)',before:'',after:cmd.rationale!}];
  } else throw new CommandError('Unknown action.');
  if(state.syncVersion&&['edit','add','joinShared'].includes(cmd.type)){
    const count=state.rows.length;reconcile(state,event);
    if(cmd.type==='add')event.description='Added connected entry '+event.rowId+' across all analyses';
    if(state.rows.length>count)event.changes.push({field:'Connected analyses',before:'',after:(state.rows.length-count)+' related rows created automatically'});
  }
  state.revision=revision;state.events.push(event);return state;
}
function newRowId(state: Workspace, kind: Kind) {
  const prefix=({DFMEA:'DF',PFMEA:'PF',SupFMEA:'SUP',SwFMEA:'SW',PFD:'PFD',CP:'CP'} as const)[kind];
  const count=state.rows.filter(r=>r.kind===kind).reduce((m,r)=>Math.max(m,Number(r.id.split('-').at(-1))||0),0)+1;
  return prefix+'-'+String(count).padStart(3,'0');
}
