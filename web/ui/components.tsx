import {useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes} from 'react';
import {ChevronDown, ChevronRight, MoreHorizontal} from 'lucide-react';

const cx = (...names: (string | false | undefined)[]) => names.filter(Boolean).join(' ');

/* Actions */

export type ButtonVariant = 'primary' | 'secondary' | 'danger' | 'ghost';
/** Every action is a Button. One size; the variant says how important it is. */
export function Button({variant = 'secondary', icon, className, children, type = 'button', ...props}: ButtonHTMLAttributes<HTMLButtonElement> & {variant?: ButtonVariant; icon?: ReactNode}) {
  return <button type={type} className={cx('ui-button', 'ui-button-' + variant, className)} {...props}>{icon}{children}</button>;
}

/** A square button with only an icon. `label` is required because nothing else names it. */
export function IconButton({label, icon, className, type = 'button', ...props}: Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'children'> & {label: string; icon: ReactNode}) {
  return <button type={type} className={cx('ui-button', 'ui-button-secondary', 'ui-icon-button', className)} aria-label={label} title={label} {...props}>{icon}</button>;
}

/** Navigates to another record. Looks like a link, not an action. */
export function RecordLink({className, type = 'button', ...props}: ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type={type} className={cx('ui-record-link', className)} {...props}/>;
}

export type MenuItem = {label: string; onSelect: () => void; disabled?: boolean; danger?: boolean};
/** Related actions behind one button: "⋯" for row actions, or a labelled button such as "New dataset". */
export function Menu({label, items, text, align = 'end'}: {label: string; items: MenuItem[]; text?: string; align?: 'start' | 'end'}) {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState<{top: number; left?: number; right?: number}>();
  const root = useRef<HTMLDivElement>(null);
  const id = useId();
  useEffect(() => {
    if (!open) return;
    const outside = (event: MouseEvent) => {if (!root.current?.contains(event.target as Node)) setOpen(false);};
    const key = (event: KeyboardEvent) => {if (event.key === 'Escape') setOpen(false);};
    const dismiss = () => setOpen(false);
    document.addEventListener('mousedown', outside);
    document.addEventListener('keydown', key);
    document.addEventListener('scroll', dismiss, true);
    window.addEventListener('resize', dismiss);
    root.current?.querySelector<HTMLButtonElement>('[role=menuitem]:not(:disabled)')?.focus();
    return () => {document.removeEventListener('mousedown', outside); document.removeEventListener('keydown', key); document.removeEventListener('scroll', dismiss, true); window.removeEventListener('resize', dismiss);};
  }, [open]);
  if (!items.length) return null;
  const toggle = (element: HTMLButtonElement) => {
    const box = element.getBoundingClientRect();
    setPosition(align === 'start' ? {top: box.bottom + 4, left: box.left} : {top: box.bottom + 4, right: window.innerWidth - box.right});
    setOpen(value => !value);
  };
  const triggerProps = {'aria-haspopup': 'menu' as const, 'aria-expanded': open, 'aria-controls': open ? id : undefined};
  return <div className="ui-menu" ref={root} onClick={event => event.stopPropagation()}>
    {text
      ? <Button {...triggerProps} onClick={event => toggle(event.currentTarget)}>{text}<ChevronDown size={14} aria-hidden/></Button>
      : <IconButton {...triggerProps} label={label} icon={<MoreHorizontal size={16} aria-hidden/>} onClick={event => toggle(event.currentTarget)}/>}
    {open && <div className="ui-menu-list" role="menu" id={id} aria-label={label} style={position} onKeyDown={event => {
      if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const entries = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('[role=menuitem]:not(:disabled)')];
      const index = entries.indexOf(document.activeElement as HTMLButtonElement);
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? entries.length - 1 : (index + (event.key === 'ArrowDown' ? 1 : entries.length - 1)) % entries.length;
      entries[next]?.focus();
    }}>
      {items.map(item => <button key={item.label} type="button" role="menuitem" className={cx('ui-menu-item', item.danger && 'ui-menu-item-danger')} disabled={item.disabled} onClick={() => {setOpen(false); item.onSelect();}}>{item.label}</button>)}
    </div>}
  </div>;
}

/* Forms */

/** Label, control, help and error in one consistent block. */
export function Field({label, hint, error, children, inline = false}: {label: string; hint?: ReactNode; error?: string; children: ReactNode; inline?: boolean}) {
  return <label className={cx('ui-field', inline && 'ui-field-inline', error && 'ui-field-invalid')}>
    <span className="ui-field-label">{label}</span>
    {children}
    {hint && !error && <span className="ui-field-hint">{hint}</span>}
    {error && <span className="ui-field-error" role="alert">{error}</span>}
  </label>;
}

export function TextInput({className, ...props}: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={cx('ui-control', className)} {...props}/>;
}

export function TextArea({className, ...props}: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={cx('ui-control', 'ui-textarea', className)} {...props}/>;
}

export function Select({className, options, ...props}: SelectHTMLAttributes<HTMLSelectElement> & {options: (string | {value: string; label: string})[]}) {
  return <select className={cx('ui-control', 'ui-select', className)} {...props}>
    {options.map(option => typeof option === 'string' ? <option key={option}>{option}</option> : <option key={option.value} value={option.value}>{option.label}</option>)}
  </select>;
}

export function Checkbox({label, className, ...props}: Omit<InputHTMLAttributes<HTMLInputElement>, 'type'> & {label: ReactNode}) {
  return <label className={cx('ui-checkbox', className)}><input type="checkbox" {...props}/><span>{label}</span></label>;
}

/* Structure */

export type TabItem<T extends string> = {id: T; label: string; count?: number};
/** Switches between views of the same thing. Not for actions. */
export function Tabs<T extends string>({label, items, value, onChange, size = 'md'}: {label: string; items: TabItem<T>[]; value: T; onChange: (id: T) => void; size?: 'md' | 'sm'}) {
  return <nav className={cx('ui-tabs', size === 'sm' && 'ui-tabs-sm')} aria-label={label}>
    {items.map(item => <button key={item.id} type="button" className={cx('ui-tab', item.id === value && 'ui-tab-active')} aria-current={item.id === value ? 'page' : undefined} onClick={() => onChange(item.id)}>
      {item.label}{item.count !== undefined && <span className="ui-tab-count" aria-hidden>{item.count}</span>}
    </button>)}
  </nav>;
}

/** A titled section with optional actions on the right. */
export function Panel({title, description, actions, children, flush = false}: {title?: string; description?: ReactNode; actions?: ReactNode; children: ReactNode; flush?: boolean}) {
  return <section className={cx('ui-panel', flush && 'ui-panel-flush')} aria-label={title}>
    {(title || actions) && <header className="ui-panel-header">
      <div>{title && <h2 className="ui-panel-title">{title}</h2>}{description && <p className="ui-panel-description">{description}</p>}</div>
      {actions && <div className="ui-actions">{actions}</div>}
    </header>}
    <div className="ui-panel-body">{children}</div>
  </section>;
}

/** A row of buttons with consistent spacing. */
export function Actions({children, align = 'start'}: {children: ReactNode; align?: 'start' | 'end'}) {
  return <div className={cx('ui-actions', align === 'end' && 'ui-actions-end')}>{children}</div>;
}

export type Tone = 'neutral' | 'info' | 'success' | 'warning' | 'danger';
export function Banner({tone = 'info', title, children, action}: {tone?: Exclude<Tone, 'neutral'>; title?: string; children?: ReactNode; action?: ReactNode}) {
  return <div className={cx('ui-banner', 'ui-tone-' + tone)} role={tone === 'danger' ? 'alert' : 'status'}>
    <div>{title && <strong>{title}</strong>}{children && <div>{children}</div>}</div>
    {action}
  </div>;
}

/** A short status label, such as "High", "Saved" or "Inputs changed". */
export function Badge({tone = 'neutral', children}: {tone?: Tone; children: ReactNode}) {
  return <span className={cx('ui-badge', 'ui-tone-' + tone)}>{children}</span>;
}

export function EmptyState({title, children, action}: {title: string; children?: ReactNode; action?: ReactNode}) {
  return <div className="ui-empty"><strong>{title}</strong>{children && <p>{children}</p>}{action}</div>;
}

/** A clickable summary figure that opens more detail. */
export function Stat({label, value, detail, onOpen}: {label: string; value: ReactNode; detail?: ReactNode; onOpen?: () => void}) {
  const body = <><span className="ui-stat-label">{label}</span><strong className="ui-stat-value">{value}</strong>{detail && <span className="ui-stat-detail">{detail}</span>}</>;
  return onOpen ? <button type="button" className="ui-stat ui-stat-link" onClick={onOpen}>{body}<ChevronRight className="ui-stat-chevron" size={16} aria-hidden/></button> : <div className="ui-stat">{body}</div>;
}

export type Column<T> = {key: string; header: string; cell: (row: T) => ReactNode; align?: 'start' | 'end'; width?: string};
/** A data table. Rows with `onOpen` are clickable and keyboard reachable through their first cell. */
export function DataTable<T>({label, columns, rows, rowKey, onOpen, actions, empty}: {label: string; columns: Column<T>[]; rows: T[]; rowKey: (row: T) => string; onOpen?: (row: T) => void; actions?: (row: T) => ReactNode; empty?: ReactNode}) {
  if (!rows.length && empty) return <>{empty}</>;
  return <div className="ui-table-wrap"><table className="ui-table" aria-label={label}>
    <thead><tr>{columns.map(column => <th key={column.key} style={{width: column.width, textAlign: column.align === 'end' ? 'right' : undefined}}>{column.header}</th>)}{(actions || onOpen) && <th><span className="ui-visually-hidden">Actions</span></th>}</tr></thead>
    <tbody>{rows.map(row => <tr key={rowKey(row)} className={cx(onOpen && 'ui-row-link')} onClick={onOpen ? () => onOpen(row) : undefined}>
      {columns.map((column, index) => <td key={column.key} style={{textAlign: column.align === 'end' ? 'right' : undefined}}>
        {index === 0 && onOpen ? <button type="button" className="ui-row-open" onClick={event => {event.stopPropagation(); onOpen(row);}}>{column.cell(row)}</button> : column.cell(row)}
      </td>)}
      {(actions || onOpen) && <td className="ui-row-actions">{actions && <span className="ui-row-action-group" onClick={event => event.stopPropagation()}>{actions(row)}</span>}{onOpen && <ChevronRight className="ui-row-chevron" size={16} aria-hidden/>}</td>}
    </tr>)}</tbody>
  </table></div>;
}

/** A collapsible section. The summary line says what is inside while it is closed. */
export function Disclosure({title, summary, defaultOpen = false, children}: {title: string; summary?: ReactNode; defaultOpen?: boolean; children: ReactNode}) {
  return <details className="ui-disclosure" open={defaultOpen || undefined}>
    <summary><ChevronRight className="ui-disclosure-icon" size={14} aria-hidden/><span className="ui-disclosure-title">{title}</span>{summary && <span className="ui-disclosure-summary">{summary}</span>}</summary>
    <div className="ui-disclosure-body">{children}</div>
  </details>;
}

/** An on/off choice shown as a chip, such as one distribution among several to fit. */
export function ToggleChip({pressed, onChange, children, disabled}: {pressed: boolean; onChange: (pressed: boolean) => void; children: ReactNode; disabled?: boolean}) {
  return <button type="button" className={cx('ui-chip', pressed && 'ui-chip-on')} aria-pressed={pressed} disabled={disabled} onClick={() => onChange(!pressed)}>{children}</button>;
}
