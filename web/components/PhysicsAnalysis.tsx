import type {Project,SavedRun} from '../../services/project-api/store';
import LiveAnalysis,{NumericControl,SelectControl,type Controls,type Values} from './LiveAnalysis';
import DatasetEditor,{type DataRow} from './DatasetEditor';

export type PhysicsConfig={values:Values;plots:string[];parameters:Record<string,string>;models:string[];units:string[]};
export default function PhysicsAnalysis({id,title,config,project,runs,initialRun,onSaved}:{id:string;title:string;config:PhysicsConfig;project:Project;runs:SavedRun[];initialRun?:string;onSaved:()=>unknown}) {
  return <LiveAnalysis key={id} id={id} title={title} owner="part" values={config.values} project={project} runs={runs} initialRun={initialRun} onSaved={onSaved}>{controls=><PhysicsControls {...controls} id={id} config={config}/>}</LiveAnalysis>;
}
function PhysicsControls({id,config,inputs:s,set,patch}:Controls&{id:string;config:PhysicsConfig}) {
  const prefix=s.selected==='Design B'?'b':'a';
  const num=(key:string,label:string)=><NumericControl label={label} value={s[key]} onChange={v=>set(key,v)}/>;
  const select=(key:string,label:string,options:string[])=><SelectControl label={label} value={String(s[key])} options={options} onChange={v=>set(key,v)}/>;
  const check=(key:string,label:string)=><label className="explorer-check"><input type="checkbox" checked={!!s[key]} onChange={e=>set(key,e.target.checked)}/>{label}</label>;
  return <>
    {id!=='physics_crack'&&<>{select('unit','Stress unit',config.units)}</>}
    {id==='physics'&&<><SelectControl label="Confidence (%)" value={String(s.confidence)} options={['90','95','99']} onChange={v=>set('confidence',Number(v))}/>{num('stress_ratio','Stress ratio R')}{num('query_stress','Query stress amplitude')}{num('query_cycles','Query cycles')}</>}
    {id==='physics_strain'&&<>{select('input_mode','Loading input',['Strain amplitude','Stress amplitude'])}{s.input_mode==='Strain amplitude'?num('strain_percent','Strain amplitude (%)'):num('stress_amplitude','Stress amplitude')}{num('strain_mean_stress','Mean stress')}{select('correction','Mean-stress correction',['None','Morrow','Modified Morrow','SWT'])}</>}
    {id==='physics_crack'&&<>{select('endpoint','Predict to',['Fracture','Target crack size'])}<p className="field-help">Loading: zero to maximum force · R = 0. Dimensions in mm; force in kN; stress intensity in MPa√m.</p></>}
    <label className="explorer-check"><input type="checkbox" checked={!!s.compare_enabled} onChange={e=>patch({compare_enabled:e.target.checked,...(!e.target.checked?{selected:'Design A'}:{})})}/>Compare another design</label>
    {s.compare_enabled&&select('selected','Displayed design',['Design A','Design B'])}
    <h3>{String(s.selected)}</h3><label>{id==='physics_crack'?'Design':'Material'} name<input value={String(s[prefix+'_name'])} maxLength={100} onChange={e=>set(prefix+'_name',e.target.value)}/></label>
    {id==='physics'&&<>
      {select(prefix+'_source','Curve source',['Test data','Specified curve'])}{select(prefix+'_model','S–N model',config.models)}
      {s[prefix+'_source']==='Test data'?<DatasetEditor key={prefix} label={'Material '+prefix.toUpperCase()+' tests'} columns={['Stress','Cycles','Status']} numeric={['Stress','Cycles']} options={{Status:['Failure','Runout']}} defaults={{Status:'Failure'}} rows={s[prefix+'_rows'] as DataRow[]} example={config.values[prefix+'_rows'] as DataRow[]} onChange={rows=>set(prefix+'_rows',rows)}/>:<>{num(prefix+'_reference_stress','Reference stress amplitude')}{num(prefix+'_reference_cycles','Reference life (cycles)')}{s[prefix+'_model']===config.models[0]?num(prefix+'_basquin_slope','Basquin slope'):num(prefix+'_semilog_slope','Semi-log slope')}</>}
      {check(prefix+'_limit_enabled','Use endurance limit')}{s[prefix+'_limit_enabled']&&num(prefix+'_endurance_limit','Endurance limit')}{num(prefix+'_load_factor','Applied load multiplier')}
      <section className="control-section"><h3 className="section-heading">Load spectrum</h3><DatasetEditor label="Load spectrum" columns={['Stress','Cycles']} numeric={['Stress','Cycles']} rows={s.spectrum as DataRow[]} example={config.values.spectrum as DataRow[]} onChange={rows=>set('spectrum',rows)}/></section>
    </>}
    {id==='physics_crack'&&select(prefix+'_geometry','Crack geometry',['Edge','Centre'])}
    {Object.entries(config.parameters).filter(([key])=>key!=='target'||s.endpoint==='Target crack size').map(([key,label])=><div key={key}>{num(prefix+'_'+key,label)}</div>)}
    <h3>Chart</h3>{select('plot_view','Chart',config.plots)}{s.compare_enabled&&check('show_comparison','Show both designs')}
    {id==='physics'&&s.plot_view==='S–N curve'&&<>{check('show_points','Show test points')}{check('show_ci','Show fitted mean confidence interval')}</>}
    {id==='physics_strain'&&check('show_components','Show elastic and plastic components')}
    {id==='physics_crack'&&check('show_simplified','Show simplified model')}
  </>;
}
