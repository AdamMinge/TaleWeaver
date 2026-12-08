/** The fight: the server's FightView drawn as it comes, and the player's pick. Nothing is
 * worked out here: a pick sends the choice's index and the view's step. */
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import type { FightChoice, FightCombatant, FightView } from "../protocol";
import type { Screen } from "../play/state";
import { Bar, Sheet } from "../ui";
import { Picture } from "../ui/Picture";
import type { ScreenActions } from "./ScreenHost";

const GROUPS = ["actions", "abilities", "items"] as const;
type Group = (typeof GROUPS)[number];
const GROUP_LABELS: Record<Group, string> = {
  actions: "Actions",
  abilities: "Abilities",
  items: "Items",
};
const OUTCOMES = {
  victory: "Victory",
  defeat: "Defeat",
  fled: "Fled",
  avoided: "Avoided",
} as const;
const OUTCOME_LINES = {
  victory: "The fight is won.",
  defeat: "The party has fallen.",
  fled: "You got away.",
  avoided: "You got past without a blow.",
} as const;

/** "hard (45% win)" -> ["hard", 45]; anything else -> [text, null]. */
export function danger(rating: string): [string, number | null] {
  const found = /^(\w+) \((\d+)% win\)$/.exec(rating);
  return found ? [found[1]!, Number(found[2])] : [rating || "unknown", null];
}

/** How dangerous it looks, and the ways to meet it: the choices before the first blow. */
function Approach({
  view,
  busy,
  onPick,
}: {
  view: FightView;
  busy: boolean;
  onPick: (choice: FightChoice) => void;
}) {
  const [label, win] = danger(view.rating);
  return (
    <div className="approach">
      <div className={`approach-danger danger-${label}`}>
        <span className="label">Danger</span>
        <span className="approach-level">{label}</span>
        {win !== null && (
          <span className="approach-odds">
            <Bar value={win} max={100} kind="xp" label="Chance to win" />
            <span>{win}% to win a fight</span>
          </span>
        )}
      </div>
      <p className="fight-aim">How do you meet them?</p>
      <div className="moves approach-moves" role="group" aria-label="How to meet them">
        {view.choices.map((c, i) => (
          <button
            key={c.index}
            type="button"
            className={`move approach-${c.action.replace("approach:", "")}`}
            disabled={busy}
            onClick={() => onPick(c)}
            data-autofocus={i === 0 ? true : undefined}
          >
            <kbd>{i + 1}</kbd>
            <span className="move-label">{c.label}</span>
            {c.detail && <span className="move-detail">{c.detail}</span>}
          </button>
        ))}
      </div>
    </div>
  );
}
const LOG_LINES = 40;

/** Choices of one action together, in the server's order; a choice without an action (an
 * older server) is an action of its own. */
export function groupActions(choices: FightChoice[]): FightChoice[][] {
  const groups = new Map<string, FightChoice[]>();
  for (const c of choices) {
    const key = c.action || `#${c.index}`;
    groups.set(key, [...(groups.get(key) ?? []), c]);
  }
  return [...groups.values()];
}

const keyOf = (group: FightChoice[]) =>
  group[0]!.action || `#${group[0]!.index}`;
const actionName = (group: FightChoice[]) =>
  group[0]!.action_label || group[0]!.label;

function useLog(view: FightView): string[] {
  const log = useRef({
    view: null as FightView | null,
    step: -1,
    count: 0,
    lines: [] as string[],
  });
  const now = log.current;
  if (now.view !== view) {
    if (view.step !== now.step) {
      now.step = view.step;
      now.count = 0;
    }
    now.lines = [...now.lines, ...view.log.slice(now.count)].slice(-LOG_LINES);
    now.count = Math.max(now.count, view.log.length);
    now.view = view;
  }
  return now.lines;
}

function Fighter({
  c,
  actor,
  target,
  onTarget,
}: {
  c: FightCombatant;
  actor: boolean;
  target: FightChoice | undefined;
  onTarget: (choice: FightChoice) => void;
}) {
  const foe = c.side === "enemy";
  const body = (
    <>
      <Picture src={c.picture} name={c.name} size={44} foe={foe} />
      <div className="fighter-text">
        <div className="fighter-line">
          <span className="fighter-name">
            {actor && (
              <span className="fighter-turn" aria-label="acting now">
                ▶{" "}
              </span>
            )}
            {c.name}
            {c.boss && (
              <span className="fighter-boss" title="boss">
                {" "}
                ★
              </span>
            )}
          </span>
          <span className="fighter-hp">
            {c.alive ? `${c.hp}/${c.max_hp}` : "down"}
          </span>
        </div>
        <Bar value={c.hp} max={c.max_hp} kind="hp" label={`${c.name} HP`} />
        {c.max_mp > 0 && (
          <Bar value={c.mp} max={c.max_mp} kind="mp" label={`${c.name} MP`} />
        )}
        {(c.statuses.length > 0 || c.known.length > 0) && (
          <div className="chips">
            {c.statuses.map((s) => (
              <span key={s} className="chip">
                {s}
              </span>
            ))}
            {c.known.map((k) => (
              <span key={k} className="chip chip-known">
                {k}
              </span>
            ))}
          </div>
        )}
      </div>
    </>
  );
  const classes = `fighter${foe ? " foe" : ""}${actor ? " actor" : ""}${c.alive ? "" : " down"}${c.boss ? " boss" : ""}`;
  if (target) {
    return (
      <li>
        <button
          type="button"
          className={`${classes} targetable`}
          aria-label={`Target ${c.name}`}
          onClick={() => onTarget(target)}
        >
          {body}
        </button>
      </li>
    );
  }
  return <li className={classes}>{body}</li>;
}

export function Fight({
  screen,
  actions,
  reconnecting,
}: {
  screen: Extract<Screen, { kind: "fight" }>;
  actions: ScreenActions;
  reconnecting: boolean;
}) {
  const { view, pending, ended, error } = screen;
  const [tab, setTab] = useState<Group>("actions");
  const [aiming, setAiming] = useState<string | null>(null);
  const log = useLog(view);
  const logEnd = useRef<HTMLLIElement>(null);
  const over = Boolean(view.outcome || ended);
  const busy = pending || over || reconnecting;

  useEffect(() => {
    setAiming(null); // a new step starts at the actions
  }, [view.step]);
  useEffect(() => {
    logEnd.current?.scrollIntoView?.({ block: "nearest" }); // Chromium returns a promise: not a cleanup
  }, [log.length]);

  const byGroup = (g: Group) => view.choices.filter((c) => c.group === g);
  const shownTab = byGroup(tab).length ? tab : "actions";
  const moves = groupActions(byGroup(shownTab));
  const targets = aiming
    ? (groupActions(view.choices).find((g) => keyOf(g) === aiming) ?? [])
    : [];
  const targetOf = new Map(
    targets.filter((t) => t.target_id).map((t) => [t.target_id, t]),
  );
  const hp = new Map(view.combatants.map((c) => [c.id, c]));

  const pick = (choice: FightChoice) => {
    if (busy) return;
    setAiming(null);
    actions.send("fight", {
      type: "intent",
      screen: "fight",
      choice: choice.index,
      step: view.step,
    });
  };
  const act = (group: FightChoice[]) => {
    if (busy) return;
    if (group.length === 1) pick(group[0]!);
    else setAiming(keyOf(group));
  };
  const close = () => actions.close("fight");

  const onKey = (event: KeyboardEvent) => {
    if (event.key === "Escape") {
      event.preventDefault();
      if (over) close();
      else setAiming(null);
      return;
    }
    if (
      event.key === "Enter" &&
      over &&
      !(event.target instanceof HTMLButtonElement)
    ) {
      event.preventDefault();
      close();
      return;
    }
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      const usable = GROUPS.filter((g) => byGroup(g).length);
      const at = usable.indexOf(shownTab);
      const next =
        usable[
          (at + (event.key === "ArrowRight" ? 1 : -1) + usable.length) %
            usable.length
        ];
      if (next) {
        event.preventDefault();
        setTab(next);
        setAiming(null);
      }
      return;
    }
    const n = Number(event.key);
    if (!Number.isInteger(n) || n < 1) return;
    event.preventDefault();
    if (view.approach) {
      const c = view.choices[n - 1];
      if (c) pick(c);
    } else if (aiming) {
      const t = targets[n - 1];
      if (t) pick(t);
    } else {
      const g = moves[n - 1];
      if (g) act(g);
    }
  };

  const party = view.combatants.filter((c) => c.side === "party");
  const foes = view.combatants.filter((c) => c.side === "enemy");
  const sides = new Map(view.combatants.map((c) => [c.id, c.side]));

  return (
    <Sheet
      title="Fight"
      className="fight-sheet"
      onKey={onKey}
      aside={
        <span className="fight-rating">
          danger · {view.rating || "unknown"}
        </span>
      }
      footer={
        over ? (
          <div className="keys">
            <span>
              <kbd>Enter</kbd> continue
            </span>
          </div>
        ) : (
          <div className="keys">
            <span>
              <kbd>1</kbd>–<kbd>9</kbd> choose
            </span>
            {!view.approach && (
              <span>
                <kbd>←</kbd>
                <kbd>→</kbd> actions · abilities · items
              </span>
            )}
            <span>
              <kbd>Esc</kbd> back
            </span>
          </div>
        )
      }
    >
      {!over && (
        <ol className="turn-order" aria-label="Turn order">
          {view.next_up.map((name, i) => {
            const side = sides.get(view.turn_order[i] ?? "") ?? "";
            const now = i === 0 && view.actor !== "" && name === view.actor;
            return (
              <li
                key={`${name}-${i}`}
                className={`${side === "enemy" ? "foe" : "ally"}${now ? " now" : ""}`}
              >
                {now ? `▶ ${name}` : name}
              </li>
            );
          })}
        </ol>
      )}
      {view.taunt && <p className="fight-taunt">“{view.taunt}”</p>}

      <div className="fight-sides">
        <section className="fight-side" role="region" aria-label="Party">
          <h3 className="label">Party</h3>
          <ul className="fighters">
            {party.map((c) => (
              <Fighter
                key={c.id}
                c={c}
                actor={c.name === view.actor}
                target={targetOf.get(c.id)}
                onTarget={pick}
              />
            ))}
          </ul>
        </section>
        <div className="fight-versus" aria-hidden="true">
          vs
        </div>
        <section className="fight-side" role="region" aria-label="Foes">
          <h3 className="label">Foes</h3>
          <ul className="fighters">
            {foes.map((c) => (
              <Fighter
                key={c.id}
                c={c}
                actor={false}
                target={targetOf.get(c.id)}
                onTarget={pick}
              />
            ))}
          </ul>
        </section>
      </div>

      <div className="fight-lower">
        <section className="fight-moves box">
          {over ? (
            <div className={`fight-outcome outcome-${view.outcome || "ended"}`}>
              <p className="fight-outcome-title">
                {view.outcome ? OUTCOMES[view.outcome] : "Over"}
              </p>
              <p className="story-serif">
                {view.outcome ? OUTCOME_LINES[view.outcome] : ended}
              </p>
              <button
                type="button"
                className="btn btn-primary"
                data-autofocus
                onClick={close}
              >
                Continue
              </button>
            </div>
          ) : view.approach ? (
            <Approach view={view} busy={busy} onPick={pick} />
          ) : aiming ? (
            <>
              <p className="fight-aim">{actionName(targets)} → whom?</p>
              <div className="moves" role="group" aria-label="Targets">
                {targets.map((t, i) => {
                  const who = hp.get(t.target_id);
                  return (
                    <button
                      key={t.index}
                      type="button"
                      className="move"
                      disabled={busy}
                      onClick={() => pick(t)}
                    >
                      <kbd>{i + 1}</kbd>
                      <span className="move-label">{t.target || t.label}</span>
                      {who && (
                        <Bar
                          value={who.hp}
                          max={who.max_hp}
                          kind="hp"
                          label={`${who.name} HP`}
                        />
                      )}
                    </button>
                  );
                })}
              </div>
              <button
                type="button"
                className="btn btn-quiet btn-small"
                onClick={() => setAiming(null)}
              >
                ← back
              </button>
            </>
          ) : (
            <>
              <div
                className="move-tabs"
                role="tablist"
                aria-label="Kinds of move"
              >
                {GROUPS.map((g) => (
                  <button
                    key={g}
                    type="button"
                    role="tab"
                    aria-selected={g === shownTab}
                    className={`tab${g === shownTab ? " chosen" : ""}`}
                    disabled={byGroup(g).length === 0}
                    onClick={() => setTab(g)}
                  >
                    {GROUP_LABELS[g]} ({groupActions(byGroup(g)).length})
                  </button>
                ))}
              </div>
              <p className="fight-actor">
                {view.actor ? `${view.actor}'s move` : ""}
              </p>
              <div className="moves" role="group" aria-label="Moves">
                {moves.map((group, i) => (
                  <button
                    key={keyOf(group)}
                    type="button"
                    className="move"
                    disabled={busy}
                    onClick={() => act(group)}
                  >
                    <kbd>{i + 1}</kbd>
                    <span className="move-label">{actionName(group)}</span>
                    {group.length === 1 && group[0]!.detail && (
                      <span className="move-detail">{group[0]!.detail}</span>
                    )}
                    {group.length > 1 && <span className="move-more">›</span>}
                  </button>
                ))}
              </div>
            </>
          )}
          {pending && !over && <p className="muted fight-wait">…</p>}
          {reconnecting && <p className="line-warning">Reconnecting…</p>}
          {error && !over && <p className="error-line">{error}</p>}
        </section>
        <section className="fight-log box" aria-label="What happened">
          <h3 className="label">What happened</h3>
          <ol>
            {log.map((line, i) => (
              <li key={i} ref={i === log.length - 1 ? logEnd : undefined}>
                {line}
              </li>
            ))}
          </ol>
        </section>
      </div>
    </Sheet>
  );
}
