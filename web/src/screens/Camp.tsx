/** Camp: the party at a glance. Gear, level up and rest close the camp and hand over to play
 * (a screen never opens a screen). */
import { useState, type KeyboardEvent } from "react";
import type { CampMember, CampView } from "../protocol";
import { Bar, Sheet, fraction } from "../ui";
import { Picture } from "../ui/Picture";
import type { ScreenActions } from "./ScreenHost";

function Meter({ kind, text, name }: { kind: "hp" | "mp" | "xp"; text: string; name: string }) {
  const pair = fraction(text);
  if (!pair || pair[1] <= 0) return null;
  return (
    <span className={`camp-meter camp-${kind}`}>
      <span className="label">{kind.toUpperCase()}</span>
      <Bar value={pair[0]} max={pair[1]} kind={kind} label={`${name} ${kind.toUpperCase()}`} />
      <span className="vital-value">{text}</span>
    </span>
  );
}

export function Camp({ view, actions }: { view: CampView; actions: ScreenActions }) {
  const [at, setAt] = useState(0);
  const chosen: CampMember | undefined = view.members[Math.min(at, view.members.length - 1)];
  const close = () => actions.close("camp");
  const rest = () => {
    close();
    actions.rest();
  };
  const open = (what: "gear" | "levelup", member: CampMember) => {
    close();
    actions.command(what, [member.id]);
  };
  const where = [view.when, view.place].filter(Boolean).join(" · ");

  const onKey = (event: KeyboardEvent) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    let handled = true;
    const count = view.members.length;
    if (event.key === "ArrowDown" && count) setAt((at + 1) % count);
    else if (event.key === "ArrowUp" && count) setAt((at - 1 + count) % count);
    else if (event.key === "g" && chosen) open("gear", chosen);
    else if (event.key === "l" && chosen) open("levelup", chosen);
    else if (event.key === "r") rest();
    else handled = false;
    if (handled) event.preventDefault();
  };

  return (
    <Sheet
      title="Camp"
      className="camp-sheet"
      onClose={close}
      onKey={onKey}
      aside={where ? <span className="form-who muted">{where}</span> : undefined}
      footer={
        <>
          <div className="keys">
            <span>
              <kbd>↑</kbd>
              <kbd>↓</kbd> member
            </span>
            <span>
              <kbd>g</kbd> gear
            </span>
            <span>
              <kbd>l</kbd> level up
            </span>
            <span>
              <kbd>r</kbd> rest
            </span>
          </div>
          <button type="button" className="btn btn-quiet" onClick={close}>
            Close
          </button>
          <button type="button" className="btn btn-primary" data-autofocus onClick={rest}>
            Rest
          </button>
        </>
      }
    >
      <ul className="camp-members" aria-label="Party">
        {view.members.map((m, i) => (
          <li
            key={m.id}
            aria-label={m.name}
            className={`camp-member box${i === at ? " chosen" : ""}${m.down ? " down" : ""}`}
            onClick={() => setAt(i)}
          >
            <Picture src={m.picture} name={m.name} size={44} />
            <div className="camp-text">
              <div className="camp-line">
                <span className="camp-name">{m.name}</span>
                <span className="muted">L{m.level}</span>
                {m.down && <span className="camp-down">down</span>}
                {m.points > 0 && <span className="points points-attr">{`${m.points} points`}</span>}
              </div>
              {!m.down && (
                <div className="camp-meters">
                  <Meter kind="hp" text={m.hp} name={m.name} />
                  <Meter kind="mp" text={m.mp} name={m.name} />
                  <Meter kind="xp" text={m.xp} name={m.name} />
                </div>
              )}
            </div>
            <div className="camp-actions">
              <button type="button" className="btn btn-small" aria-label={`Gear for ${m.name}`} onClick={() => open("gear", m)}>
                Gear
              </button>
              <button
                type="button"
                className={`btn btn-small${m.points > 0 ? " btn-glow" : ""}`}
                aria-label={`Level up ${m.name}`}
                onClick={() => open("levelup", m)}
              >
                Level up
              </button>
            </div>
          </li>
        ))}
      </ul>
      {view.usable.length > 0 && <p className="muted camp-usable">{`Usable: ${view.usable.join(", ")}`}</p>}
    </Sheet>
  );
}
