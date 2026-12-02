import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {startServer} from '../../services/project-api/server';

test('entity changes preserve FMEA identities and dataset versions survive restart',{timeout:30000},async()=>{
  const directory=mkdtempSync(join(tmpdir(),'rw-assets-'));let app=await startServer({directory,port:0,ui:false});
  try{
    const project=app.store.project(),part=project.parts[0],old=app.store.workspace(),rowId=Object.entries(project.fmea.design_parts||{}).find(([,id])=>id===part.id)![0];
    const post=(path:string,value:object)=>fetch(app.url+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
    const edit={id:'edit-part',kind:'part',entity_id:part.id,expected_revision:old.revision,values:{name:'Renamed pump',revision:'B'}};
    assert.equal((await post('/api/entities',edit)).status,200);
    assert.equal(app.store.project().parts[0].id,part.id);assert.equal(app.store.workspace().rows.find(r=>r.id===rowId)!.values.item,'Renamed pump');
    assert.equal(app.store.workspace(old.revision).rows.find(r=>r.id===rowId)!.values.item,part.name);
    assert.equal((await post('/api/entities',edit)).status,200);
    assert.equal((await post('/api/entities',{...edit,id:'stale-edit'})).status,409);
    assert.equal((await post('/api/entities',{...edit,values:{name:'Different'}})).status,409);
    const asset={id:'shared-observations',name:'Pump tests',workspace:'life',revision:0,owner_id:part.id,rows:[{Time:100,Status:'Failed',Count:1}],metadata:{unit:'hours'}};
    const first=await (await post('/api/assets/datasets',{id:'save-dataset',asset,expected_version:0})).json();assert.equal(first.asset.revision,1);
    const second=await (await post('/api/assets/datasets',{id:'save-second',asset:{...first.asset,rows:[{Time:200,Status:'Censored',Count:2}]},expected_version:1})).json();assert.equal(second.asset.revision,2);
    assert.equal((await post('/api/assets/datasets',{id:'stale-dataset',asset,expected_version:0})).status,409);
    assert.equal(app.store.project().datasets![0].rows![0].Time,100);
    await app.close();app=await startServer({directory,port:0,ui:false});
    assert.equal(app.store.project().datasets!.length,2);assert.equal(app.store.project().parts[0].revision,'B');
  }finally{await app.close();rmSync(directory,{recursive:true,force:true});}
});

test('named input drafts retain independent identity and immutable revisions',{timeout:30000},async()=>{
  const directory=mkdtempSync(join(tmpdir(),'rw-drafts-'));const app=await startServer({directory,port:0,ui:false});
  try{
    const part=app.store.project().parts[0];
    const post=(path:string,value:object)=>fetch(app.url+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
    const asset={id:'study-a',name:'Demonstration A',workspace:'planning',owner_id:part.id,revision:0,inputs:{mode:'Plan a test',reliability:95,confidence:90}};
    const first=await (await post('/api/assets/analyses',{id:'draft-a1',asset,expected_version:0})).json();assert.equal(first.asset.revision,1);
    const second=await (await post('/api/assets/analyses',{id:'draft-a2',asset:{...first.asset,inputs:{...asset.inputs,reliability:99}},expected_version:1})).json();assert.equal(second.asset.revision,2);
    assert.equal(app.store.project().analyses![0].inputs&& (app.store.project().analyses![0].inputs as {reliability?: number}).reliability,95);
    const launch=await post('/api/calculations/planning',{id:'draft-analysis-run',preview:true,owner_id:part.id,analysis_id:asset.id,name:asset.name,settings:asset.inputs});assert.equal(launch.status,202);
    let job=await launch.json();for(let i=0;i<100&&job.status==='running';i++){await new Promise(r=>setTimeout(r,100));job=await (await fetch(app.url+'/api/jobs/draft-analysis-run')).json();}
    assert.equal(job.status,'complete',job.error);assert.equal(job.run.analysis_id,asset.id);
    assert.equal((await post('/api/calculations/planning',{id:'wrong-study',owner_id:part.id,analysis_id:'missing',settings:asset.inputs})).status,400);
    assert.equal((await post('/api/entities',{id:'wrong-project',kind:'project',entity_id:'missing',expected_revision:app.store.workspace().revision,values:{name:'Wrong'}})).status,404);
  }finally{await app.close();rmSync(directory,{recursive:true,force:true});}
});

test('allocation handoffs create all target drafts atomically and retry once',{timeout:30000},async()=>{
  const directory=mkdtempSync(join(tmpdir(),'rw-linked-'));const app=await startServer({directory,port:0,ui:false});
  try{
    const project=app.store.project(),parts=project.parts.slice(0,2);
    const post=(path:string,value:object)=>fetch(app.url+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
    const catalog=await (await fetch(app.url+'/api/tools')).json();const settings=catalog.tools.find((t:{id:string})=>t.id==='system_allocation').values;
    await post('/api/calculations/system_allocation',{id:'allocation-handoff',owner_id:project.systems[0].id,settings,dependencies:{tree:{id:'root',kind:'series',name:'System',children:parts.map((p,i)=>({id:'part-'+i,kind:'part',part_id:p.id,name:p.name}))}}});
    let job;for(let i=0;i<100;i++){job=await (await fetch(app.url+'/api/jobs/allocation-handoff')).json();if(job.status!=='running')break;await new Promise(r=>setTimeout(r,100));}
    assert.equal(job.status,'complete',job.error);const before=app.store.workspace().revision;
    const diagramResponse=await post('/api/system/diagram',{dependencies:job.run.dependencies,mode:'Fault tree',selected:'part-0',run_id:job.run.id}),diagram=await diagramResponse.json();assert.equal(diagramResponse.status,200,diagram.error);assert.match(diagram.svg,/aria-label="Fault tree"/);assert.match(diagram.svg,/OR/);assert.equal(diagram.has_values,false);
    const input={id:'create-all-plans',run_id:job.run.id,operation:'allocation',kind:'planning',group_ids:job.run.result.groups.map((g:{id:string})=>g.id)};
    const response=await post('/api/handoffs',input),result=await response.json();assert.equal(response.status,200,result.error);assert.equal(result.analyses.length,2);assert.equal(app.store.workspace().revision,before+1);
    const retried=await (await post('/api/handoffs',input)).json();assert.deepEqual(retried,result);assert.equal(app.store.workspace().revision,before+1);
    assert.equal((await post('/api/handoffs',{...input,kind:'life'})).status,409);
    assert.equal(app.store.project().analyses?.length,2);
  }finally{await app.close();rmSync(directory,{recursive:true,force:true});}
});
