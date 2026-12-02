import type {SavedRun} from '../../services/project-api/store';

const format = (value: number) => Number(value.toPrecision(6)).toLocaleString();

type Table = {columns: string[]; data: unknown[][]};
const percent = (value: unknown) => (Number(value) * 100).toFixed(4) + '%';

/** Reliability through each phase, and each element's state and survival by phase, for a calculated mission. */
export default function PhaseResults({run}: {run: SavedRun}) {
  const phases = run.result.phases as Table | undefined;
  const elements = run.result.phase_elements as Table | undefined;
  if (!phases?.data.length || !elements) return null;
  const at = (table: Table, row: unknown[], column: string) => row[table.columns.indexOf(column)];
  const unit = String(run.result.unit);
  const names = [...new Set(elements.data.map(row => String(at(elements, row, 'Element ID'))))];
  const moded = phases.columns.includes('Mode');
  return <section className="ms-results" aria-label="Mission phase results">
    <h3>Mission phases</h3>
    <div className="ms-table-wrap"><table className="ms-table"><thead><tr><th>Phase</th>{moded && <th>Mode</th>}<th>Start</th><th>End ({unit})</th><th>Profile</th><th>Reliability at phase end</th><th>Phase reliability, given earlier phases</th></tr></thead>
      <tbody>{phases.data.map((row, i) => <tr key={i}>
        <td>{String(at(phases, row, 'Phase'))}</td>{moded && <td>{String(at(phases, row, 'Mode'))}</td>}<td>{format(Number(at(phases, row, 'Start')))}</td><td>{format(Number(at(phases, row, 'End')))}</td>
        <td>{String(at(phases, row, 'Profile'))}</td><td>{percent(at(phases, row, 'Reliability at phase end'))}</td><td>{percent(at(phases, row, 'Conditional phase reliability'))}</td>
      </tr>)}</tbody></table></div>
    <h3>Elements by phase</h3>
    <div className="ms-table-wrap"><table className="ms-table"><thead><tr><th>Element</th>{phases.data.map((row, i) => <th key={i}>{String(at(phases, row, 'Phase'))}</th>)}</tr></thead>
      <tbody>{names.map(id => {
        const rows = elements.data.filter(row => String(at(elements, row, 'Element ID')) === id);
        return <tr key={id}><th scope="row">{String(at(elements, rows[0], 'Element'))}</th>{rows.map((row, i) => {
          const required = at(elements, row, 'Required') !== false;
          return <td key={i} className={required ? undefined : 'ms-row-off'} title={String(at(elements, row, 'Model')) + (at(elements, row, 'Age at phase end') == null ? '' : `; age ${format(Number(at(elements, row, 'Age at phase end')))} ${String(at(elements, row, 'Age unit'))} at phase end`)}>
            <span className="ms-state">{String(at(elements, row, 'State'))}</span>{!required && <span className="ms-sub"> · not required</span>}
            <div>{percent(at(elements, row, 'Working at phase end'))} {String(at(elements, row, 'State')) === 'Off' ? 'not failed' : 'working'}</div>
            <div className="ms-sub">{String(at(elements, row, 'Model'))}</div>
            {elements.columns.includes('Profile') && !['—', null].includes(at(elements, row, 'Profile') as string | null) && at(elements, row, 'Profile') !== at(phases, phases.data[i], 'Profile') && <div className="ms-sub">{String(at(elements, row, 'Profile'))}</div>}
          </td>;
        })}</tr>;
      })}</tbody></table></div>
  </section>;
}
