import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {startServer} from '../../services/project-api/server';
import type {SavedRun} from '../../services/project-api/store';
import {latestByOwner,meetsRequirement,missionRuns,runMissionVersion} from '../../web/analysis/mission';

test('missions are project items whose phases are checked and versioned', {timeout:30000},async()=>{
  const directory=mkdtempSync(join(tmpdir(),'rw-missions-')),app=await startServer({directory,port:0,ui:false});
  try{
    const post=(path:string,body:object)=>fetch(app.url+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const edit=async(id:string,values:object)=>post('/api/entities',{id,kind:'mission',entity_id:'mission-leo',expected_revision:app.store.workspace().revision,values});
    await post('/api/profiles',{id:'orbit',profile:{id:'profile-orbit',revision:1,name:'Orbit',unit:'minutes',channels:[],rows:[{Block:'Sunlit',Duration:60,Duty:1}]},expected_version:0});
    const phases=[{id:'storage',name:'Ground storage',duration:2,unit:'years',profile_id:null},{id:'ops',name:'Orbit operations',duration:5,unit:'years',profile_id:'profile-orbit',mode:'Nominal'}];
    assert.equal((await edit('create',{name:'LEO 5-year',phases})).status,200);
    let mission=app.store.project().missions!.find(m=>m.id==='mission-leo')!;
    assert.equal(mission.version,1);assert.deepEqual(mission.phases,phases);
    // Details do not change the version; phases do.
    await edit('rename',{description:'Five years in low Earth orbit'});
    assert.equal(app.store.project().missions![0].version,1);
    await edit('shorten',{phases:[phases[1]]});
    mission=app.store.project().missions![0];assert.equal(mission.version,2);assert.equal(mission.phases.length,1);
    for(const [label,bad] of [['zero duration',{...phases[0],duration:0}],['unknown profile',{...phases[0],profile_id:'nope'}],['blank name',{...phases[0],name:' '}],['extra field',{...phases[0],states:{}}],['bad unit',{...phases[0],unit:'weeks'}]] as const){
      assert.equal((await edit('bad-'+label.replace(/ /g,'-'),{phases:[bad]})).status,400,label);
    }
    assert.equal((await edit('bad-field',{model:{}})).status,400);
  }finally{await app.close();rmSync(directory,{recursive:true,force:true});}
});

test('a mission requirement is checked and leaves the version alone',{timeout:30000},async()=>{
  const directory=mkdtempSync(join(tmpdir(),'rw-mission-requirement-')),app=await startServer({directory,port:0,ui:false});
  try{
    const post=(path:string,body:object)=>fetch(app.url+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const edit=async(id:string,values:object)=>post('/api/entities',{id,kind:'mission',entity_id:'mission-leo',expected_revision:app.store.workspace().revision,values});
    assert.equal((await edit('create',{name:'LEO',phases:[{id:'ops',name:'Operations',duration:1,unit:'years',profile_id:null}]})).status,200);
    assert.equal((await edit('require',{requirement:{reliability:0.95}})).status,200);
    let mission=app.store.project().missions![0];
    assert.deepEqual(mission.requirement,{reliability:0.95});assert.equal(mission.version,1);
    for(const [label,bad] of [['one',{reliability:1}],['zero',{reliability:0}],['percent',{reliability:95}],['text',{reliability:'0.9'}],['extra',{reliability:0.9,confidence:0.9}]] as const)
      assert.equal((await edit('bad-'+label,{requirement:bad})).status,400,label);
    assert.equal((await edit('clear',{requirement:null})).status,200);
    mission=app.store.project().missions![0];assert.equal(mission.requirement,null);
  }finally{await app.close();rmSync(directory,{recursive:true,force:true});}
});

test('the newest result per System is compared with the requirement',()=>{
  const run=(id:string,owner:string,created_at:string,reliability:number)=>({id,owner:{id:owner,name:owner},created_at,workspace:'system',result:{reliability},dependencies:{mission:{id:'m',version:2,phases:[]}}}) as unknown as SavedRun;
  const runs=[run('a','top','2026-01-01',0.8),run('b','top','2026-02-01',0.92),run('c','loop','2026-01-15',0.85),{...run('d','top','2026-03-01',0.5),dependencies:{}} as SavedRun];
  const latest=latestByOwner(missionRuns(runs,'m'));
  assert.deepEqual([...latest.values()].map(r=>r.id).sort(),['b','c']);
  const mission={id:'m',name:'M',number:'',revision:'',version:2,phases:[],requirement:{reliability:0.9}};
  assert.equal(meetsRequirement(latest.get('top'),mission),true);
  assert.equal(meetsRequirement(latest.get('loop'),mission),false);
  assert.equal(meetsRequirement(latest.get('top'),{...mission,requirement:null}),undefined);
  assert.equal(runMissionVersion(latest.get('top')!),2);
});
