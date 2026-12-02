import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {startServer} from '../../services/project-api/server';
import type {MissionProfile} from '../../services/project-api/store';
import {adjustedRows,profileChangeLabel,profileColumns} from '../../web/analysis/partProfiles';
import {partNode,profilesDiffer} from '../../web/analysis/systemTree';

test('a part adjusts or replaces library profiles, checked by the store',{timeout:30000},async()=>{
  const directory=mkdtempSync(join(tmpdir(),'rw-part-profiles-')),app=await startServer({directory,port:0,ui:false});
  try{
    const post=(path:string,body:object)=>fetch(app.url+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const profile=(id:string,name:string)=>({id,revision:1,name,unit:'hours',channels:[],rows:[{Block:'On',Duration:1,Duty:1}]});
    await post('/api/profiles',{id:'orbit',profile:profile('profile-orbit','Orbit'),expected_version:0});
    await post('/api/profiles',{id:'hot',profile:profile('profile-hot','Hot orbit'),expected_version:0});
    const part=app.store.project().parts[0];
    const edit=(id:string,profiles:unknown,kind='part',entity_id=part.id)=>post('/api/entities',{id,kind,entity_id,expected_revision:app.store.workspace().revision,values:{profiles}});
    const changes=[{profile_id:'profile-orbit',adjust:{Duty:{scale:1.5,offset:0}}},{profile_id:'profile-hot',replace:'profile-orbit'}];
    assert.equal((await edit('save',changes)).status,200);
    assert.deepEqual(app.store.project().parts[0].profiles,changes);
    for(const [label,bad] of [
      ['unknown profile',[{profile_id:'nope',adjust:{}}]],
      ['both',[{profile_id:'profile-orbit',adjust:{},replace:'profile-hot'}]],
      ['neither',[{profile_id:'profile-orbit'}]],
      ['self replacement',[{profile_id:'profile-orbit',replace:'profile-orbit'}]],
      ['unknown replacement',[{profile_id:'profile-orbit',replace:'nope'}]],
      ['negative scale',[{profile_id:'profile-orbit',adjust:{Duty:{scale:-1,offset:0}}}]],
      ['missing offset',[{profile_id:'profile-orbit',adjust:{Duty:{scale:1}}}]],
      ['twice',[changes[0],changes[0]]],
      ['extra field',[{...changes[0],note:'x'}]],
    ] as const)assert.equal((await edit('bad-'+label.replace(/ /g,'-'),bad)).status,400,label);
    // Only Parts have profile changes.
    const system=app.store.project().systems[0];
    assert.equal((await edit('system',changes,'system',system.id)).status,400);
  }finally{await app.close();rmSync(directory,{recursive:true,force:true});}
});

test('adjusted blocks scale then offset each column, keeping duty within 0 to 1',()=>{
  const profile:MissionProfile={id:'p',revision:1,name:'Orbit',unit:'minutes',channels:[{name:'Temperature',type:'Temperature',unit:'°C',role:'stress'}],
    rows:[{Block:'Sunlit',Duration:60,Duty:0.5,Stress1:40},{Block:'Eclipse',Duration:30,Stress1:-10}]};
  assert.deepEqual(profileColumns(profile).map(c=>c.key),['Duty','Stress1']);
  const rows=adjustedRows(profile,{Duty:{scale:2,offset:0.2},temperature:{scale:1,offset:15}});
  assert.deepEqual(rows,[{Block:'Sunlit',Duration:60,Duty:1,Stress1:55},{Block:'Eclipse',Duration:30,Duty:1,Stress1:5}]);
  assert.equal(profileChangeLabel({profile_id:'p',adjust:{Duty:{scale:2,offset:0},Temperature:{scale:1,offset:-5}}},[profile]),'Adjusted · Duty × 2, Temperature − 5');
  assert.equal(profileChangeLabel({profile_id:'x',replace:'p'},[profile]),'Replaced by Orbit');
});

test('placed parts copy their profile changes, and saved replacements match their Part',()=>{
  const part={id:'pump',name:'Pump',profiles:[{profile_id:'orbit',replace:'hot'}]};
  const node=partNode(part);
  assert.deepEqual(node.profiles,part.profiles);
  assert.equal(profilesDiffer(node,part),false);
  // A saved design holds the replacement embedded; it still matches the Part that names it.
  assert.equal(profilesDiffer({...node,profiles:[{profile_id:'orbit',replace:{id:'hot',revision:2,name:'Hot'}}]},part),false);
  assert.equal(profilesDiffer(node,{...part,profiles:[]}),true);
});
