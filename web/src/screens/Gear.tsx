/** The gear screen: one member's worn slots beside the party's bag. A button acts at once
 * (wear, drink or take off); the server answers with the new view and a story line. */
import { useState, type KeyboardEvent } from "react";
import type { GearIntent, GearLine, GearView, WornLine } from "../protocol";
import type { Screen } from "../play/state";
import { Bar, Rows, Sheet, fraction } from "../ui";
import { Picture } from "../ui/Picture";
import { CARD, MemberPicker, THUMB, nextMember } from "./parts";
import type { ScreenActions } from "./ScreenHost";

type Chosen = { side: "worn"; slot: string } | { side: "bag"; item: string };
const DOING: Record<"wear" | "drink", string> = { wear: "Wear", drink: "Drink" };

function Vital({ kind, text }: { kind: "hp" | "mp"; text: string }) {
  const pair = fraction(text);
  return (
    <span className={`vital vital-${kind}`}>
      <span className="label">{kind.toUpperCase()}</span>
      {pair && pair[1] > 0 && <Bar value={pair[0]} max={pair[1]} kind={kind} />}
      <span className="vital-value">{text}</span>
    </span>
  );
}

function Card({ line, member }: { line: WornLine | GearLine | undefined; member: string }) {
  if (!line) return null;
  const worn = "slot" in line;
  const heading = worn ? "If taken off" : line.action === "drink" ? "If drunk" : "If worn";
  return (
    <section className="box detail" role="region" aria-label={heading}>
      <h3 className="label">
        {heading} · {member}
      </h3>
      {worn && !line.item ? (
        <p className="muted">{line.label}: nothing worn.</p>
      ) : (
        <>
          <Picture src={line.picture} name={line.name} size={CARD} shape="card" />
          <h3>{line.name}</h3>
          {line.about.length > 0 && <Rows rows={line.about} />}
          {line.compare.length > 0 && (
            <div className="compare">
              <Rows rows={line.compare} />
            </div>
          )}
          {!worn && line.note && <p className="muted">{line.note}</p>}
        </>
      )}
    </section>
  );
}

export function Gear({
  screen,
  actions,
  reconnecting,
}: {
  screen: Extract<Screen, { kind: "gear" }>;
  actions: ScreenActions;
  reconnecting: boolean;
}) {
  const { view, waiting, error } = screen;
  const busy = waiting || reconnecting;
  const [picked, setPicked] = useState<Chosen | null>(null);
  const chosen = keep(picked, view);
  const current =
    chosen?.side === "worn"
      ? view.worn.find((w) => w.slot === chosen.slot)
      : chosen?.side === "bag"
        ? view.bag.find((b) => b.item === chosen.item)
        : undefined;
  const memberName = new Map(view.members).get(view.member) ?? view.member;

  const send = (intent: Omit<GearIntent, "type" | "member"> & { member?: string }) => {
    if (busy) return;
    actions.send("gear", { type: "gear", member: view.member, ...intent });
  };
  const takeOff = (line: WornLine) => line.item && send({ action: "take_off", slot: line.slot });
  const use = (line: GearLine) => {
    if (line.action === "wear") send({ action: "wear", item: line.item });
    else if (line.action === "drink") send({ action: "use", item: line.item });
  };
  const close = () => actions.close("gear");
  const lines: Chosen[] = [
    ...view.worn.map((w): Chosen => ({ side: "worn", slot: w.slot })),
    ...view.bag.map((b): Chosen => ({ side: "bag", item: b.item })),
  ];
  const move = (by: 1 | -1) => {
    const at = lines.findIndex((l) => same(l, chosen));
    const next = lines[Math.min(lines.length - 1, Math.max(0, at + by))];
    if (next) setPicked(next);
  };

  const onKey = (event: KeyboardEvent) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.target instanceof HTMLButtonElement && (event.key === "Enter" || event.key === " ")) return;
    let handled = true;
    if (event.key === "Enter" && current) {
      if ("slot" in current) takeOff(current);
      else use(current);
    } else if (event.key === "ArrowDown") move(1);
    else if (event.key === "ArrowUp") move(-1);
    else if (event.key === "[" || event.key === "]") {
      const other = nextMember(view.members, view.member, event.key === "]" ? 1 : -1);
      if (other) send({ action: "look", member: other });
    } else handled = false;
    if (handled) event.preventDefault();
  };

  return (
    <Sheet
      title="Gear"
      className="form-sheet"
      onClose={close}
      onKey={onKey}
      aside={<span className="form-who">{memberName}</span>}
      footer={
        <>
          <div className="keys">
            <span>
              <kbd>↑</kbd>
              <kbd>↓</kbd> choose
            </span>
            <span>
              <kbd>Enter</kbd> wear · drink · take off
            </span>
            <span>
              <kbd>[</kbd>
              <kbd>]</kbd> member
            </span>
          </div>
          <button type="button" className="btn btn-primary" onClick={close}>
            Done
          </button>
        </>
      }
    >
      <div className="form-top">
        <MemberPicker
          label="Whose gear"
          members={view.members}
          member={view.member}
          disabled={busy}
          onPick={(id) => send({ action: "look", member: id })}
        />
        <div className="vitals">
          <Vital kind="hp" text={view.hp} />
          <Vital kind="mp" text={view.mp} />
        </div>
      </div>
      {view.stats.length > 0 && (
        <dl className="stat-line">
          {view.stats.map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      )}

      <div className="screen-grid">
        <section className="box" role="region" aria-label="Worn">
          <h3 className="label">Worn</h3>
          <ul className="list">
            {view.worn.map((line) => {
              const here = chosen?.side === "worn" && chosen.slot === line.slot;
              return (
                <li key={line.slot} className={`list-row pictured${here ? " chosen" : ""}${line.item ? "" : " muted-row"}`}>
                  {line.item ? (
                    <Picture src={line.picture} name={line.name} size={THUMB} />
                  ) : (
                    <span className="picture-blank" style={{ width: THUMB }} aria-hidden="true" />
                  )}
                  <button
                    type="button"
                    className="list-pick"
                    aria-label={`${line.label}: ${line.name || "nothing"}`}
                    aria-current={here ? "true" : undefined}
                    onClick={() => setPicked({ side: "worn", slot: line.slot })}
                  >
                    <span className="list-sub">{line.label}</span>
                    <span className="list-name">{line.name || "—"}</span>
                  </button>
                  {line.item && (
                    <button
                      type="button"
                      className="btn btn-small"
                      aria-label={`Take off ${line.name}`}
                      disabled={busy}
                      onClick={() => takeOff(line)}
                    >
                      Take off
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
        <section className="box" role="region" aria-label="Bag">
          <h3 className="label">Bag</h3>
          {view.bag.length === 0 ? (
            <p className="muted">Nothing.</p>
          ) : (
            <ul className="list">
              {view.bag.map((line) => {
                const here = chosen?.side === "bag" && chosen.item === line.item;
                return (
                  <li key={line.item} className={`list-row pictured${here ? " chosen" : ""}`}>
                    <Picture src={line.picture} name={line.name} size={THUMB} />
                    <button
                      type="button"
                      className="list-pick"
                      aria-label={line.name}
                      aria-current={here ? "true" : undefined}
                      onClick={() => setPicked({ side: "bag", item: line.item })}
                    >
                      <span className="list-name">
                        {line.name}
                        {line.count > 1 && <span className="muted"> ×{line.count}</span>}
                      </span>
                      {line.note && <i className="list-sub">{line.note}</i>}
                    </button>
                    {line.action && (
                      <button
                        type="button"
                        className={`btn btn-small action-${line.action}`}
                        aria-label={`${DOING[line.action]} ${line.name}`}
                        disabled={busy}
                        onClick={() => use(line)}
                      >
                        {DOING[line.action]}
                      </button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </section>
        <Card line={current} member={memberName} />
      </div>
      <div className="form-said" aria-live="polite">
        {view.done && <p className="form-done">{view.done}</p>}
        {error && <p className="screen-error">{error}</p>}
      </div>
    </Sheet>
  );
}

function same(a: Chosen, b: Chosen | null): boolean {
  if (!b || a.side !== b.side) return false;
  return a.side === "worn" ? a.slot === (b as typeof a).slot : a.item === (b as typeof a).item;
}

/** The chosen line, kept across views while it exists; the first worn slot otherwise. */
function keep(picked: Chosen | null, view: GearView): Chosen | null {
  if (picked?.side === "worn" && view.worn.some((w) => w.slot === picked.slot)) return picked;
  if (picked?.side === "bag" && view.bag.some((b) => b.item === picked.item)) return picked;
  if (view.worn[0]) return { side: "worn", slot: view.worn[0].slot };
  if (view.bag[0]) return { side: "bag", item: view.bag[0].item };
  return null;
}
