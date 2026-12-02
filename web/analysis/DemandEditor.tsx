import {Field, Select, TextInput} from '../ui';
import {demandIssue, type DemandSource} from './systemTree';

const fresh = (kind: DemandSource['kind']): DemandSource => kind === 'test'
  ? {kind: 'test', trials: 0, failures: 0, confidence: 90} : {kind: 'specified', value: 0, basis: ''};
const number = (text: string) => text === '' ? NaN : Number(text);
const shown = (value: number) => Number.isFinite(value) && value !== 0 ? String(value) : '';

/** A probability of success on demand: stated with its basis, or a pass/fail test's lower bound. */
export default function DemandEditor({label, value, onChange}: {label: string; value?: DemandSource; onChange: (value: DemandSource) => void}) {
  const source = value || fresh('specified');
  const issue = value && demandIssue(value, label);
  return <>
    <Field label={label} inline><Select aria-label={label + ' source'} value={source.kind} onChange={event => onChange(fresh(event.target.value as DemandSource['kind']))}
      options={[{value: 'specified', label: 'Stated probability'}, {value: 'test', label: 'Pass/fail test'}]}/></Field>
    {source.kind === 'specified' ? <>
      <Field label="Probability" inline><TextInput type="number" min={0} max={1} step="any" aria-label={label + ' probability'} value={shown(source.value)} onChange={event => onChange({...source, value: number(event.target.value)})}/></Field>
      <Field label="Basis" inline><TextInput aria-label={label + ' basis'} maxLength={200} value={source.basis} onChange={event => onChange({...source, basis: event.target.value})}/></Field>
    </> : <>
      <Field label="Trials" inline><TextInput type="number" min={1} step={1} aria-label={label + ' trials'} value={shown(source.trials)} onChange={event => onChange({...source, trials: number(event.target.value)})}/></Field>
      <Field label="Failures" inline><TextInput type="number" min={0} step={1} aria-label={label + ' failures'} value={Number.isFinite(source.failures) ? String(source.failures) : ''} onChange={event => onChange({...source, failures: number(event.target.value)})}/></Field>
      <Field label="Confidence (%)" inline><TextInput type="number" min={50} max={99.9} step="any" aria-label={label + ' confidence'} value={shown(source.confidence)} onChange={event => onChange({...source, confidence: number(event.target.value)})}/></Field>
    </>}
    {issue && <span className="sd-hint sd-hint-issue">{issue.slice(label.length + 2)}</span>}
  </>;
}
