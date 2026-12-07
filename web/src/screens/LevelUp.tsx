/** Level up: stage raises, ranks and abilities, see what they'd change, then save them all at
 * once. The server prices nothing here but checks everything. */
import { useEffect, useState, type KeyboardEvent } from "react";
import type { LevelRow, LevelUpIntent, LevelUpView } from "../protocol";
import type { Screen } from "../play/state";
import { Bar, Rows, Sheet, fraction } from "../ui";
import { MemberPicker, nextMember } from "./parts";
import type { ScreenActions } from "./ScreenHost";

export const LEAVE_FIRST = "Leave without saving? Esc again to leave.";
type Section = "attributes" | "skills" | "abilities";
const SECTIONS: [Section, string][] = [
  ["attributes", "Attributes"],
  ["skills", "Skills"],
  ["abilities", "Abilities"],
];

function staged(view: LevelUpView): boolean {
  return Object.keys(view.raises).length > 0 || Object.keys(view.ranks).length > 0 || view.learn.length > 0;
}

export function LevelUp({
  screen,
  actions,
  reconnecting,
}: {
  screen: Extract<Screen, { kind: "levelup" }>;
  actions: ScreenActions;
  reconnecting: boolean;
}) {
  const { view, waiting, error } = screen;
  const busy = waiting || reconnecting;
  const [leaving, setLeaving] = useState(false);
  useEffect(() => {
    setLeaving(false); // a new answer takes back a half-asked leave
  }, [view]);
  const memberName = new Map(view.members).get(view.member) ?? view.member;
  const planned = staged(view);
  const canSave = !busy && planned && !view.problem;
  const xp = fraction(view.xp);

  const send = (action: LevelUpIntent["action"], change: Partial<LevelUpIntent> = {}) => {
    if (busy) return;
    actions.send("levelup", {
      type: "levelup",
      member: view.member,
      action,
      raises: { ...view.raises },
      ranks: { ...view.ranks },
      learn: [...view.learn],
      ...change,
    });
  };
  const stage = (section: Section, row: LevelRow, by: 1 | -1) => {
    if (busy || (by > 0 && !row.can_add) || (by < 0 && row.staged === 0)) return;
    if (section === "abilities") {
      const learn = view.learn.filter((id) => id !== row.id);
      send("look", { learn: by > 0 ? [...learn, row.id] : learn });
      return;
    }
    const key = section === "attributes" ? "raises" : "ranks";
    const counts: Record<string, number> = { ...view[key] };
    counts[row.id] = Math.max(0, (counts[row.id] ?? 0) + by);
    if (counts[row.id] === 0) delete counts[row.id];
    send("look", { [key]: counts });
  };
  const switchTo = (member: string) => send("look", { member, raises: {}, ranks: {}, learn: [] });
  const leave = () => {
    if (planned && !leaving) setLeaving(true);
    else actions.close("levelup");
  };

  const onKey = (event: KeyboardEvent) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    let handled = true;
    if (event.key === "s" && canSave) send("save");
    else if (event.key === "[" || event.key === "]") {
      const other = nextMember(view.members, view.member, event.key === "]" ? 1 : -1);
      if (other) switchTo(other);
    } else handled = false;
    if (handled) event.preventDefault();
  };

  return (
    <Sheet
      title="Level up"
      className="form-sheet"
      onClose={leave}
      onKey={onKey}
      aside={
        <span className="form-who">
          {memberName} · Level {view.level}
        </span>
      }
      footer={
        <>
          <div className="keys">
            <span>
              <kbd>s</kbd> save
            </span>
            <span>
              <kbd>[</kbd>
              <kbd>]</kbd> member
            </span>
            <span>
              <kbd>Esc</kbd> leave
            </span>
          </div>
          <button type="button" className="btn btn-quiet" onClick={leave}>
            Leave
          </button>
          <button type="button" className="btn btn-primary" disabled={!canSave} onClick={() => send("save")}>
            Save
          </button>
        </>
      }
    >
      <div className="form-top">
        <MemberPicker label="Who" members={view.members} member={view.member} disabled={busy} onPick={switchTo} />
        <div className="vitals">
          <span className="vital vital-xp">
            <span className="label">XP</span>
            {xp && xp[1] > 0 && <Bar value={xp[0]} max={xp[1]} kind="xp" />}
            <span className="vital-value">{view.xp}</span>
          </span>
        </div>
      </div>
      <p className="points-left">
        <span className="label">Points left</span>
        <span className="points points-attr">{`${view.attribute_points} attribute`}</span>
        <span className="points points-skill">{`${view.skill_points} skill`}</span>
        <span className="points points-ability">{`${view.ability_picks} ability`}</span>
      </p>

      <div className="screen-grid">
        {SECTIONS.map(([section, title]) => {
          const rows = view[section];
          const ability = section === "abilities";
          return (
            <section key={section} className="box" role="region" aria-label={title}>
              <h3 className="label">{title}</h3>
              {rows.length === 0 ? (
                <p className="muted">Nothing.</p>
              ) : (
                <ul className="list level-list">
                  {rows.map((row) => (
                    <li key={row.id} className={`list-row level-row${row.staged ? " chosen" : ""}`}>
                      <span className="level-name">
                        <span className="list-name">{row.name}</span>
                        {row.note && <i className="list-sub">{row.note}</i>}
                      </span>
                      <span className="list-side">
                        {!ability && <span className="level-value">{row.value}</span>}
                        <span className="level-staged">{row.staged ? `+${row.staged}` : ""}</span>
                        <span className="stepper">
                          <button
                            type="button"
                            className="btn"
                            aria-label={`${ability ? "Unlearn" : "Lower"} ${row.name}`}
                            disabled={busy || row.staged === 0}
                            onClick={() => stage(section, row, -1)}
                          >
                            −
                          </button>
                          <button
                            type="button"
                            className="btn"
                            aria-label={`${ability ? "Learn" : "Raise"} ${row.name}`}
                            disabled={busy || !row.can_add || (ability && row.staged > 0)}
                            onClick={() => stage(section, row, 1)}
                          >
                            +
                          </button>
                        </span>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          );
        })}
      </div>

      <div className="form-said" aria-live="polite">
        {view.preview.length > 0 && (
          <div className="box compare level-preview">
            <h3 className="label">What changes</h3>
            <Rows rows={view.preview} />
          </div>
        )}
        {view.problem ? (
          <p className="screen-error">{view.problem}</p>
        ) : (
          view.done && <p className="form-done">{view.done}</p>
        )}
        {error && <p className="screen-error">{error}</p>}
        {leaving && <p className="screen-error">{LEAVE_FIRST}</p>}
      </div>
    </Sheet>
  );
}
