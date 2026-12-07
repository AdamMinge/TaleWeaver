/** Pieces the form screens share. */

/** Picture sizes: a thumbnail on a list row, a card in the detail region. */
export const THUMB = 36;
export const CARD = 140;

/** Whose view this is: one pressed button per member, when there's more than one. */
export function MemberPicker({
  label,
  members,
  member,
  disabled,
  onPick,
}: {
  label: string;
  members: [string, string][];
  member: string;
  disabled: boolean;
  onPick: (id: string) => void;
}) {
  if (members.length < 2) return null;
  return (
    <div className="member-picker" role="group" aria-label={label}>
      <span className="label">{label}</span>
      {members.map(([id, name]) => (
        <button
          key={id}
          type="button"
          className="btn btn-small"
          aria-pressed={id === member}
          disabled={disabled}
          onClick={() => id !== member && onPick(id)}
        >
          {name}
        </button>
      ))}
    </div>
  );
}

/** The next member's id, round the party; null when there's no one else. */
export function nextMember(members: [string, string][], member: string, by: 1 | -1): string | null {
  const ids = members.map(([id]) => id);
  if (ids.length < 2) return null;
  const at = ids.indexOf(member);
  return ids[(at + by + ids.length) % ids.length] ?? null;
}
