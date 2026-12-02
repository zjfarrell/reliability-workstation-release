import { useMemo, useState } from 'react';
import { ArrowUpRight, ChevronRight, GitBranch } from 'lucide-react';
import type { Event, Workspace } from '../../packages/fmea-domain/schema';
import { groupRevisionChanges, type RecordDiff } from '../../packages/fmea-domain/revision-diff';
import styles from './RevisionHistory.module.css';

type HistoryProps = {
  events: Event[];
  baselines: Workspace['baselines'];
  openRevision: (revision: number) => void;
};

const timestamp = new Intl.DateTimeFormat(undefined, {
  year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
});

const changeCount = (count: number) => count + (count === 1 ? ' change' : ' changes');

function RecordChanges({ group, initiallyOpen }: { group: RecordDiff; initiallyOpen: boolean }) {
  const [open, setOpen] = useState(initiallyOpen);
  return (
    <section className={styles.group}>
      <button className={styles.groupButton} aria-expanded={open} onClick={() => setOpen(!open)}>
        <ChevronRight size={13} className={open ? styles.expanded : undefined} aria-hidden="true" />
        <strong>{group.recordId || 'Revision details'}</strong>
        <span className={styles.groupCount}>{changeCount(group.fields.length)}</span>
      </button>
      {open && group.fields.map(({ field, before, after }, index) => (
        <div className={styles.field} key={index}>
          <div className={styles.fieldName}>{field}</div>
          {before !== '' && <div className={styles.removed}>
            <span aria-label="Removed">−</span><code>{before}</code>
          </div>}
          {after !== '' && <div className={styles.added}>
            <span aria-label="Added">+</span><code>{after}</code>
          </div>}
        </div>
      ))}
    </section>
  );
}

function Revision({ event, openRevision }: { event: Event; openRevision: HistoryProps['openRevision'] }) {
  const [open, setOpen] = useState(false);
  const groups = useMemo(() => groupRevisionChanges(event.changes), [event.changes]);
  const changeTotal = groups.reduce((sum, group) => sum + group.fields.length, 0);
  const detailsId = 'revision-diff-' + event.revision;

  return (
    <li className={styles.revision}>
      <div className={styles.row}>
        <button className={styles.summary} aria-controls={detailsId} aria-expanded={open}
          onClick={() => setOpen(!open)}>
          <ChevronRight size={14} className={open ? styles.expanded : undefined} aria-hidden="true" />
          <code className={styles.revisionId}>r{event.revision}</code>
          <span className={styles.description}>{event.description}</span>
          <span className={styles.total}>{changeCount(changeTotal)}</span>
          <span className={styles.author}>{event.author}</span>
          <time dateTime={event.at}>{timestamp.format(new Date(event.at))}</time>
        </button>
        <button className={styles.snapshot} aria-label={'Open snapshot r' + event.revision}
          onClick={() => openRevision(event.revision)}>
          Snapshot <ArrowUpRight size={12} aria-hidden="true" />
        </button>
      </div>
      <div id={detailsId} hidden={!open} className={styles.diff}>
        {open && (groups.length ? groups.map(group => (
          <RecordChanges key={group.recordId || 'revision-details'} group={group}
            initiallyOpen={groups.length === 1 || changeTotal <= 8} />
        )) : <p className={styles.empty}>No field changes in this revision.</p>)}
      </div>
    </li>
  );
}

export default function RevisionHistory({ events, baselines, openRevision }: HistoryProps) {
  return (
    <div className={'content-page ' + styles.history}>
      <section className={styles.baselines}>
        <h3 className="section-heading"><GitBranch size={14} aria-hidden="true" />
          Named baselines <span>{baselines.length}</span>
        </h3>
        {baselines.length ? baselines.map(baseline => (
          <button key={baseline.id} className={styles.baseline} onClick={() => openRevision(baseline.revision)}>
            <code className={styles.revisionId}>r{baseline.revision}</code>
            <strong>{baseline.name}</strong><span>{baseline.author}</span>
            <ArrowUpRight size={13} aria-hidden="true" />
          </button>
        )) : <p className={styles.empty}>No named baselines.</p>}
      </section>
      <div className={styles.log}>
        <h2>Revisions <span>{events.length}</span></h2>
        {events.length ? <ol className={styles.revisions} reversed>
          {events.slice().reverse().map(event => (
            <Revision key={event.id} event={event} openRevision={openRevision} />
          ))}
        </ol> : <p className={styles.empty}>No recorded changes.</p>}
      </div>
    </div>
  );
}
