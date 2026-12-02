import test from 'node:test';
import assert from 'node:assert/strict';
import { applyCommand, CommandError } from '../../packages/fmea-domain/commands';
import { upgradeWorkspace, familyRows, sharedWith, activeRows } from '../../packages/fmea-domain/auto-sync';
import { seedWorkspace } from '../../packages/fmea-domain/seed';
import { kinds, type Workspace, type Row, type Kind } from '../../packages/fmea-domain/schema';
import { appendSnapshot, readSnapshot } from '../../packages/fmea-domain/xit-store';
import { openStore } from '../../packages/fmea-domain/xit-store';
import { WriteHashMap, Bytes } from 'xitdb';

function addEntry(kind:Kind='DFMEA'){
  const before=upgradeWorkspace(seedWorkspace());
  const state=applyCommand(before,{id:'new-entry',type:'add',kind},'one','One');
  const origin=state.rows.find(r=>r.id===state.events.at(-1)!.rowId)!;
  return {state,origin};
}
function edit(s:Workspace,row:Row,field:string,value:string,id:string){return applyCommand(s,{id,type:'edit',edits:[{rowId:row.id,field,value,expectedVersion:row.fieldVersions[field]||0}]},'one','One');}
const counterpart=(s:Workspace,origin:Row,kind:Kind)=>familyRows(s,origin).find(r=>r.kind===kind)!;

test('adding from any analysis creates exactly one counterpart in all six views',()=>{
  for(const kind of kinds){const {state,origin}=addEntry(kind),family=familyRows(state,origin);assert.equal(family.length,6,kind);assert.deepEqual(new Set(family.map(r=>r.kind)),new Set(kinds));assert.equal(origin.kind,kind);}
});
test('shared effects and product characteristics synchronize from either view',()=>{
  const entry=addEntry(),origin=entry.origin;let state=entry.state;
  state=edit(state,origin,'endEffect','System shuts down','effect');
  const pf=counterpart(state,origin,'PFMEA'),sup=counterpart(state,origin,'SupFMEA');
  assert.equal(pf.values.endEffect,'System shuts down');assert.equal(sup.values.endEffect,'System shuts down');
  state=edit(state,pf,'endEffect','Operation is interrupted','reverse');
  assert.equal(counterpart(state,origin,'DFMEA').values.endEffect,'Operation is interrupted');
  state=edit(state,counterpart(state,origin,'DFMEA'),'specialProduct','Seal depth','characteristic');
  assert.equal(counterpart(state,origin,'PFD').values.specialProduct,'Seal depth');assert.equal(counterpart(state,origin,'CP').values.classification,'Seal depth');
  state=edit(state,counterpart(state,origin,'CP'),'classification','Seal width','cp-edit');
  assert.equal(counterpart(state,origin,'DFMEA').values.specialProduct,'Seal width');
});
test('editing the same shared value from different analyses detects a stale write',()=>{
  const {state,origin}=addEntry(),pf=counterpart(state,origin,'PFMEA');
  const next=edit(state,origin,'endEffect','Updated effect','first');
  assert.throws(()=>edit(next,pf,'endEffect','Stale competing effect','second'),(e:unknown)=>e instanceof CommandError&&e.status===409);
});
test('engineering inputs follow upstream changes until separately assessed',()=>{
  const entry=addEntry(),origin=entry.origin;let state=entry.state;state=edit(state,origin,'cause','Seal compression insufficient','cause');
  let pf=counterpart(state,origin,'PFMEA');assert.equal(pf.values.failureMode,'Seal compression insufficient');
  state=edit(state,pf,'failureMode','Seal groove machined too deep','assessment');
  state=edit(state,counterpart(state,origin,'DFMEA'),'cause','Compression below design range','upstream');
  pf=counterpart(state,origin,'PFMEA');assert.equal(pf.values.failureMode,'Seal groove machined too deep');
  assert.equal(state.links.find(l=>l.automatic&&l.sourceId===origin.id&&l.targetId===pf.id)!.snapshot.cause,'Compression below design range');
  assert.equal(pf.values.severity,'');
});
test('multiple process requirements create related rows automatically with stable identities',()=>{
  const entry=addEntry('PFD'),origin=entry.origin;let state=entry.state;state=edit(state,origin,'requirement','Depth 2 mm\nRoughness 0.8 µm','requirements');
  let pf=familyRows(state,origin).filter(r=>r.kind==='PFMEA');let cp=familyRows(state,origin).filter(r=>r.kind==='CP');
  assert.equal(pf.length,2);assert.equal(cp.length,2);assert.deepEqual(pf.map(r=>r.values.requirement),['Depth 2 mm','Roughness 0.8 µm']);
  const firstIds=pf.map(r=>r.id);
  state=edit(state,counterpart(state,origin,'PFD'),'itemId','020','operation');
  pf=familyRows(state,origin).filter(r=>r.kind==='PFMEA');assert.deepEqual(pf.map(r=>r.id),firstIds);assert(pf.every(r=>r.values.itemId==='020'));
  cp=familyRows(state,origin).filter(r=>r.kind==='CP');state=edit(state,cp[1],'productCharacteristic','Roughness 0.4 µm','reverse-part');
  assert.equal(counterpart(state,origin,'PFD').values.requirement,'Depth 2 mm\nRoughness 0.4 µm');
  assert.equal(familyRows(state,origin).filter(r=>r.kind==='PFMEA')[1].values.requirement,'Roughness 0.4 µm');
});
test('removing a requirement retires its branch without erasing historical assessment',()=>{
  const entry=addEntry('PFD'),origin=entry.origin;let state=entry.state;state=edit(state,origin,'requirement','A\nB','req');
  const pf=familyRows(state,origin).filter(r=>r.kind==='PFMEA')[1];state=edit(state,pf,'failureMode','Assessed B failure','assess');
  const bytes=appendSnapshot(undefined,state);
  const next=edit(state,counterpart(state,origin,'PFD'),'requirement','A','remove');
  assert.equal(familyRows(next,origin).filter(r=>r.kind==='PFMEA').length,1);
  assert.equal(next.rows.find(r=>r.id===pf.id)!.values.failureMode,'Assessed B failure');
  assert.equal(readSnapshot(bytes).rows.find(r=>r.id===pf.id)!.retired,false);
});
test('migration preserves existing populated values and previous immutable snapshots',()=>{
  const before=seedWorkspace();before.rows.find(r=>r.id==='SUP-001')!.values.endEffect='An independently assessed effect';
  const bytes=appendSnapshot(undefined,before),next=upgradeWorkspace(before);
  for(const row of before.rows){const after=next.rows.find(r=>r.id===row.id)!;for(const [key,value]of Object.entries(row.values))if(value)assert.equal(after.values[key],value,row.id+':'+key);}
  assert(next.rows.find(r=>r.id==='SUP-001')!.unsharedFields?.includes('endEffect'));
  const updated=appendSnapshot(bytes,next,before);assert.deepEqual(readSnapshot(updated,0),before);assert.equal(upgradeWorkspace(next),next);
  assert.equal(new Set(next.rows.map(r=>r.id)).size,next.rows.length);
});
test('unrelated engineering edits do not duplicate automatically generated rows',()=>{
  const entry=addEntry(),origin=entry.origin;let state=entry.state;const ids=activeRows(state).map(r=>r.id);
  for(let i=0;i<4;i++)state=edit(state,counterpart(state,origin,'PFMEA'),'owner','Owner '+i,'owner-'+i);
  assert.deepEqual(activeRows(state).map(r=>r.id),ids);
  assert(sharedWith(state,origin.id,'endEffect').length>=3);
});
test('conflicting edits to aliases of one shared field are rejected atomically',()=>{
  const {state,origin}=addEntry(),pf=counterpart(state,origin,'PFMEA'),copy=structuredClone(state);
  assert.throws(()=>applyCommand(state,{id:'overlap',type:'edit',edits:[{rowId:origin.id,field:'endEffect',value:'A',expectedVersion:0},{rowId:pf.id,field:'endEffect',value:'B',expectedVersion:0}]},'one','One'),CommandError);
  assert.deepEqual(state,copy);
});

test('retained local differences can rejoin shared values without rewriting history',()=>{
  const seed=seedWorkspace();seed.rows.find(r=>r.id==='SUP-001')!.values.endEffect='Separate existing effect';
  const s=upgradeWorkspace(seed),target=s.rows.find(r=>r.id==='SUP-001')!;
  const next=applyCommand(s,{id:'join',type:'joinShared',rowId:target.id,sourceId:'DF-001',field:'endEffect',expectedRevision:s.revision},'one','One');
  assert.equal(target.values.endEffect,'Separate existing effect');
  assert.equal(next.rows.find(r=>r.id===target.id)!.values.endEffect,next.rows.find(r=>r.id==='DF-001')!.values.endEffect);
  assert(sharedWith(next,target.id,'endEffect').length>=3);
});

test('legacy xitdb roots remain readable after append-only storage migration',()=>{
  const before=seedWorkspace(),{core,history}=openStore();
  history.appendContext(history.getSlot(-1),cursor=>{
    const root=new WriteHashMap(cursor),rows=new WriteHashMap(root.putCursor('rows'));
    before.rows.forEach(row=>rows.put(row.id,new Bytes(JSON.stringify(row))));
    const {rows:_rows,...meta}=before;root.put('meta',new Bytes(JSON.stringify({...meta,ids:before.rows.map(r=>r.id)})));
  });
  const oldBytes=core.memory.toByteArray(),next=upgradeWorkspace(before),bytes=appendSnapshot(oldBytes,next,before);
  assert.deepEqual(readSnapshot(bytes,0),before);assert.deepEqual(readSnapshot(bytes,1),next);
  const updated=edit(next,next.rows[0],'endEffect','New common effect','storage-edit');
  const updatedBytes=appendSnapshot(bytes,updated,next);
  assert(updatedBytes.length-bytes.length<100_000,'Unchanged linked records must be shared across revisions');
  assert.deepEqual(readSnapshot(updatedBytes,1),next);assert.deepEqual(readSnapshot(updatedBytes,2),updated);
});
