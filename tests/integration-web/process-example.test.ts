import test from 'node:test';
import assert from 'node:assert/strict';
import { seedWorkspace } from '../../packages/fmea-domain/seed';
import { completeProcessExample } from '../../packages/fmea-domain/example-upgrade';
import { upgradeWorkspace, activeRows, familyRows, associatedDesign, operationFor, counterpartFor } from '../../packages/fmea-domain/auto-sync';
import { applyCommand } from '../../packages/fmea-domain/commands';
import { appendSnapshot, readSnapshot } from '../../packages/fmea-domain/xit-store';
import type { Workspace, Row } from '../../packages/fmea-domain/schema';
const setup=()=>upgradeWorkspace(seedWorkspace());
const row=(s:Workspace,id:string)=>s.rows.find(r=>r.id===id)!;
const edit=(s:Workspace,r:Row,field:string,value:string,id:string)=>applyCommand(s,{type:'edit',id,edits:[{rowId:r.id,field,value,expectedVersion:r.fieldVersions[field]||0}]},'user','User');

test('sample operations have named items and matching PFD/PFMEA/control-plan scope',()=>{
  const s=completeProcessExample(setup());
  const pfds=activeRows(s).filter(r=>r.kind==='PFD');
  assert.equal(pfds.length,15);
  assert.equal(new Set(pfds.map(r=>r.values.itemId)).size,pfds.length);
  for(const pfd of pfds){
    assert(associatedDesign(s,pfd)?.values.item,pfd.id);assert(pfd.values.function,pfd.id);assert(pfd.values.requirement,pfd.id);
    for(const kind of ['PFMEA','CP'] as const){
      const target=counterpartFor(s,pfd,kind)!;assert(target,pfd.id+kind);
      assert.equal(target.values.itemId,pfd.values.itemId);assert.equal(target.values.function,pfd.values.function);
      assert.equal(associatedDesign(s,target)?.id,associatedDesign(s,pfd)?.id);
      assert.equal(target.values[kind==='PFMEA'?'requirement':'productCharacteristic'],pfd.values.requirement);
      assert.equal(operationFor(s,target)?.id,pfd.id);
    }
  }
  assert.equal(associatedDesign(s,row(s,'PFD-010'))?.id,'DF-002');
  assert.equal(associatedDesign(s,row(s,'SW-001'))?.id,'DF-004');
});
test('temperature sensor has separate calibration and verification operations, preserving PF-003',()=>{
  const s=completeProcessExample(setup()),sensor=row(s,'DF-003');
  const operations=familyRows(s,sensor).filter(r=>r.kind==='PFD').sort((a,b)=>a.values.itemId.localeCompare(b.values.itemId));
  assert.deepEqual(operations.map(r=>r.values.itemId),['050','060']);
  assert.match(operations[0].values.requirement,/slope and offset.*read-back/);
  assert.equal(operations[1].values.requirement,'Accuracy ± 1 °C from 10–90 °C');
  assert.equal(counterpartFor(s,operations[1],'PFMEA')?.id,'PF-003');
  assert.match(row(s,'PF-003').values.failureMode,/accuracy accepted/);
  assert.match(row(s,'PF-003').values.discoveryControls,/10, 50 and 90/);
  assert.match(counterpartFor(s,operations[0],'CP')!.values.measurement,/Read back slope and offset/);
  assert.match(counterpartFor(s,operations[1],'CP')!.values.reactionPlan,/050 and 060/);
});
test('operation edits and navigation stay on the selected process branch',()=>{
  let s=completeProcessExample(setup());
  const calibration=familyRows(s,row(s,'DF-003')).find(r=>r.kind==='PFD'&&r.values.itemId==='050')!;
  const pf=counterpartFor(s,calibration,'PFMEA')!,cp=counterpartFor(s,calibration,'CP')!;
  assert.equal(counterpartFor(s,pf,'PFD')?.id,calibration.id);
  assert.equal(counterpartFor(s,pf,'CP')?.id,cp.id);
  s=edit(s,calibration,'function','Updated calibration procedure','calibration-change');
  assert.equal(row(s,pf.id).values.function,'Updated calibration procedure');
  assert.equal(row(s,cp.id).values.function,'Updated calibration procedure');
  assert.match(row(s,'PF-003').values.function,/Independently verify/);
  const ids=activeRows(s).map(r=>r.id);s=edit(s,row(s,'PF-003'),'owner','New owner','unrelated');assert.deepEqual(activeRows(s).map(r=>r.id),ids);
});
test('example completion preserves explicit assessments and deliberately cleared cells',()=>{
  let before=setup();const pf=row(before,'PF-003');
  before=edit(before,pf,'failureMode','User-defined failure analysis','custom');
  before=edit(before,row(before,'PF-003'),'cause','','clear');
  before=edit(before,row(before,'PF-003'),'function','User-scoped verification procedure','function');
  const after=completeProcessExample(before);
  assert.equal(row(after,'PF-003').values.failureMode,'User-defined failure analysis');
  assert.equal(row(after,'PF-003').values.cause,'');
  assert.equal(row(after,'PF-003').values.function,'User-scoped verification procedure');
  assert.equal(operationFor(after,row(after,'PF-003'))?.values.function,'User-scoped verification procedure');
});
test('example completion is append-only, idempotent and fits the prototype storage limit',()=>{
  const seed=seedWorkspace(),before=upgradeWorkspace(seed),copy=structuredClone(before),after=completeProcessExample(before);
  assert.deepEqual(before,copy);assert.equal(completeProcessExample(after),after);
  let bytes=appendSnapshot(undefined,seed);bytes=appendSnapshot(bytes,before,seed);bytes=appendSnapshot(bytes,after,before);
  assert(bytes.length<1_400_000);assert.deepEqual(readSnapshot(bytes,1),before);assert.deepEqual(readSnapshot(bytes,2),after);
  assert.equal(activeRows(after).filter(r=>r.kind==='DFMEA').length,12);
  assert(after.rows.some(r=>r.retired));
});
test('independently named design items are not absorbed into the sample manifold',()=>{
  let before=setup();const orphan=familyRows(before,row(before,'PFD-010')).find(r=>r.kind==='DFMEA')!;
  before=edit(before,orphan,'item','Custom machined component','named');
  const after=completeProcessExample(before);
  assert.equal(associatedDesign(after,row(after,'PFD-010'))?.values.item,'Custom machined component');
  assert.equal(row(after,orphan.id).retired,undefined);
});
