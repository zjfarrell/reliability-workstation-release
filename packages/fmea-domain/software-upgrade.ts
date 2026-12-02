import { type Workspace, type Row, type Event, fields } from './schema';
import { activeRows, familyRows, nextRowId, reconcile, writeConnectedField } from './auto-sync';
import { makeRow, seedWorkspace } from './seed';
import { softwareExamples, allocationReviews } from './software-examples';

/** Add the software example in one immutable revision without replacing user assessments. */
export function completeSoftwareExample(input:Workspace):Workspace {
  if(input.softwareExampleVersion===1)return input;
  const s=structuredClone(input),revision=s.revision+1;
  const event:Event={id:'EV-'+revision,revision,author:'Workstation',principal:'system',at:new Date().toISOString(),description:'Completed sample software allocations, failure paths and controls',commandId:'software-example-v1',changes:[]};
  const originals=new Map(seedWorkspace().rows.map(r=>[r.id,r]));
  const edited=(row:Row,key?:string)=>s.events.some(e=>e.principal!=='system'&&/^Updated |^Reconnected /.test(e.description)&&e.changes.some(c=>{
    const label=key?fields[row.kind].find(f=>f.key===key)?.label:undefined;
    return key?c.field===row.id+' · '+label||(e.rowId===row.id&&c.field===label):c.field.startsWith(row.id+' · ')||e.rowId===row.id;
  }));
  const fill=(row:Row,key:string,value:string)=>{
    if(edited(row,key)||row.values[key]&&!row.inheritedFields?.includes(key))return;
    writeConnectedField(s,row,key,value,event);
  };
  const designFor=(id:string)=>activeRows(s).find(r=>r.id===id&&r.values.itemId===originals.get(id)?.values.itemId);
  for(const profile of softwareExamples){
    const design=designFor(profile.design);if(!design)continue;
    const peers=familyRows(s,design).filter(r=>r.kind==='SwFMEA');
    let row=peers.find(r=>r.values.itemId===profile.values.itemId);
    if(!row&&!profile.additional)row=peers.find(r=>r.autoCreated&&!r.values.item&&!r.values.failureMode);
    if(!row&&profile.additional){
      row=makeRow(nextRowId(s,'SwFMEA'),'SwFMEA');row.familyId=design.familyId;row.autoCreated=true;row.revision=revision;s.rows.push(row);
      event.changes.push({field:row.id+' · Software allocation',before:'',after:profile.values.itemId+' · '+design.values.itemId});
    }
    if(!row)continue;
    for(const [key,value]of Object.entries(profile.values))fill(row,key,value);
    fill(row,'allocation','Allocated');
    fill(row,'existence','3');fill(row,'manifestation','5');fill(row,'preventionValue','3');fill(row,'detectionValue','1');
    fill(row,'ratingBasis',row.id==='SW-001'
      ?'Fictional existing scores retained: existence 3, manifestation 3, prevention 3, detection 1 and severity 3 require team review. In particular, confirm the independent conditions supporting manifestation 3 and the fallback timing. Raw C.2 result is not an approved occurrence rank.'
      :'Fictional assessment: existence 3 means the suspected defect needs testing; manifestation 5 means the described trigger can occur in service; prevention 3 assumes the single independent guard described here; detection 1 assumes the planned targeted tests will expose the defect. Severity is provisional with no unverified compensation credit. Confirm control independence, test coverage and project scales; C.2-to-SO mapping remains unapproved.');
    fill(row,'owner','Sam Okafor');fill(row,'status','Open');
    row.evidenceIds=[...new Set([...row.evidenceIds,...design.evidenceIds])];
  }
  for(const [id,basis]of Object.entries(allocationReviews)){
    const design=designFor(id);if(!design)continue;
    for(const row of familyRows(s,design).filter(r=>r.kind==='SwFMEA'&&r.autoCreated&&!r.values.item&&!r.values.failureMode&&!edited(r))){
      // Retain live DFMEA inputs while making their unassessed software scope explicit.
      fill(row,'allocation','Needs allocation review');fill(row,'allocationBasis',basis);
      fill(row,'action','Review the software allocation with system engineering. '+basis);
      fill(row,'owner','Sam Okafor');fill(row,'status','Open');
    }
  }
  reconcile(s,event);
  event.changes.push({field:'Software example scope',before:'Mostly empty software placeholders',after:'Illustrative software allocations and scope reviews. Requirements, controls and ratings need project validation; explicit user edits retained.'});
  s.softwareExampleVersion=1;s.revision=revision;s.events.push(event);return s;
}
