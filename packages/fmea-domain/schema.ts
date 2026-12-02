export const kinds = ['DFMEA', 'PFMEA', 'SupFMEA', 'SwFMEA', 'PFD', 'CP'] as const;
export type Kind = typeof kinds[number];
export type Group = 'scope' | 'technical' | 'criticality' | 'actions';
export type Field = { key: string; label: string; short?: string; group: Group; ref: string; width?: number; options?: string[]; hint?: string };
export const kindNames: Record<Kind, string> = { DFMEA: 'Design FMEA', PFMEA: 'Process FMEA', SupFMEA: 'Supportability FMEA', SwFMEA: 'Software FMEA', PFD: 'Process flow', CP: 'Control plan' };
export const kindRefs: Record<Kind, string> = { DFMEA: '§6', PFMEA: '§9', SupFMEA: '§7', SwFMEA: '§8', PFD: 'Appendix H', CP: 'Appendix K' };
const f = (key: string, label: string, group: Group, ref: string, extra: Partial<Field> = {}): Field => ({ key, label, group, ref, ...extra });
const scale = ['', '1', '2', '3', '4', '5'];
const ident = (section: string): Field[] => [
  f('item', 'Item nomenclature', 'scope', section + '.3.1', { width: 175 }),
  f('itemId', 'Item identification', 'scope', section + '.3.1.1', { width: 130 }),
  f('function', 'Function', 'scope', section + '.3.2', { width: 225 }),
  f('requirement', 'Requirement / performance parameter', 'scope', section + '.3.2', { width: 220 }),
  f('operatingMode', 'Operating mode / mission phase', 'scope', section === '8' ? '8.3.2.1' : section + '.3.3', { width: 165 }),
];
const effects = (ref: string): Field[] => [
  f('localEffect', 'Local effect', 'technical', ref + '.1', { width: 210 }),
  f('nextEffect', 'Next-level effect', 'technical', ref + '.2', { width: 210 }),
  f('endEffect', 'End effect (pre-compensation)', 'technical', ref + '.3', { width: 230 }),
];
const scores = (section: string, discovery = true): Field[] => [
  f('severity', 'Severity', 'criticality', section + '.4.1', { short: 'S', width: 65, options: scale, hint: '1–5; assess the most serious effect after evaluating compensating provisions.' }),
  f('occurrence', 'Occurrence', 'criticality', section + '.4.2', { short: 'O', width: 65, options: scale }),
  ...(discovery ? [f('discovery', 'Discovery', 'criticality', section + '.4.3', { short: 'D', width: 65, options: scale, hint: 'Development or process discovery; distinct from detection in service.' })] : []),
  f('ratingBasis', 'Rating rationale / assessment period', 'criticality', section + '.4', { width: 240 }),
];
const actionFields = (section: string): Field[] => [
  f('action', 'Recommended action', 'actions', section + '.5.1', { width: 260 }),
  f('owner', 'Responsible person', 'actions', section + '.5', { width: 140 }),
  f('dueDate', 'Target completion date', 'actions', section + '.5', { width: 150 }),
  f('actionsTaken', 'Actions taken / verification evidence', 'actions', section + '.5.3', { width: 250 }),
  f('revisedSeverity', 'Revised severity', 'actions', section + '.5.4', { short: 'New S', width: 75, options: scale }),
  f('revisedOccurrence', 'Revised occurrence', 'actions', section + '.5.4', { short: 'New O', width: 75, options: scale }),
  ...(section !== '8' ? [f('revisedDiscovery', 'Revised discovery', 'actions', section + '.5.4', { short: 'New D', width: 75, options: scale })] : []),
  f('status', 'Action status', 'actions', 'Application workflow', { width: 140, options: ['Open', 'In progress', 'Ready for review', 'Closed'] }),
];
export const fields: Record<Kind, Field[]> = {
  DFMEA: [
    ...ident('6'), f('failureMode', 'Failure mode', 'technical', '6.3.4', { width: 220 }), ...effects('6.3.5'),
    f('cause', 'Failure cause / mechanism', 'technical', '6.3.6', { width: 230 }),
    f('specialProduct', 'Potential special product characteristic', 'technical', '6.3.7', { width: 200 }),
    f('maintenance', 'Preliminary maintenance actions', 'technical', '6.3.8', { width: 230 }),
    f('prevention', 'Current design controls (prevention)', 'technical', '6.3.9', { width: 230 }),
    f('discoveryControls', 'Current design controls (discovery)', 'technical', '6.3.10', { width: 230 }),
    f('failureDetection', 'Failure detection methods', 'technical', '6.3.11', { width: 220 }),
    f('compensation', 'Compensating provisions (design / operator)', 'technical', '6.3.12', { width: 230 }),
    f('reevaluatedEffect', 'End effects (reevaluated)', 'technical', '6.3.13', { width: 230 }),
    f('faultIsolation', 'Fault isolation method', 'technical', '6.3.14', { width: 220 }),
    ...scores('6'), ...actionFields('6'),
  ],
  SupFMEA: [
    ...ident('7'), f('functionalFailure', 'Functional failure', 'technical', '7.3.4', { width: 230 }),
    f('failureMode', 'Failure mode', 'technical', '7.3.5', { width: 220 }), ...effects('7.3.6'),
    f('cause', 'Failure cause / mechanism', 'technical', '7.3.7', { width: 230 }),
    f('failureDetection', 'Failure detection methods', 'technical', '7.3.8', { width: 230 }),
    f('faultIsolation', 'Failure / fault isolation methods', 'technical', '7.3.9', { width: 230 }),
    f('failurePrediction', 'Failure prediction method', 'technical', '7.3.10', { width: 230 }),
    f('compensation', 'Compensating provisions', 'technical', '7.3.11', { width: 230 }),
    f('maintenance', 'Preliminary maintenance actions', 'technical', '7.3.12', { width: 230 }),
    f('reevaluatedEffect', 'End effects (reevaluated)', 'technical', '7.3.13', { width: 230 }),
    ...scores('7', false),
    f('failureRate', 'Quantitative failure rate + units', 'criticality', '7.4.2', { width: 220, hint: 'Required for supportability analysis; a qualitative occurrence rank alone is insufficient.' }),
    f('rateSource', 'Failure-rate source / basis', 'criticality', '7.4.2', { width: 220 }),
    f('maintenanceConcept', 'Maintenance concept / analysis level', 'scope', '7.2.3', { width: 230 }),
    f('supportOutput', 'Support analysis recommendations', 'actions', '7.5.2', { width: 250 }),
    f('owner', 'Responsible person', 'actions', '7.5'),
    f('status', 'Delivery status', 'actions', 'Application workflow', { options: ['Open', 'In progress', 'Ready for review', 'Closed'] }),
  ],
  SwFMEA: [
    f('allocation', 'Software allocation', 'scope', 'Project-defined scope', { options: ['', 'Allocated', 'Needs allocation review'], width: 180 }),
    f('allocationBasis', 'Allocation basis / assumptions', 'scope', '8.2.1 / 8.2.4', { width: 280 }),
    ...ident('8'), f('failureMode', 'Failure mode', 'technical', '8.3.3', { width: 220 }), ...effects('8.3.4'),
    f('cause', 'Failure cause / mechanism', 'technical', '8.3.5', { width: 230 }),
    f('existence', 'Existence of failure mode / cause', 'criticality', '8.3.6.1 / C.2', { options: ['', '1', '3', '5'] }),
    f('manifestation', 'Manifestation into a failure', 'criticality', '8.3.6.2 / C.2', { options: ['', '1', '3', '5'] }),
    f('prevention', 'Current design controls (prevention)', 'technical', '8.3.6.3', { width: 230 }),
    f('preventionValue', 'Prevention controls rating', 'criticality', 'C.2', { options: ['', '1', '3', '5'] }),
    f('discoveryControls', 'Current detection controls', 'technical', '8.3.6.4', { width: 230 }),
    f('detectionValue', 'Detection controls rating', 'criticality', 'C.2', { options: ['', '1', '5'] }),
    f('failureDetection', 'Failure detection methods', 'technical', '8.3.7', { width: 230 }),
    f('compensation', 'Compensating provisions', 'technical', '8.3.8', { width: 230 }),
    f('reevaluatedEffect', 'End effects (reevaluated)', 'technical', '8.3.9', { width: 230 }),
    f('faultIsolation', 'Fault isolation method', 'technical', '8.3.10', { width: 220 }),
    ...scores('8', false),
    f('occurrenceMapping', 'Approved mapping to SO occurrence rank', 'criticality', '4.1.1.4 / 8.4.2 / C.2', { width: 250, hint: 'C.2 calculates a product / 4 that can exceed 5; document a project-approved mapping before classifying risk.' }),
    ...actionFields('8'),
  ],
  PFMEA: [
    f('itemId', 'Item (operation sequence number)', 'scope', '9.3.1', { short: 'Operation', width: 130 }),
    f('function', 'Function (operation description)', 'scope', '9.3.2', { width: 240 }),
    f('requirement', 'Requirement', 'scope', '9.3.3', { width: 240 }),
    f('specialProduct', 'Special product characteristic', 'technical', '9.3.4', { width: 210 }),
    f('failureMode', 'Failure mode', 'technical', '9.3.5', { width: 220 }),
    f('processEffect', 'Process effect', 'technical', '9.3.6', { width: 220 }),
    f('endEffect', 'Product effect', 'technical', '9.3.6 / J.1.2', { width: 230 }),
    f('cause', 'Cause of failure', 'technical', '9.3.7', { width: 230 }),
    f('specialProcess', 'Special process characteristic', 'technical', '9.3.8', { width: 220 }),
    f('maintenance', 'Preliminary maintenance actions', 'technical', '9.3.9', { width: 230 }),
    f('prevention', 'Process controls (prevention)', 'technical', '9.3.10', { width: 230 }),
    f('discoveryControls', 'Process controls (discovery)', 'technical', '9.3.11', { width: 230 }),
    f('compensation', 'Compensating provisions (equipment / operator)', 'technical', '9.3.12', { width: 240 }),
    f('reevaluatedEffect', 'End effects (reevaluated)', 'technical', '9.3.13', { width: 230 }),
    ...scores('9'), ...actionFields('9'),
  ],
  PFD: [
    f('itemId', 'Operation sequence number', 'scope', 'H.1 / J.2.1', { width: 150 }),
    f('function', 'Operation description', 'scope', 'H.1 / J.2.1', { width: 260 }),
    f('requirement', 'Product / process requirements (outputs)', 'technical', 'H.1 / J.2.1', { width: 260, hint: 'Enter one distinct requirement per line. Related process and control-plan rows appear automatically. Shift+Enter adds a line in the table.' }),
    f('specialProduct', 'Special product characteristics', 'technical', 'J.1.1 / J.2.1', { width: 240 }),
    f('processInputs', 'Process characteristics (inputs)', 'technical', 'J.2.1', { width: 250 }),
    f('specialProcess', 'Special process characteristics', 'technical', 'J.2.1', { width: 240 }),
    f('owner', 'Responsible person', 'actions', 'Application workflow'),
  ],
  CP: [
    f('itemId', 'Operation sequence number', 'scope', 'J.2.2 / K.1', { width: 150 }),
    f('function', 'Operation description', 'scope', 'J.2.2 / K.1', { width: 240 }),
    f('equipment', 'Machine / device / jig / tool', 'scope', 'J.2.2 / K.1', { width: 220 }),
    f('productCharacteristic', 'Product characteristic', 'technical', 'J.2.2 / K.1', { width: 230 }),
    f('processCharacteristic', 'Process characteristic', 'technical', 'J.2.2 / K.1', { width: 230 }),
    f('classification', 'Special characteristic classification', 'technical', 'J.2.3 / K.1', { width: 210 }),
    f('specification', 'Specification / tolerance', 'technical', 'K.1', { width: 220 }),
    f('measurement', 'Evaluation / measurement technique', 'technical', 'J.2.3 / K.1', { width: 250 }),
    f('sampleSize', 'Sample size', 'technical', 'K.1', { width: 140 }),
    f('frequency', 'Sample frequency', 'technical', 'K.1', { width: 180 }),
    f('controlMethod', 'Control method', 'technical', 'J.2.3 / K.1', { width: 250 }),
    f('reactionPlan', 'Reaction plan', 'actions', 'K.1', { width: 250 }),
    f('owner', 'Responsible person', 'actions', 'K.1'),
  ],
};
export type Row = { id: string; kind: Kind; values: Record<string, string>; fieldVersions: Record<string, number>; revision: number; evidenceIds: string[]; familyId?: string; autoCreated?: boolean; localFields?: string[]; unsharedFields?: string[]; inheritedFields?: string[]; requirementSource?: string; requirementIndex?: number; requirementId?: string; requirements?: { id: string; value: string }[]; retired?: boolean };
export type CellRef = { rowId: string; field: string; line?: number };
export type SharedField = { id: string; cells: CellRef[] };
export type Mapping = { from: string; to: string; mode: 'copy' | 'review' | 'context'; ref: string; note: string };
export type Link = { id: string; sourceId: string; targetId: string; sourceRevision: number; snapshot: Record<string,string>; mapping: Mapping[]; rationale: string; createdAt: string; reviewedBy: string; reviewPending: boolean; transferId?: string; requirementIndex?: number; automatic?: boolean };
export type Evidence = { id: string; title: string; type: string; reference: string; summary: string; items: string[]; version: string; source?: { workspace?: string; ownerKind?: 'part' | 'system'; scope?: Record<string,string>; runId: string; partId: string; model: string; inputRevision: number; rowId: string; requirement: string; failureMode: string } };
export type Event = { id: string; revision: number; author: string; principal: string; at: string; description: string; rowId?: string; changes: { field: string; before: string; after: string }[]; commandId: string };
export type Workspace = { revision: number; rows: Row[]; links: Link[]; events: Event[]; evidence: Evidence[]; syncVersion?: number; exampleVersion?: number; softwareExampleVersion?: number; sharedFields?: SharedField[]; baselines: { id: string; name: string; revision: number; author: string; at: string }[] };
export const getField = (kind: Kind, key: string) => fields[kind].find(f => f.key === key);

// Figure E1, p.113, sampled cell by cell and visually checked; S ascending.
const sod = ['LLLLLLLLLLLLLLMLLLLMLLLMM', 'LLLLLLLLLMLLLLMLLLMMLLMMM', 'LLLLLLLLMMLLMMMLMMMMMMMMH', 'LLLLLLMMMHMMMHHMMHHHMMHHH', 'LMMMHMMMHHMMHHHMHHHHMHHHH'];
const so = ['LLLLL', 'LLMMM', 'MMMMH', 'MMHHH', 'MHHHH'];
export type Risk = 'High' | 'Medium' | 'Low' | 'Unrated';
export function criticality(row: Row, revised = false): Risk {
  if (row.kind === 'PFD' || row.kind === 'CP') return 'Unrated';
  const v = row.values;
  if (row.kind === 'SwFMEA' && !v.occurrenceMapping) return 'Unrated';
  const s = Number(v[revised ? 'revisedSeverity' : 'severity']);
  const o = Number(v[revised ? 'revisedOccurrence' : 'occurrence']);
  const d = Number(v[revised ? 'revisedDiscovery' : 'discovery']);
  if (![s,o].every(n => Number.isInteger(n) && n >= 1 && n <= 5)) return 'Unrated';
  const useSod = row.kind === 'DFMEA' || row.kind === 'PFMEA';
  if (useSod && (!Number.isInteger(d) || d < 1 || d > 5)) return 'Unrated';
  const cell = useSod ? sod[s-1][(o-1)*5+d-1] : so[s-1][o-1];
  return ({ H: 'High', M: 'Medium', L: 'Low' } as const)[cell as 'H'|'M'|'L'];
}
export function softwareOccurrence(row: Row): number | null {
  const values = ['existence','manifestation','preventionValue','detectionValue'].map(k => Number(row.values[k]));
  return values.every(Boolean) ? values.reduce((a,b)=>a*b,1)/4 : null;
}
export const primaryKeys: Record<Kind, string[]> = {
  DFMEA: ['item','failureMode','endEffect','severity','occurrence','discovery'],
  PFMEA: ['itemId','failureMode','endEffect','severity','occurrence','discovery'],
  SupFMEA: ['item','functionalFailure','failureMode','endEffect','maintenance','severity','occurrence'],
  SwFMEA: ['item','failureMode','endEffect','cause','severity','occurrence'],
  PFD: ['itemId','function','requirement','specialProduct','processInputs'],
  CP: ['itemId','function','productCharacteristic','measurement','controlMethod','reactionPlan'],
};
export function mappingFor(source: Kind, target: Kind): Mapping[] {
  const m = (from: string, to: string, mode: Mapping['mode'], ref: string, note: string): Mapping => ({ from,to,mode,ref,note });
  if (source === 'DFMEA' && target === 'PFMEA') return [
    m('endEffect','endEffect','copy','J.1.2(1)','End effects become product effects; assess process effects separately.'),
    m('cause','failureMode','review','J.1.2(2)','Translate the design deficiency into a process failure mode.'),
    m('specialProduct','specialProduct','copy','J.1.2(3)','Carry forward the special product characteristic.'),
    m('maintenance','cause','review','J.1.2(4)','Consider the maintenance action when defining process causes.'),
    m('severity','severity','context','J.1.2(5)','Use design severity as context; select process severity after assessing both effects.'),
  ];
  if (source === 'DFMEA' && target === 'SupFMEA') return [
    ...['item','itemId','function','requirement','operatingMode'].map((k,i)=>m(k,k,'copy','J.1.3('+(i < 2 ? i+1 : i < 4 ? 3 : 4)+')','Confirm applicability at the maintenance analysis level.')),
    m('failureMode','functionalFailure','review','J.1.3(5)','Decide whether this represents a functional failure at the maintenance level.'),
    m('failureMode','failureMode','review','J.1.3(5)','Translate into the in-service failure mode where applicable.'),
    ...['localEffect','nextEffect','endEffect'].map(k=>m(k,k,'copy','J.1.3(6)','Preserve the effect and verify the indenture level.')),
    m('maintenance','maintenance','copy','J.1.3(7)','Carry forward preliminary maintenance actions.'),
    m('compensation','compensation','review','J.1.3(8)','Judge whether the provision remains applicable in service.'),
  ];
  if (source === 'DFMEA' && target === 'PFD') return [
    m('requirement','requirement','review','J.1.1(1)','Translate product requirements into process outputs.'),
    m('cause','requirement','context','J.1.1(2)','Consider product characteristics in the cause when establishing outputs.'),
    m('specialProduct','specialProduct','copy','J.1.1(3)','Carry forward special product characteristics.'),
    m('maintenance','processInputs','context','J.1.1(4)','Review maintenance-related process inputs; the prose references PFMEA here.'),
  ];
  if (source === 'PFD' && target === 'PFMEA') return [
    ...['itemId','function','requirement','specialProduct'].map((k,i)=>m(k,k,'copy','J.2.1('+(i+1)+')',k === 'requirement' ? 'One requirement per target row.' : 'Copy from the process flow.')),
    m('processInputs','cause','review','J.2.1(5)','Derive failure causes from the process inputs.'),
    m('specialProcess','specialProcess','review','J.2.1(6)','Select relevant special process characteristics.'),
  ];
  if (source === 'PFD' && target === 'CP') return [
    m('itemId','itemId','copy','J.2.2(1)','Preserve the operation sequence number.'),
    m('function','function','copy','J.2.2(2)','Preserve the operation description.'),
    m('function','equipment','review','J.2.2(3)','Extract the equipment used in this operation.'),
    m('requirement','productCharacteristic','copy','J.2.2(4)','One product characteristic per target row.'),
    m('specialProduct','classification','copy','J.2.2(5)','Align classification with the product characteristic.'),
    m('processInputs','processCharacteristic','review','J.2.2(6)','Select the relevant process characteristics.'),
    m('specialProcess','classification','context','J.2.2(7)','Include applicable process classification after review.'),
  ];
  if (source === 'PFMEA' && target === 'CP') return [
    m('itemId','itemId','copy','J.2.2 / J.2.3','Maintain the shared PFD operation identifier.'),
    m('function','function','copy','J.2.2 / J.2.3','Maintain the operation description.'),
    m('specialProduct','classification','review','J.2.3(1)','Convert product characteristics to the applicable classification.'),
    m('specialProcess','classification','review','J.2.3(2)','Convert process characteristics to the applicable classification.'),
    m('discoveryControls','measurement','review','J.2.3(3,5)','Translate discovery controls into a measurement technique.'),
    m('prevention','controlMethod','review','J.2.3(4)','Translate prevention controls into the control method.'),
    m('discoveryControls','controlMethod','review','J.2.3(3,5)','Translate discovery controls into the control method as well as measurement.'),
  ];
  if (source === 'DFMEA' && target === 'SwFMEA') return [
    m('function','function','review','§8 preparation; project-defined link','Review software scope; Appendix J does not prescribe a DFMEA-to-SwFMEA copy map.'),
    m('requirement','requirement','review','§8 preparation; project-defined link','Allocate the requirement to a software function.'),
    m('endEffect','endEffect','context','§8 preparation; project-defined link','Use system effects as context; perform a software-specific analysis.'),
  ];
  return [];
}
export function isStale(link: Link, rows: Row[]) {
  const source=rows.find(r=>r.id===link.sourceId);
  return !source || link.mapping.some(m=>(source.values[m.from] || '') !== (link.snapshot[m.from] || ''));
}

/** Use the same mappings as synchronization so Focus views cannot omit linked fields. */
export function columnConnections(kind: Kind) {
  const connected: Record<string, { shared: Kind[]; inputFrom: Kind[]; inputTo: Kind[] }> = {};
  for (const source of kinds) for (const target of kinds) {
    if (source !== kind && target !== kind) continue;
    for (const mapping of mappingFor(source, target)) {
      if (mapping.mode === 'context') continue;
      const outgoing = source === kind;
      const key = outgoing ? mapping.from : mapping.to;
      const peer = outgoing ? target : source;
      const entry = connected[key] ||= { shared: [], inputFrom: [], inputTo: [] };
      const peers = mapping.mode === 'copy' ? entry.shared : outgoing ? entry.inputTo : entry.inputFrom;
      if (!peers.includes(peer)) peers.push(peer);
    }
  }
  return connected;
}

export function focusFields(kind: Kind): Field[] {
  const included = new Set([...primaryKeys[kind], ...Object.keys(columnConnections(kind))]);
  return fields[kind].filter(field => included.has(field.key));
}
