import {useState} from 'react';
import type {SavedRun} from '../../services/project-api/store';
import {Button} from '../ui';

type Table = {columns: string[]; data: unknown[][]};
type Summary = {order: number; complete: boolean; count: number; single_points: number};
const SHOWN = 10;
const percent = (value: unknown) => {
  if (value == null) return '—';
  const p = Number(value) * 100;
  return (p !== 0 && Math.abs(p) < 1e-3 ? p.toExponential(2) : p.toFixed(4)) + '%';
};
const number = (value: unknown) => value == null ? '—' : String(Number(Number(value).toPrecision(4)));

/** Shows the first rows of a long table, with a button for the rest. */
function useShown(rows: unknown[][]) {
  const [all, setAll] = useState(false);
  const more = rows.length > SHOWN && !all;
  return {rows: more ? rows.slice(0, SHOWN) : rows,
    toggle: rows.length > SHOWN && <Button onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${rows.length}`}</Button>};
}

/** Each element's importance to system reliability, and the minimal cut sets, for a calculated design. */
export function ImportanceResults({run}: {run: SavedRun}) {
  const importance = run.result.importance as Table | undefined;
  const cuts = run.result.cut_sets as Table | undefined;
  const summary = run.result.cut_set_summary as Summary | undefined;
  const ranked = useShown(importance?.data || []), listed = useShown(cuts?.data || []);
  if (!importance?.data.length || !cuts || !summary) return null;
  const at = (table: Table, row: unknown[], column: string) => row[table.columns.indexOf(column)];
  const phased = cuts.columns.includes('Phase');
  return <section className="ms-results" aria-label="Importance and cut sets">
    <h3>Importance</h3>
    <div className="ms-table-wrap"><table className="ms-table" aria-label="Element importance">
      <thead><tr><th>Rank</th><th>Element</th><th>Element reliability</th><th>Birnbaum</th><th>Criticality</th><th>Improvement potential</th></tr></thead>
      <tbody>{ranked.rows.map(row => <tr key={String(at(importance, row, 'Element ID'))}>
        <td>{String(at(importance, row, 'Rank'))}</td><th scope="row">{String(at(importance, row, 'Element'))}</th>
        <td>{percent(at(importance, row, 'Element reliability'))}</td><td>{number(at(importance, row, 'Birnbaum'))}</td>
        <td>{number(at(importance, row, 'Criticality'))}</td><td>{percent(at(importance, row, 'Improvement potential'))}</td>
      </tr>)}</tbody></table></div>
    {ranked.toggle && <div>{ranked.toggle}</div>}
    <h3>Minimal cut sets</h3>
    <div className="ms-summary">
      <span><strong>{summary.single_points}</strong> single-point failure{summary.single_points === 1 ? '' : 's'}</span>
      <span><strong>{summary.count}</strong> cut set{summary.count === 1 ? '' : 's'}{summary.complete ? '' : `, up to order ${summary.order}`}</span>
    </div>
    {cuts.data.length > 0 && <div className="ms-table-wrap"><table className="ms-table" aria-label="Minimal cut sets">
      <thead><tr>{phased && <th>Phase</th>}<th>Order</th><th>Elements</th><th>Probability</th></tr></thead>
      <tbody>{listed.rows.map((row, i) => <tr key={i}>
        {phased && <td>{String(at(cuts, row, 'Phase'))}</td>}<td>{String(at(cuts, row, 'Order'))}</td>
        <td>{String(at(cuts, row, 'Elements'))}</td><td>{percent(at(cuts, row, 'Probability'))}</td>
      </tr>)}</tbody></table></div>}
    {listed.toggle && <div>{listed.toggle}</div>}
  </section>;
}
