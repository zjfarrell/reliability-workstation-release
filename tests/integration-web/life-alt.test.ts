import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {setTimeout} from 'node:timers/promises';
import {startServer} from '../../services/project-api/server';

test('full Life Data and dual ALT preview, explore, save and reopen with original inputs', {timeout:60000}, async()=>{
  const directory=mkdtempSync(join(tmpdir(),'rw-life-alt-')),app=await startServer({directory,port:0,ui:false});
  try{
    const revision=app.store.workspace().revision,part=app.store.project().parts[0];
    async function calculate(tool:string,id:string,settings:Record<string,unknown>){
      const response=await fetch(app.url+'/api/calculations/'+tool,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id,owner_id:part.id,preview:true,settings,cached_result:{fits:{bad:'Untrusted'}}})});
      assert.equal(response.status,202,JSON.stringify(await response.json()));
      for(let i=0;i<300;i++){const job=await (await fetch(app.url+'/api/jobs/'+id)).json();if(job.status!=='running'){assert.equal(job.status,'complete',job.error);return job.run;}await setTimeout(100);}
      assert.fail('Preview did not complete');
    }
    const config=await (await fetch(app.url+'/api/life-config')).json();
    const life={...config.values,models:['Weibull','Lognormal'],force_beta:2};
    const fit=await calculate('life','fit',life);
    assert.equal(fit.result.fits.Weibull.parameters.beta,2);
    const explored=await calculate('life','explore',{...life,plot_view:'Likelihood contours',life_percentiles:'1, 5, 20, 80'});
    assert.equal(explored.view.plot_view,'Likelihood contours');
    assert.equal(explored.result.fits.Weibull.quantiles.data.length,4);
    assert.deepEqual(explored.result.fits.Weibull.parameters,fit.result.fits.Weibull.parameters);
    assert.equal(app.store.workspace().revision,revision);
    assert.equal((await fetch(app.url+'/api/jobs/explore/save',{method:'POST'})).status,200);
    const saved=app.store.runs().find(r=>r.id===explored.id)!;
    assert.equal(saved.settings.force_beta,2);
    assert.equal((saved.view as {plot_view:string}).plot_view,'Likelihood contours');
    assert.deepEqual(saved.data,fit.data);
    const catalog=await (await fetch(app.url+'/api/tools')).json(),alt=catalog.tools.find((t:{id:string})=>t.id==='alt').alt;
    const dual={...alt.values,...alt.dual_defaults,dual:true,rows:alt.dual_example,models:['Weibull / Power Exponential']};
    const heatmap=await calculate('alt','dual-fit',dual);
    assert.ok(heatmap.plot.data.some((trace:{type:string})=>trace.type==='heatmap'));
    assert.equal(heatmap.settings.stress_unit2,'%RH');
    const survival=await calculate('alt','dual-view',{...dual,plot_view:'Survival by stress',use_stress2:60,show_km:true});
    assert.equal(survival.view.use_stress2,60);
    assert.equal(survival.view.show_km,true);
    assert.deepEqual(survival.result.fits,heatmap.result.fits);
    const pdf=await fetch(app.url+'/api/jobs/dual-view/artifact?format=pdf');
    assert.equal(pdf.status,200);
    assert.ok(Buffer.from(await pdf.arrayBuffer()).subarray(0,5).equals(Buffer.from('%PDF-')));
    assert.equal(app.store.workspace().revision,revision+1);
  }finally{await app.close();rmSync(directory,{recursive:true,force:true});}
});
