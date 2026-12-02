import assert from 'node:assert/strict';
import test from 'node:test';
import {convertMission} from '../../web/units';

test('allocated mission retains its physical duration in the observation unit',()=>{
  assert.equal(convertMission(48,'hours','days'),2);
  assert.equal(convertMission(1,'years','hours'),8766);
  assert.equal(convertMission(1000,'cycles','cycles'),1000);
  assert.throws(()=>convertMission(48,'hours','cycles'),/Cannot convert/);
  assert.throws(()=>convertMission('','hours','days'),/finite/);
});
