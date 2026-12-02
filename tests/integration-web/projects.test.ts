import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {startServer} from '../../services/project-api/server';

test('project selection isolates histories and persists empty projects across restart',{timeout:30000},async()=>{
  const directory=mkdtempSync(join(tmpdir(),'rw-projects-'));let app=await startServer({directory,port:0,ui:false});
  try{
    const before=app.store.workspace(),id=app.store.project().id;
    const created=await (await fetch(app.url+'/api/projects',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:'Independent project'})})).json();
    assert.equal(created.project.parts.length,0);assert.notEqual(created.project.id,id);
    const headers={'X-Workstation-Project':created.project.id};
    const state=await (await fetch(app.url+'/api/workspace',{headers})).json();assert.equal(state.rows.length,0);assert.equal(state.revision,0);
    assert.deepEqual(app.store.workspace(),before);
    assert.equal((await fetch(app.url+'/api/project',{headers:{'X-Workstation-Project':'missing'}})).status,404);
    await app.close();app=await startServer({directory,port:0,ui:false});
    const reopened=await (await fetch(app.url+'/api/project',{headers})).json();assert.equal(reopened.project.name,'Independent project');assert.equal(reopened.runs.length,0);
    const list=await (await fetch(app.url+'/api/projects')).json();assert.equal(list.projects.length,2);
    assert.equal((await (await fetch(app.url+'/api/project')).json()).project.id,id);
  }finally{await app.close();rmSync(directory,{recursive:true,force:true});}
});

test('backup copy preserves history and restoring inputs appends a reversible revision',{timeout:30000},async()=>{
  const directory=mkdtempSync(join(tmpdir(),'rw-archive-'));let app=await startServer({directory,port:0,ui:false});
  try{
    const original=app.store.project(),initial=app.store.workspace();
    app.store.editEntity({id:'rename-history',kind:'project',entity_id:original.id,expected_revision:initial.revision,values:{name:'Changed project name'}});
    const before=app.store.workspace().revision;
    const backup=await (await fetch(app.url+'/api/export')).arrayBuffer();
    const importedResponse=await fetch(app.url+'/api/projects/backup',{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:backup});
    assert.equal(importedResponse.status,200);const imported=await importedResponse.json();assert.notEqual(imported.project.id,original.id);
    const headers={'X-Workstation-Project':imported.project.id};
    const historic=await (await fetch(app.url+'/api/workspace?revision='+initial.revision,{headers})).json();assert.deepEqual(historic,initial);
    const restore=await fetch(app.url+'/api/history/restore',{method:'POST',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify({id:'restore-history',revision:initial.revision,expected_revision:before})});assert.equal(restore.status,200);
    const current=await (await fetch(app.url+'/api/project',{headers})).json();assert.equal(current.project.name,original.name);assert.equal(current.revision,before+1);assert.equal(current.project.id,imported.project.id);
    assert.equal(app.store.project().name,'Changed project name');
    await app.close();app=await startServer({directory,port:0,ui:false});
    const reopened=await (await fetch(app.url+'/api/project',{headers})).json();assert.equal(reopened.project.name,original.name);
  }finally{await app.close();rmSync(directory,{recursive:true,force:true});}
});
