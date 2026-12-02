import test from 'node:test';
import assert from 'node:assert/strict';
import { seedWorkspace } from '../../packages/fmea-domain/seed';
import { completeProcessExample } from '../../packages/fmea-domain/example-upgrade';
import { completeSoftwareExample } from '../../packages/fmea-domain/software-upgrade';
import { upgradeWorkspace, activeRows, familyRows, associatedDesign } from '../../packages/fmea-domain/auto-sync';
import { applyCommand } from '../../packages/fmea-domain/commands';
import { appendSnapshot, readSnapshot } from '../../packages/fmea-domain/xit-store';
import { criticality, softwareOccurrence, type Workspace, type Row } from '../../packages/fmea-domain/schema';
const setup=()=>completeProcessExample(upgradeWorkspace(seedWorkspace()));
const row=(s:Workspace,id:string)=>s.rows.find(r=>r.id===id)!;
const edit=(s:Workspace,r:Row,field:string,value:string,id:string)=>applyCommand(s,{type:'edit',id,edits:[{rowId:r.id,field,value,expectedVersion:r.fieldVersions[field]||0}]},'user','User');

test('software examples have distinct allocations, complete failure paths and honest scope reviews',()=>{
  const s=completeSoftwareExample(setup()),sw=activeRows(s).filter(r=>r.kind==='SwFMEA');
  const allocated=sw.filter(r=>r.values.allocation==='Allocated'),reviews=sw.filter(r=>r.values.allocation==='Needs allocation review');
  assert.equal(allocated.length,8);assert.equal(reviews.length,7);assert.equal(sw.length,15);
  for(const r of allocated){
    assert(associatedDesign(s,r)?.values.itemId,r.id);
    for(const key of ['item','itemId','function','requirement','operatingMode','allocationBasis','failureMode','cause','localEffect','nextEffect','endEffect','prevention','discoveryControls','failureDetection','compensation','reevaluatedEffect','faultIsolation','action','owner','ratingBasis'])assert(r.values[key],r.id+' '+key);
    assert.equal(criticality(r),'Unrated');assert.equal(r.values.occurrenceMapping,'');assert(softwareOccurrence(r)!>0);
  }
  for(const r of reviews){assert.equal(r.values.failureMode,'');assert(r.values.allocationBasis);assert(r.inheritedFields?.includes('requirement'));}
});
test('temperature software uses calibration and verification operations without changing process requirements',()=>{
  const before=setup(),s=completeSoftwareExample(before),sensor=row(s,'DF-003');
  const sw=familyRows(s,sensor).filter(r=>r.kind==='SwFMEA');assert.equal(sw.length,2);
  assert.match(sw.find(r=>r.values.itemId==='SW-230.1')!.values.requirement,/050.*060.*± 1 °C/);
  assert.match(sw.find(r=>r.values.itemId==='SW-230.2')!.values.requirement,/integrity.*identity.*050/);
  assert.deepEqual(s.rows.filter(r=>['DFMEA','PFD','PFMEA','CP'].includes(r.kind)),before.rows.filter(r=>['DFMEA','PFD','PFMEA','CP'].includes(r.kind)));
});
test('completion preserves edited cells, intentional blanks and the existing timing assessment',()=>{
  let before=setup();const sensor=familyRows(before,row(before,'DF-003')).find(r=>r.kind==='SwFMEA')!;
  before=edit(before,sensor,'requirement','User conversion requirement','custom');
  before=edit(before,row(before,'SW-001'),'failureDetection','Temporary diagnostic','set');
  before=edit(before,row(before,'SW-001'),'failureDetection','','clear');
  const after=completeSoftwareExample(before);
  assert.equal(row(after,sensor.id).values.requirement,'User conversion requirement');
  assert.equal(row(after,'SW-001').values.failureDetection,'');
  for(const [key,value]of Object.entries(row(before,'SW-001').values))if(value)assert.equal(row(after,'SW-001').values[key],value,key);
});
test('software assessments remain independent and new design inputs stay visible through their link',()=>{
  let s=completeSoftwareExample(setup());const sw=familyRows(s,row(s,'DF-003')).find(r=>r.values.itemId==='SW-230.1')!,requirement=sw.values.requirement;
  s=edit(s,row(s,'DF-003'),'requirement','Revised sensor accuracy','new-input');
  assert.equal(row(s,sw.id).values.requirement,requirement);
  assert.equal(associatedDesign(s,row(s,sw.id))?.values.requirement,'Revised sensor accuracy');
  const manifold=familyRows(s,row(s,'DF-002')).find(r=>r.kind==='SwFMEA')!;
  s=edit(s,row(s,'DF-002'),'requirement','Revised manifold leakage','review-input');
  assert.equal(row(s,manifold.id).values.requirement,'Revised manifold leakage');
  assert.equal(activeRows(s).filter(r=>r.kind==='SwFMEA').length,15);
});
test('software example is idempotent, append-only and remains within prototype storage capacity',()=>{
  const seed=seedWorkspace(),linked=upgradeWorkspace(seed),before=completeProcessExample(linked),copy=structuredClone(before),after=completeSoftwareExample(before);
  assert.deepEqual(before,copy);assert.equal(completeSoftwareExample(after),after);
  let bytes=appendSnapshot(undefined,seed);bytes=appendSnapshot(bytes,linked,seed);bytes=appendSnapshot(bytes,before,linked);bytes=appendSnapshot(bytes,after,before);
  assert(bytes.length<1_400_000,`${bytes.length} bytes`);assert.deepEqual(readSnapshot(bytes,2),before);assert.deepEqual(readSnapshot(bytes,3),after);
});
test('a repurposed design item and custom software row are not assigned sample scope',()=>{
  let before=setup();const custom=familyRows(before,row(before,'DF-002')).find(r=>r.kind==='SwFMEA')!;
  before=edit(before,custom,'item','Custom leak monitor','custom-item');
  before=edit(before,row(before,'DF-003'),'itemId','CUSTOM-SENSOR','custom-design');
  const after=completeSoftwareExample(before);
  assert.equal(row(after,custom.id).values.allocation||'','');
  assert.equal(familyRows(after,row(after,'DF-003')).filter(r=>r.kind==='SwFMEA').length,1);
});
