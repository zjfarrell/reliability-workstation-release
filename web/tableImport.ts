/** Quoted CSV/TSV parsing for user-provided engineering tables. No formula evaluation. */
export function parseTable(text:string,delimiter?:string):{columns:string[];rows:string[][]} {
  if(text.length>5_000_000)throw new Error('Use a table smaller than 5 MB.');
  text=text.replace(/^\uFEFF/,'');
  const first=text.split(/\r?\n/)[0];
  const separator=delimiter||(['\t',',',';'].map(value=>({value,count:first.split(value).length})).sort((a,b)=>b.count-a.count)[0].value);
  const parsed:string[][]=[];let row:string[]=[],cell='',quoted=false;
  for(let i=0;i<text.length;i++){
    const char=text[i];
    if(char==='"'){if(quoted&&text[i+1]==='"'){cell+='"';i++;}else if(quoted||cell==='')quoted=!quoted;else throw new Error('Unexpected quote in table.');}
    else if(char===separator&&!quoted){row.push(cell);cell='';}
    else if((char==='\n'||char==='\r')&&!quoted){if(char==='\r'&&text[i+1]==='\n')i++;row.push(cell);if(row.some(v=>v.trim()))parsed.push(row);row=[];cell='';}
    else cell+=char;
  }
  if(quoted)throw new Error('A quoted field is not closed.');
  row.push(cell);if(row.some(v=>v.trim()))parsed.push(row);
  const columns=parsed.shift()?.map(v=>v.trim())||[];
  if(columns.length<2||columns.some(c=>!c)||new Set(columns).size!==columns.length)throw new Error('Use distinct, nonempty column headers.');
  if(parsed.length>10000)throw new Error('Use at most 10,000 rows.');
  if(parsed.some(r=>r.length!==columns.length))throw new Error('Every row must have the same number of columns as the header.');
  return {columns,rows:parsed};
}
export function mapTable(table:ReturnType<typeof parseTable>,mapping:Record<string,string>,numeric:string[],defaults:Record<string,string|number>={}):Record<string,string|number>[] {
  const keys=Object.keys(mapping);
  const chosen=Object.values(mapping).filter(Boolean);
  if(new Set(chosen).size!==chosen.length)throw new Error('Select a different source column for each field.');
  return table.rows.map((row,index)=>Object.fromEntries(keys.map(key=>{if(!mapping[key]&&key in defaults)return [key,defaults[key]];const value=row[table.columns.indexOf(mapping[key])]?.trim();if(value===undefined)throw new Error('Map every required column.');if(numeric.includes(key)){if(value===''||!Number.isFinite(Number(value)))throw new Error(`Row ${index+1}: ${key} must be a finite number.`);return [key,Number(value)];}return [key,value];})));
}
export function tableCSV(columns:string[],rows:Record<string,unknown>[]):string {
  const cell=(value:unknown)=>'"'+String(typeof value==='string'&&/^[=+@-]/.test(value)?"'"+value:value??'').replaceAll('"','""')+'"';
  return [columns,...rows.map(row=>columns.map(column=>row[column]))].map(row=>row.map(cell).join(',')).join('\r\n');
}
