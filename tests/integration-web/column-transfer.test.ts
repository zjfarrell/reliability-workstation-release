import test from 'node:test';
import assert from 'node:assert/strict';
import { applyCommand, CommandError, type Command } from '../../packages/fmea-domain/commands';
import { mappingFor, isStale } from '../../packages/fmea-domain/schema';
import { mappingId } from '../../packages/fmea-domain/column-transfer';
import { seedWorkspace } from '../../packages/fmea-domain/seed';
import { appendSnapshot, readSnapshot } from '../../packages/fmea-domain/xit-store';

function transfer():Command {
  const s=seedWorkspace();
  return {id:'bulk',type:'transferColumns',sourceKind:'DFMEA',targetKind:'PFMEA',expectedRevision:0,
    columns:mappingFor('DFMEA','PFMEA').filter(m=>m.from==='endEffect'||m.from==='severity').map(mappingId),
    entries:s.rows.filter(r=>r.kind==='DFMEA').map(r=>({sourceId:r.id,sourceRevision:0,values:{}})),
    rationale:'Carry the complete design end-effect column forward; process scope and ratings remain for assessment.'};
}

test('an entire column transfers across all source rows in one immutable revision',()=>{
  const s=seedWorkspace();const bytes=appendSnapshot(undefined,s);const cmd=transfer();
  const next=applyCommand(s,cmd,'owner','Engineer');
  const sources=s.rows.filter(r=>r.kind==='DFMEA');const targets=next.rows.slice(s.rows.length);
  assert.equal(targets.length,sources.length);assert.equal(next.revision,1);assert.equal(next.events.length,1);
  sources.forEach((source,i)=>{
    assert.deepEqual(next.rows.find(r=>r.id===source.id),source);
    assert.equal(targets[i].values.endEffect,source.values.endEffect);
    assert.equal(targets[i].values.severity,'');
    assert.equal(targets[i].values.failureMode,'');
  });
  assert.equal(new Set(next.links.slice(s.links.length).map(l=>l.transferId)).size,1);
  assert.deepEqual(readSnapshot(appendSnapshot(bytes,next,s),0),s);
  assert.equal(applyCommand(next,cmd,'owner','Engineer'),next);
});

test('column transfer aligns to existing rows and preserves unrelated receiving data',()=>{
  const s=seedWorkspace(),source=s.rows.find(r=>r.id==='DF-002')!,target=s.rows.find(r=>r.id==='PF-001')!;
  source.values.endEffect='Updated design product effect';
  const cmd=transfer();cmd.entries=[{sourceId:source.id,sourceRevision:0,targetId:target.id,targetRevision:0,values:{endEffect:'Client copy override'}}];
  const next=applyCommand(s,cmd,'owner','Engineer'),updated=next.rows.find(r=>r.id===target.id)!;
  assert.equal(next.rows.length,s.rows.length);assert.equal(updated.values.endEffect,source.values.endEffect);
  for(const key of Object.keys(target.values).filter(k=>k!=='endEffect'))assert.equal(updated.values[key],target.values[key]);
  assert.equal(updated.fieldVersions.endEffect,1);
});

test('unselected columns cannot be modified and a failed batch is atomic',()=>{
  const s=seedWorkspace(),copy=structuredClone(s),cmd=transfer();
  cmd.entries![1].values={severity:'5'};
  assert.throws(()=>applyCommand(s,cmd,'owner','Engineer'),CommandError);
  assert.deepEqual(s,copy);
  cmd.entries![1].values={};cmd.columns!.push('owner:owner:copy');
  assert.throws(()=>applyCommand(s,cmd,'owner','Engineer'),CommandError);
});

test('a changed workspace or stale receiving row rejects the whole column preview',()=>{
  const s=seedWorkspace();const updated=applyCommand(s,{id:'edit',type:'edit',edits:[{rowId:'PF-001',field:'owner',value:'Another editor',expectedVersion:0}]},'other','Other');
  assert.throws(()=>applyCommand(updated,transfer(),'owner','Engineer'),(e:unknown)=>e instanceof CommandError&&e.status===409);
  const cmd=transfer();cmd.entries![1].targetId='PF-001';cmd.entries![1].targetRevision=99;
  assert.throws(()=>applyCommand(s,cmd,'owner','Engineer'),(e:unknown)=>e instanceof CommandError&&e.status===409);
  assert.equal(s.revision,0);
});

test('process-flow requirements populate separate PFMEA and control-plan rows',()=>{
  for(const kind of ['PFMEA','CP'] as const) {
    const s=seedWorkspace();const source=s.rows.find(r=>r.id==='PFD-010')!;
    source.values.requirement='Groove depth 2.40 ± 0.03 mm\nSurface roughness Ra ≤ 0.8 µm';
    const cmd:Command={id:'requirements',type:'transferColumns',sourceKind:'PFD',targetKind:kind,expectedRevision:0,
      columns:mappingFor('PFD',kind).filter(m=>['itemId','function','requirement'].includes(m.from)&&m.mode==='copy').map(mappingId),
      entries:[0,1].map(i=>({sourceId:source.id,sourceRevision:0,requirementIndex:i,values:{}})),rationale:'Separate the two requirements at the same operation.'};
    const next=applyCommand(s,cmd,'owner','Engineer'),newRows=next.rows.slice(s.rows.length);
    assert.equal(newRows.length,2);
    assert.equal(newRows[0].values.itemId,'010');assert.equal(newRows[1].values.itemId,'010');
    const key=kind==='PFMEA'?'requirement':'productCharacteristic';
    assert.equal(newRows[0].values[key],'Groove depth 2.40 ± 0.03 mm');assert.equal(newRows[1].values[key],'Surface roughness Ra ≤ 0.8 µm');
    delete cmd.entries![0].requirementIndex;
    assert.throws(()=>applyCommand(s,cmd,'owner','Engineer'),CommandError);
    assert.throws(()=>applyCommand(s,{id:'single',type:'handoff',sourceId:source.id,sourceRevision:0,targetKind:kind,rationale:'A single entry must not collapse two requirements.'},'owner','Engineer'),CommandError);
  }
});

test('distinct requirement paths cannot overwrite the same receiving row in a batch',()=>{
  const s=seedWorkspace(),cmd=transfer();
  cmd.entries=cmd.entries!.slice(0,2).map(e=>({...e,targetId:'PF-001',targetRevision:0}));
  assert.throws(()=>applyCommand(s,cmd,'owner','Engineer'),CommandError);
  assert.equal(s.rows.length,18);
});

test('PFMEA discovery controls feed both control-plan columns while preserving engineering translations',()=>{
  const s=seedWorkspace(),source=s.rows.find(r=>r.id==='PF-001')!;
  const cmd:Command={id:'controls',type:'transferColumns',sourceKind:'PFMEA',targetKind:'CP',expectedRevision:0,
    columns:mappingFor('PFMEA','CP').filter(m=>m.from==='discoveryControls').map(mappingId),
    entries:[{sourceId:source.id,sourceRevision:0,values:{measurement:'Calibrated pressure-decay tester'}}],rationale:'Carry discovery controls into measurement and the control method, then validate the plan.'};
  const next=applyCommand(s,cmd,'owner','Engineer'),target=next.rows.at(-1)!;
  assert.equal(target.values.measurement,'Calibrated pressure-decay tester');
  assert.equal(target.values.controlMethod,source.values.discoveryControls);
  assert.equal(next.links.at(-1)!.reviewPending,true);
});

test('column links watch the selected source columns and allow an explicit blank replacement',()=>{
  const s=seedWorkspace(),cmd=transfer();s.rows[0].values.endEffect='';
  cmd.columns=cmd.columns!.filter(id=>id.startsWith('endEffect:'));
  cmd.entries=[{sourceId:'DF-001',sourceRevision:0,targetId:'PF-001',targetRevision:0,values:{}}];
  let next=applyCommand(s,cmd,'owner','Engineer');
  assert.equal(next.rows.find(r=>r.id==='PF-001')!.values.endEffect,'');
  next=applyCommand(next,{id:'unrelated',type:'edit',edits:[{rowId:'DF-001',field:'cause',value:'Changed cause',expectedVersion:0}]},'owner','Engineer');
  assert.equal(isStale(next.links.at(-1)!,next.rows),false);
  next=applyCommand(next,{id:'related',type:'edit',edits:[{rowId:'DF-001',field:'endEffect',value:'New effect',expectedVersion:0}]},'owner','Engineer');
  assert.equal(isStale(next.links.at(-1)!,next.rows),true);
});
