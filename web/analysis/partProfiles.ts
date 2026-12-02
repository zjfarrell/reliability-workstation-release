import type {MissionProfile, PartProfile} from '../../services/project-api/store';
import {profileChoices} from './mission';
import type {NodeProfile} from './systemTree';

type Rows = MissionProfile['rows'];

/** The profile's adjustable columns: duty, then each stress channel by name, with its row key and unit. */
export function profileColumns(profile: MissionProfile): {name: string; key: string; unit: string}[] {
  return [{name: 'Duty', key: 'Duty', unit: 'fraction'},
    ...profile.channels.map((channel, i) => ({name: channel.name, key: 'Stress' + (i + 1), unit: channel.custom_unit || channel.unit}))];
}

/** Blocks with each adjusted column scaled then offset; duty stays within 0 to 1. Mirrors the engine's adjusted_profile. */
export function adjustedRows(profile: MissionProfile, adjust: NonNullable<PartProfile['adjust']>): Rows {
  const columns = new Map(profileColumns(profile).map(column => [column.name.toLowerCase(), column.key]));
  return profile.rows.map(row => {
    const next = {...row};
    for (const [name, change] of Object.entries(adjust)) {
      const key = columns.get(name.toLowerCase());
      if (!key) continue;
      const value = row[key] ?? (key === 'Duty' ? 1 : null);
      if (typeof value !== 'number') continue;
      const changed = value * change.scale + change.offset;
      next[key] = key === 'Duty' ? Math.min(1, Math.max(0, changed)) : changed;
    }
    return next;
  });
}

/** A short description of a Part's change to a profile, e.g. "Adjusted · Duty × 1.2" or "Replaced by Hot orbit". */
export function profileChangeLabel(entry: NodeProfile | PartProfile, profiles: MissionProfile[]): string {
  if (entry.replace) {
    const name = typeof entry.replace === 'object' ? entry.replace.name : profileChoices(profiles).find(profile => profile.id === entry.replace)?.name;
    return 'Replaced by ' + (name || 'a missing profile');
  }
  const parts = Object.entries(entry.adjust || {}).filter(([, change]) => change.scale !== 1 || change.offset !== 0)
    .map(([name, change]) => name + (change.scale !== 1 ? ` × ${change.scale}` : '') + (change.offset ? ` ${change.offset > 0 ? '+' : '−'} ${Math.abs(change.offset)}` : ''));
  return 'Adjusted' + (parts.length ? ' · ' + parts.join(', ') : ' · no change');
}

/** The profile a Part runs where a phase uses `profile`: as stated, its adjustment, or its replacement at the latest version. */
export function partProfile(part: {name: string; profiles?: PartProfile[]} | undefined, profile: MissionProfile, library: MissionProfile[]): {profile: MissionProfile; change?: 'adjusted' | 'replaced'} {
  const entry = part?.profiles?.find(candidate => candidate.profile_id === profile.id);
  if (entry?.replace) {
    const replacement = profileChoices(library).find(candidate => candidate.id === entry.replace);
    if (replacement) return {profile: replacement, change: 'replaced'};
  }
  if (entry?.adjust) return {profile: {...profile, id: profile.id + '-' + part!.name.toLowerCase().replace(/[^a-z0-9]+/g, '-'), revision: 1, name: `${profile.name} · ${part!.name}`, rows: adjustedRows(profile, entry.adjust), draft: true}, change: 'adjusted'};
  return {profile};
}
