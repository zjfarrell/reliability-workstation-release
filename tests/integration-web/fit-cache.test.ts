import assert from 'node:assert/strict';
import {test} from 'node:test';
import {FitCache} from '../../services/project-api/fit-cache';

test('fit cache separates owners, datasets and fitting controls while reusing view changes',()=>{
  const cache=new FitCache<object>(2),keys=['rows','models','confidence'];
  const settings={rows:[{Time:10}],models:['Weibull'],confidence:95,mission:20};
  const key=cache.key('project','part','alt',keys,{},settings);
  assert.equal(cache.key('project','part','alt',keys,{}, {...settings,mission:30}),key);
  for(const [owner,changes] of [['other',{}],['part',{models:['Normal']}],['part',{rows:[{Time:11}]}],['part',{confidence:90}]] as const){
    assert.notEqual(cache.key('project',owner,'alt',keys,{}, {...settings,...changes}),key);
  }
  const fit={parameters:{alpha:10}};cache.set(key,fit);fit.parameters.alpha=99;
  assert.deepEqual(cache.get(key),{parameters:{alpha:10}});
  cache.set('second',{});cache.set('third',{});assert.equal(cache.get(key),undefined);
});
