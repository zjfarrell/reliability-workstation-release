import test from 'node:test';
import assert from 'node:assert/strict';
import { seedWorkspace,makeRow } from '../../packages/fmea-domain/seed';
import { applyCommand,CommandError } from '../../packages/fmea-domain/commands';
import { appendSnapshot,readSnapshot } from '../../packages/fmea-domain/xit-store';
import { criticality,mappingFor,isStale,softwareOccurrence } from '../../packages/fmea-domain/schema';

test('xitdb persists independently readable old and new revisions',()=>{
 const first=seedWorkspace();const bytes=appendSnapshot(undefined,first);
 const next=applyCommand(first,{id:'a',type:'edit',edits:[{rowId:'DF-001',field:'cause',value:'Revised engineering cause',expectedVersion:0}]},'user-a','Alice');
 const nextBytes=appendSnapshot(bytes,next,first);
 assert.equal(readSnapshot(nextBytes,0).rows[0].values.cause,first.rows[0].values.cause);
 assert.equal(readSnapshot(nextBytes,1).rows[0].values.cause,'Revised engineering cause');
 assert.equal(readSnapshot(bytes).revision,0);
 assert.equal(readSnapshot(nextBytes).events[0].principal,'user-a');
});
test('independent concurrent fields merge, competing edits are rejected',()=>{
 let s=seedWorkspace();
 s=applyCommand(s,{id:'a',type:'edit',edits:[{rowId:'DF-001',field:'severity',value:'5',expectedVersion:0}]},'u1','A');
 s=applyCommand(s,{id:'b',type:'edit',edits:[{rowId:'DF-001',field:'owner',value:'Bob',expectedVersion:0}]},'u2','B');
 assert.equal(s.rows[0].values.severity,'5');assert.equal(s.rows[0].values.owner,'Bob');
 assert.throws(()=>applyCommand(s,{id:'c',type:'edit',edits:[{rowId:'DF-001',field:'severity',value:'2',expectedVersion:0}]},'u2','B'),(e:unknown)=>e instanceof CommandError&&e.status===409);
});
test('conflict detection survives value changed away and back (ABA)',()=>{
 let s=seedWorkspace();const original=s.rows[0].values.cause;
 s=applyCommand(s,{id:'a',type:'edit',edits:[{rowId:'DF-001',field:'cause',value:'Other',expectedVersion:0}]},'u','A');
 s=applyCommand(s,{id:'b',type:'edit',edits:[{rowId:'DF-001',field:'cause',value:original,expectedVersion:1}]},'u','A');
 assert.throws(()=>applyCommand(s,{id:'c',type:'edit',edits:[{rowId:'DF-001',field:'cause',value:'Stale edit',expectedVersion:0}]},'u','A'),CommandError);
});
test('a failed multi-field edit leaves the input intact',()=>{
 const s=seedWorkspace(),copy=structuredClone(s);
 assert.throws(()=>applyCommand(s,{id:'a',type:'edit',edits:[{rowId:'DF-001',field:'owner',value:'Changed',expectedVersion:0},{rowId:'DF-001',field:'severity',value:'10',expectedVersion:0}]},'u','A'),CommandError);
 assert.deepEqual(s,copy);
});
test('retried commands create exactly one history event',()=>{
 const command={id:'retry',type:'add' as const,kind:'DFMEA' as const};
 const s=applyCommand(seedWorkspace(),command,'u','A');
 assert.equal(applyCommand(s,command,'u','A'),s);
});
test('matrix uses positions, not S×O×D product',()=>{
 const r=makeRow('x','DFMEA',{severity:'5',occurrence:'1',discovery:'1'});
 assert.equal(criticality(r),'Low');
 r.values.discovery='5';assert.equal(criticality(r),'High');
 r.values.severity='1';r.values.occurrence='5';r.values.discovery='4';assert.equal(criticality(r),'Medium');
 const sup=makeRow('y','SupFMEA',{severity:'4',occurrence:'2'});
 assert.equal(criticality(sup),'Medium');
 sup.values.occurrence='3';assert.equal(criticality(sup),'High');
});
test('software raw occurrence is not silently converted into a matrix rank',()=>{
 const r=makeRow('x','SwFMEA',{existence:'3',manifestation:'3',preventionValue:'3',detectionValue:'1',severity:'4',occurrence:'3'});
 assert.equal(softwareOccurrence(r),6.75);assert.equal(criticality(r),'Unrated');
 r.values.occurrenceMapping='Approved project mapping reference GR-01';assert.equal(criticality(r),'High');
});
test('DFMEA-to-PFMEA preserves source and copies end effects but not ratings',()=>{
 const s=seedWorkspace(),source=s.rows[1];
 const next=applyCommand(s,{id:'h',type:'handoff',sourceId:source.id,sourceRevision:0,targetKind:'PFMEA',values:{itemId:'010',function:'Machine gland',requirement:'Depth tolerance',failureMode:'Gland too shallow',endEffect:'Attempted override'},rationale:'Translate seal gland deficiency into a machining failure.'},'u','A');
 assert.deepEqual(next.rows[1],source);
 const target=next.rows.at(-1)!;assert.equal(target.values.endEffect,source.values.endEffect);assert.equal(target.values.severity,'');assert.equal(target.values.occurrence,'');
 assert.equal(target.values.failureMode,'Gland too shallow');assert.equal(next.links.at(-1)!.reviewPending,true);
});
test('upstream edits flag the link without changing receiving values',()=>{
 const s=seedWorkspace(),link=s.links[0],target=s.rows.find(r=>r.id===link.targetId)!;
 const next=applyCommand(s,{id:'e',type:'edit',edits:[{rowId:'DF-002',field:'endEffect',value:'Updated effect',expectedVersion:0}]},'u','A');
 assert.equal(isStale(next.links[0],next.rows),true);
 assert.deepEqual(next.rows.find(r=>r.id===target.id),target);
});
test('handoff rejects outdated source and requires engineering judgment',()=>{
 const s=seedWorkspace();
 assert.throws(()=>applyCommand(s,{id:'h',type:'handoff',sourceId:'DF-001',sourceRevision:4,targetKind:'SupFMEA',rationale:'review'},'u','A'),CommandError);
 assert.throws(()=>applyCommand(s,{id:'h',type:'handoff',sourceId:'DF-001',sourceRevision:0,targetKind:'SupFMEA',rationale:'',values:{maintenanceConcept:'field'}},'u','A'),CommandError);
 assert.equal(mappingFor('DFMEA','SupFMEA').find(m=>m.from==='failureMode')!.mode,'review');
 assert.equal(mappingFor('DFMEA','SwFMEA')[0].mode,'review');
});
test('baseline pins a prior immutable revision without changing rows',()=>{
 const s=seedWorkspace();const next=applyCommand(s,{id:'b',type:'baseline',name:'Review baseline'},'u','A');
 assert.equal(next.baselines.at(-1)!.revision,0);assert.deepEqual(next.rows,s.rows);assert.equal(next.revision,1);
});
test('review acknowledges current source while preserving target',()=>{
 const s=seedWorkspace();const next=applyCommand(s,{id:'r',type:'reviewLink',linkId:s.links[0].id,sourceRevision:0,expectedRevision:0,rationale:'The target effects and controls remain applicable.'},'u','A');
 assert.equal(next.links[0].reviewedBy,'A');assert.deepEqual(next.rows,s.rows);
});
