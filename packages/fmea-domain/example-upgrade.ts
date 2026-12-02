import { type Workspace, type Row, type Event, fields } from './schema';
import { activeRows, familyRows, nextRowId, reconcile, writeConnectedField } from './auto-sync';
import { makeRow, seedWorkspace } from './seed';
import { processExamples } from './process-examples';

/** Complete the fictional example once, preserving edited cells and earlier snapshots. */
export function completeProcessExample(input:Workspace):Workspace {
  if(input.exampleVersion===1)return input;
  const s=structuredClone(input),revision=s.revision+1;
  const event:Event={id:'EV-'+revision,revision,author:'Workstation',principal:'system',at:new Date().toISOString(),description:'Completed sample process operations and item associations',commandId:'process-example-v1',changes:[]};
  const original=new Map(seedWorkspace().rows.map(r=>[r.id,r]));
  const userEdited=(row:Row,field?:string)=>s.events.some(e=>e.principal!=='system'&&/^Updated |^Reconnected /.test(e.description)&&e.changes.some(c=>{
    const label=field?fields[row.kind].find(f=>f.key===field)?.label:undefined;
    return field?c.field===row.id+' · '+label||(e.rowId===row.id&&c.field===label):c.field.startsWith(row.id+' · ')||e.rowId===row.id;
  }));
  const byId=(id:string)=>s.rows.find(r=>r.id===id&&!r.retired);
  const retire=(row:Row)=>{row.retired=true;row.revision=revision;event.changes.push({field:row.id+' · Duplicate placeholder',before:'Active',after:'Retained in history; consolidated under the named design item'});};
  const merge=(source:Row,design:Row,software=false)=>{
    if(source.familyId===design.familyId)return;
    const peers=familyRows(s,source);
    // A separately named design item is user scope, not a missing example association.
    if(peers.some(r=>r.kind==='DFMEA'&&(r.values.item||r.values.itemId)))return;
    for(const row of s.rows.filter(r=>r.familyId===source.familyId)){
      const old=row.familyId;row.familyId=design.familyId;row.revision=revision;
      event.changes.push({field:row.id+' · Associated item',before:old||'',after:design.values.item+' · '+design.values.itemId});
      if(row.autoCreated&&!userEdited(row)&&(!['PFD','PFMEA','CP'].includes(row.kind)||(software&&!row.values.itemId&&!row.values.function&&!row.values.requirement)))retire(row);
    }
    if(software)for(const row of familyRows(s,design))if(row.kind==='SwFMEA'&&row.id!==source.id&&row.autoCreated&&!row.values.item&&!row.values.failureMode&&!userEdited(row))retire(row);
  };
  const manifold=byId('DF-002');
  if(manifold?.values.itemId==='TM-220')for(const id of ['PFD-010','PFD-020','PFD-030']){
    const pfd=byId(id),seed=original.get(id);
    if(pfd&&seed&&pfd.values.function===seed.values.function)merge(pfd,manifold);
  }
  const firmware=byId('DF-004'),software=byId('SW-001');
  if(firmware?.values.itemId==='TM-240'&&software?.values.itemId==='SW-240.1')merge(software,firmware,true);

  // Rebuild shared groups after association repairs, before applying field edits.
  reconcile(s,event);
  const initialOperations=new Map(s.rows.filter(r=>r.kind==='DFMEA'&&!r.retired).map(d=>[d.id,familyRows(s,d).filter(r=>r.kind==='PFD')]));
  const canFill=(row:Row,key:string,defaults:string[]=[])=>!userEdited(row,key)&&(!row.values[key]||row.inheritedFields?.includes(key)||defaults.includes(row.values[key]));
  const fill=(row:Row,key:string,value:string,defaults:string[]=[])=>{
    if(!canFill(row,key,defaults))return;
    // A shared edit must also respect edits made through a different analysis.
    const peers=(s.sharedFields||[]).filter(g=>g.cells.some(c=>c.rowId===row.id&&c.field===key)).flatMap(g=>g.cells);
    if(peers.some(c=>userEdited(s.rows.find(r=>r.id===c.rowId)!,c.field)))return;
    writeConnectedField(s,row,key,value,event);
  };
  const completed:{pfd:Row;design:Row;profile:typeof processExamples[number]}[]=[];
  for(const profile of processExamples){
    const design=byId(profile.design),seed=original.get(profile.design);
    if(!design||!seed||design.values.itemId!==seed.values.itemId)continue;
    let pfd=profile.pfd?byId(profile.pfd):profile.additional?undefined:initialOperations.get(design.id)?.find(r=>!r.values.itemId||r.values.itemId===profile.operation);
    if(profile.additional){
      pfd=familyRows(s,design).find(r=>r.kind==='PFD'&&r.values.itemId===profile.operation);
      if(!pfd){pfd=makeRow(nextRowId(s,'PFD'),'PFD');pfd.familyId=design.familyId;pfd.autoCreated=true;pfd.revision=revision;s.rows.push(pfd);}
    }
    if(!pfd||pfd.familyId!==design.familyId)continue;
    // Preserve an independently scoped operation rather than repurposing it.
    if(pfd.values.itemId&&pfd.values.itemId!==profile.operation)continue;
    fill(pfd,'itemId',profile.operation);
    fill(pfd,'function',profile.description);
    fill(pfd,'requirement',profile.requirement||pfd.values.requirement||design.values.requirement,[design.values.requirement]);
    fill(pfd,'processInputs',profile.inputs);
    fill(pfd,'specialProcess',profile.characteristic);
    fill(pfd,'owner',design.values.owner);
    pfd.evidenceIds=[...new Set([...pfd.evidenceIds,...design.evidenceIds])];
    completed.push({pfd,design,profile});
  }
  reconcile(s,event);
  for(const {pfd,design,profile}of completed){
    const processRows=activeRows(s).filter(r=>r.requirementSource===pfd.id);
    for(const row of processRows){
      row.evidenceIds=[...new Set([...row.evidenceIds,...design.evidenceIds])];
      if(row.kind==='PFMEA'){
        fill(row,'failureMode',profile.failure,[design.values.cause]);
        fill(row,'processEffect','Item held for rework or rejection; release to the next operation blocked');
        fill(row,'cause',profile.cause,[design.values.maintenance,pfd.values.processInputs,[design.values.maintenance,pfd.values.processInputs].filter(Boolean).join('\n')]);
        fill(row,'specialProcess',profile.characteristic);
        fill(row,'prevention',profile.prevention);
        fill(row,'discoveryControls',profile.discovery);
        fill(row,'compensation','Release interlock holds nonconforming items for disposition');
        fill(row,'action',profile.reaction);
        fill(row,'owner',design.values.owner);
        fill(row,'status','Open');
      }
    }
  }
  reconcile(s,event);
  for(const {pfd,design,profile}of completed){
    for(const row of activeRows(s).filter(r=>r.requirementSource===pfd.id&&r.kind==='CP')){
      fill(row,'equipment',profile.equipment,[pfd.values.function]);
      fill(row,'processCharacteristic',profile.characteristic,[pfd.values.processInputs]);
      fill(row,'specification',row.values.productCharacteristic||pfd.values.requirement);
      fill(row,'measurement',profile.discovery);
      fill(row,'controlMethod',profile.prevention);
      fill(row,'sampleSize','Each unit');
      fill(row,'frequency','Every unit at this operation; recheck after rework');
      fill(row,'reactionPlan',profile.reaction);
      fill(row,'owner',design.values.owner);
    }
  }
  reconcile(s,event);
  event.changes.push({field:'Example scope',before:'Incomplete operation placeholders',after:'Fictional process planning examples; inspection plans and acceptance criteria require project validation. Existing edited values retained.'});
  s.exampleVersion=1;s.revision=revision;s.events.push(event);return s;
}
