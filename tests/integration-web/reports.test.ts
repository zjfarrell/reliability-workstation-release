import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {setTimeout} from 'node:timers/promises';
import {startServer} from '../../services/project-api/server';
import {ProjectStore} from '../../services/project-api/store';
import {reportContext} from '../../services/project-api/report-context';

test('report composition preserves order, sections, provenance and immutable saved artifacts', {timeout:60000}, async()=>{
  const directory=mkdtempSync(join(tmpdir(),'rw-reports-')),app=await startServer({directory,port:0,ui:false});
  let savedId='';
  try{
    const config=await (await fetch(app.url+'/api/tools')).json(),planning=config.tools.find((t:{id:string})=>t.id==='planning');
    async function plan(name:string,confidence:number){
      const id=name.replaceAll(' ','-');
      await fetch(app.url+'/api/calculations/planning',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id,owner_id:app.store.project().parts[0].id,name,settings:{...planning.values,confidence}})});
      for(let i=0;i<200;i++){const job=await (await fetch(app.url+'/api/jobs/'+id)).json();if(job.status!=='running'){assert.equal(job.status,'complete',job.error);return job.run;}await setTimeout(100);}assert.fail('Plan not completed');
    }
    const first=await plan('First plan',90),second=await plan('Second plan',95),revision=app.store.workspace().revision;
    const post=(path:string,body:object)=>fetch(app.url+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const sections=await (await post('/api/reports/sections',{run_ids:[second.id,first.id]})).json();
    assert.ok(sections.sections[first.id].length);
    const options={id:'report-review',title:'Acceptance review',notes:'Frozen results',run_ids:[second.id,first.id],executive:{Purpose:'Compare confidence requirements'},include_data:false,format:'html',save:false,section_options:{[first.id]:{chart:false,data:false,tables:[]}}};
    const preview=await post('/api/reports/build',options);assert.equal(preview.status,200);
    const html=await preview.text();assert.ok(html.indexOf('Second plan')<html.indexOf('First plan'));assert.ok(html.includes('Compare confidence requirements'));assert.ok(html.includes('Saved run / asset ID'));
    assert.equal(app.store.workspace().revision,revision);
    const downloaded=await post('/api/reports/build',{...options,save:true});assert.equal(downloaded.status,200);const bytes=await downloaded.text();
    savedId=options.id;
    assert.equal(app.store.workspace().revision,revision+1);
    assert.equal(app.store.reports(revision).length,0);
    assert.equal(app.store.reports().length,1);
    assert.equal(await (await fetch(app.url+'/api/reports/'+savedId)).text(),bytes);
    const retry=await post('/api/reports/build',{...options,save:true});assert.equal(await retry.text(),bytes);assert.equal(app.store.workspace().revision,revision+1);
    assert.equal((await post('/api/reports/build',{...options,save:true,title:'Changed'})).status,409);
    assert.equal((await post('/api/reports/build',{...options,run_ids:['missing']})).status,400);
    assert.equal((await (await fetch(app.url+'/api/reports')).json()).reports[0].content,undefined);
    const context=reportContext([{...second,dependencies:{source:{run_id:first.id}}}],[first,second]);
    assert.equal(context[second.id].trace[1]['Saved run / asset ID'],first.id);
  }finally{await app.close();}
  try{const reopened=new ProjectStore(directory);try{assert.equal(reopened.reports()[0].id,savedId);}finally{reopened.close();}}finally{rmSync(directory,{recursive:true,force:true});}
});
