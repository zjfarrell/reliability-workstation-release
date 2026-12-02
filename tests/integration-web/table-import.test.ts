import test from 'node:test';
import assert from 'node:assert/strict';
import {parseTable,mapTable,tableCSV} from '../../web/tableImport';

test('imports quoted CSV with BOM, embedded commas, escaped quotes and newlines',()=>{
  const data=parseTable('\uFEFFAsset,Age,Event\r\n"Pump, A",12,Failure\r\n"Valve ""B""\nsecond line",25,End\r\n');
  const rows=mapTable(data,{System:'Asset',Time:'Age',Status:'Event'},['Time']);
  assert.deepEqual(rows,[{System:'Pump, A',Time:12,Status:'Failure'},{System:'Valve "B"\nsecond line',Time:25,Status:'End'}]);
});
test('imports pasted tabs and semicolon-separated tables',()=>{
  for(const separator of ['\t',';']) {
    const data=parseTable(['System','Time','Status'].join(separator)+'\n'+['S1','1.5','End'].join(separator));
    assert.deepEqual(mapTable(data,{System:'System',Time:'Time',Status:'Status'},['Time']),[{System:'S1',Time:1.5,Status:'End'}]);
  }
});
test('rejects mismatched rows, duplicate columns, unterminated quotes and invalid numeric cells',()=>{
  for(const text of ['Time,Status\n12','Time,Time\n1,2','Time,Status\n"12,End'])assert.throws(()=>parseTable(text));
  const invalid=parseTable('Time,Status\nNaN,End');
  assert.throws(()=>mapTable(invalid,{Time:'Time',Status:'Status'},['Time']),/finite number/);
  assert.throws(()=>mapTable(invalid,{Time:'Time',Status:'Time'},['Time']),/different source/);
});
test('data CSV preserves numeric values and neutralizes formula-like text',()=>{
  const csv=tableCSV(['Time','Status'],[{Time:1.5,Status:'=1+1'},{Time:2,Status:'Failed'}]);
  assert.equal(csv,'"Time","Status"\r\n"1.5","\'=1+1"\r\n"2","Failed"');
});
