// Calendar conversions match mission_workspace.time_factor in the Python engine.
const hours:Record<string,number>={hours:1,days:24,months:365.25*24/12,years:365.25*24};
export function convertMission(value:unknown,from:string,to:string):number {
  const n=Number(value);
  if(value==null||value===''||!Number.isFinite(n))throw Error('Enter a finite operating life.');
  if(from===to)return n;
  if(!(from in hours)||!(to in hours))throw Error(`Cannot convert ${from} to ${to}. Use compatible analysis and requirement units.`);
  return n*hours[from]/hours[to];
}
