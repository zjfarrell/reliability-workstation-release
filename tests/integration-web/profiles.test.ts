import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {startServer} from '../../services/project-api/server';

test('profile versions preserve prior blocks, are shared across items and reject stale and reused commands', {timeout:30000},async()=>{
  const directory=mkdtempSync(join(tmpdir(),'rw-profiles-')),app=await startServer({directory,port:0,ui:false});
  try{
    const owner=app.store.project().parts[0].id,other=app.store.project().parts[1].id,revision=app.store.workspace().revision;
    const profile={id:'profile-one',revision:1,name:'Operating cycle',unit:'hours',channels:[],rows:[{Block:'Run',Duration:10,Duty:.5}],draft:true};
    const post=(body:object)=>fetch(app.url+'/api/profiles',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const first={id:'save-one',profile,owner_id:owner,expected_version:0};
    const saved=await (await post(first)).json();assert.equal(saved.profile.revision,1);assert.equal(saved.profile.draft,false);
    assert.equal(app.store.project(revision).profiles,undefined);
    const second={id:'save-two',profile:{...saved.profile,rows:[{Block:'Run',Duration:20,Duty:1}]},owner_id:owner,expected_version:1};
    assert.equal((await post(second)).status,200);
    const oldRetry=await (await post(first)).json();assert.equal(oldRetry.profile.revision,1);assert.equal(oldRetry.profile.rows[0].Duration,10);
    assert.equal((await post({...second,id:'stale-save'})).status,409);
    // The library is shared: another item, or no item, can save the next version; the original owner is kept.
    const shared=await (await post({...second,id:'shared-save',owner_id:other,expected_version:2})).json();assert.equal(shared.profile.revision,3);assert.equal(shared.profile.owner_id,owner);
    const generic=await (await post({id:'generic-save',profile:{...profile,id:'profile-two'},expected_version:0})).json();assert.equal(generic.profile.owner_id,undefined);
    assert.equal((await post({...first,profile:{...profile,name:'Different'}})).status,409);
    const versions=await (await fetch(app.url+'/api/profiles')).json();assert.equal(versions.profiles.length,4);assert.equal(versions.profiles[0].rows[0].Duration,10);
    assert.equal(app.store.workspace().revision,revision+4);
  }finally{await app.close();rmSync(directory,{recursive:true,force:true});}
});
