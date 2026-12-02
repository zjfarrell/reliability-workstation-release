import {useState} from 'react';
import {Download, Play, Plus, Settings} from 'lucide-react';
import {Actions, Badge, Banner, Button, Checkbox, DataTable, EmptyState, Field, IconButton, Menu, Panel, RecordLink, Select, Stat, Tabs, TextArea, TextInput} from './index';

type Row = {id: string; mode: string; kind: string; priority: 'High' | 'Medium' | 'Low'; evidence: string};
const rows: Row[] = [
  {id: 'DF-001', mode: 'Loss of coolant flow', kind: 'Design', priority: 'High', evidence: 'Reference only'},
  {id: 'SUP-001', mode: 'Pump bearing seized in service', kind: 'Supportability', priority: 'Medium', evidence: 'Result attached'},
  {id: 'PF-002', mode: 'Pump assembled with incorrect bearing fit', kind: 'Process', priority: 'Low', evidence: 'None'},
];
const tone = {High: 'danger', Medium: 'warning', Low: 'neutral'} as const;

/** Every component in the kit with realistic content. Open with ?view=kit. */
export default function Gallery() {
  const [tab, setTab] = useState<'overview' | 'fmea' | 'analyses'>('fmea');
  const [log, setLog] = useState('Nothing selected yet.');
  return <main className="ui-gallery">
    <header><h1>Workstation components</h1><p>One button size, one radius, and shared tokens. Every interactive element below is a real control.</p></header>

    <Panel title="Buttons" description="Primary for the main action in an area, secondary for every other action, danger for destructive ones, ghost only inside dense toolbars.">
      <Actions>
        <Button variant="primary" icon={<Play size={14} aria-hidden/>} onClick={() => setLog('Run analysis')}>Run analysis</Button>
        <Button onClick={() => setLog('Save result')}>Save result</Button>
        <Button icon={<Download size={14} aria-hidden/>} onClick={() => setLog('Export')}>Export</Button>
        <Button variant="danger" onClick={() => setLog('Archive')}>Archive</Button>
        <Button variant="ghost" icon={<Plus size={14} aria-hidden/>} onClick={() => setLog('Add row')}>Add row</Button>
        <Button disabled>Save result</Button>
        <IconButton label="Project settings" icon={<Settings size={15} aria-hidden/>} onClick={() => setLog('Settings')}/>
        <Menu label="New dataset" text="New dataset" align="start" items={[{label: 'Life data', onSelect: () => setLog('New Life data')}, {label: 'ALT · one stress', onSelect: () => setLog('New ALT')}, {label: 'Repairable histories', onSelect: () => setLog('New repairable')}]}/>
        <Menu label="More actions for Life Data study" items={[{label: 'Edit details', onSelect: () => setLog('Edit details')}, {label: 'Copy', onSelect: () => setLog('Copy')}, {label: 'Archive', danger: true, onSelect: () => setLog('Archive study')}]}/>
      </Actions>
      <p className="ui-gallery-log" role="status">Last action: {log}</p>
    </Panel>

    <Panel title="Navigation" description="Tabs switch views of the same item. Record links open another record.">
      <Tabs label="Coolant pump views" value={tab} onChange={setTab} items={[{id: 'overview', label: 'Overview'}, {id: 'fmea', label: 'FMEA', count: 4}, {id: 'analyses', label: 'Analyses', count: 8}]}/>
      <p>Linked entries: <RecordLink onClick={() => setLog('Open DF-001')}>DF-001</RecordLink> and <RecordLink onClick={() => setLog('Open SUP-001')}>SUP-001</RecordLink></p>
    </Panel>

    <Panel title="Form fields">
      <div className="ui-gallery-grid">
        <Field label="Result name" hint="Shown in reports and the study history."><TextInput defaultValue="Life Data · Coolant pump"/></Field>
        <Field label="Time unit"><Select defaultValue="hours" options={['hours', 'cycles', 'days']}/></Field>
        <Field label="Confidence (%)" error="Use a value between 0.01 and 99.99."><TextInput type="number" defaultValue="120"/></Field>
        <Field label="Applicability to this entry"><TextArea defaultValue="Endurance failures share the loss-of-flow criterion."/></Field>
      </div>
      <Checkbox label="Show confidence bands" defaultChecked/>
    </Panel>

    <Panel title="Status and feedback">
      <div className="ui-gallery-grid">
        <Stat label="Predicted R(1,000 h)" value="71.0 %" detail="B10 591 h" onOpen={() => setLog('Open prediction')}/>
        <Stat label="Allocated requirement" value="95.96 %" detail="ARINC from TM-200"/>
      </div>
      <Actions><Badge>Draft</Badge><Badge tone="info">Inputs changed</Badge><Badge tone="success">Saved</Badge><Badge tone="warning">Review needed</Badge><Badge tone="danger">High</Badge></Actions>
      <Banner tone="warning" title="The model prediction and the demonstration disagree." action={<Button onClick={() => setLog('Review')}>Review</Button>}>The Weibull fit predicts 71.0 % at 1,000 h against a 95.96 % target.</Banner>
      <Banner tone="danger" title="Calculation failed.">Weibull fit did not converge. Retry with another optimizer.</Banner>
      <EmptyState title="No datasets for Flow sensor" action={<Button variant="primary">New dataset</Button>}>Import a CSV, or start an analysis to create one.</EmptyState>
    </Panel>

    <Panel title="FMEA rows" description="Rows open their entry; secondary actions sit behind the row menu." flush>
      <DataTable<Row> label="FMEA rows for Coolant pump" rows={rows} rowKey={row => row.id} onOpen={row => setLog('Open ' + row.id)}
        columns={[
          {key: 'id', header: 'Row', cell: row => row.id, width: '90px'},
          {key: 'mode', header: 'Failure mode', cell: row => row.mode},
          {key: 'kind', header: 'Kind', cell: row => row.kind},
          {key: 'priority', header: 'Priority', cell: row => <Badge tone={tone[row.priority]}>{row.priority}</Badge>},
          {key: 'evidence', header: 'Evidence', cell: row => row.evidence},
        ]}
        actions={row => <Menu label={'More actions for ' + row.id} items={[{label: 'Run analysis', onSelect: () => setLog('Run analysis for ' + row.id)}, {label: 'Attach existing result', onSelect: () => setLog('Attach to ' + row.id)}]}/>}/>
    </Panel>
  </main>;
}
