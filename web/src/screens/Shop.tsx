/** The shop: a merchant's wares beside the party's bag, a basket, and the chosen line's card.
 * The basket is the player's input: each change sends the whole basket, and the server's view
 * (priced, clamped to stock and bag) replaces it. The client computes nothing. */
import { useEffect, useState, type KeyboardEvent } from "react";
import type { ShopIntent, ShopLine, ShopView } from "../protocol";
import type { Screen } from "../play/state";
import { Rows, Sheet } from "../ui";
import type { ScreenActions } from "./ScreenHost";

export const LEAVE_FIRST = "Leave without paying? Esc again to leave.";
type Side = "wares" | "bag";
const SIDES: [Side, string][] = [
  ["wares", "Wares"],
  ["bag", "Your bag"],
];
const KEY: Record<Side, "buys" | "sells"> = { wares: "buys", bag: "sells" };

function named(lines: ShopLine[], counts: Record<string, number>): string {
  const names = new Map(lines.map((l) => [l.item, l.name]));
  return Object.entries(counts)
    .map(([item, n]) => (n === 1 ? (names.get(item) ?? item) : `${names.get(item) ?? item} ×${n}`))
    .join(", ");
}

function money(view: ShopView): string {
  if (view.total > 0) return `Pay ${view.total} ${view.currency}`;
  if (view.total < 0) return `Receive ${-view.total} ${view.currency}`;
  return "Even";
}

/** The chosen line, kept on its item across views; the first ware (or bag line) otherwise. */
function useChosen(view: ShopView): [{ side: Side; item: string } | null, (side: Side, item: string) => void] {
  const [chosen, setChosen] = useState<{ side: Side; item: string } | null>(null);
  const lines = (side: Side) => (side === "wares" ? view.wares : view.bag);
  const kept = chosen && lines(chosen.side).some((l) => l.item === chosen.item) ? chosen : null;
  const fallback: { side: Side; item: string } | null = view.wares[0]
    ? { side: "wares", item: view.wares[0].item }
    : view.bag[0]
      ? { side: "bag", item: view.bag[0].item }
      : null;
  return [kept ?? fallback, (side, item) => setChosen({ side, item })];
}

export function Shop({
  screen,
  actions,
  reconnecting,
}: {
  screen: Extract<Screen, { kind: "shop" }>;
  actions: ScreenActions;
  reconnecting: boolean;
}) {
  const { view, waiting, error } = screen;
  const [chosen, choose] = useChosen(view);
  const [leaving, setLeaving] = useState(false);
  useEffect(() => {
    setLeaving(false); // any answer from the merchant takes back a half-asked leave
  }, [view]);

  const busy = waiting || reconnecting;
  const full = Object.keys(view.buys).length > 0 || Object.keys(view.sells).length > 0;
  const offerHaggle = view.can_haggle && !view.haggle;
  const canPay = !busy && full && !view.problem;
  const memberName = new Map(view.members).get(view.member) ?? view.member;
  const lines = (side: Side) => (side === "wares" ? view.wares : view.bag);
  const current = chosen ? lines(chosen.side).find((l) => l.item === chosen.item) : undefined;

  const intent = (action: ShopIntent["action"], change: Partial<ShopIntent> = {}) => {
    if (busy) return;
    actions.send("shop", {
      type: "shop",
      merchant: view.merchant,
      action,
      buys: { ...view.buys },
      sells: { ...view.sells },
      member: view.member,
      ...change,
    });
  };
  const canAdd = (line: ShopLine) => !busy && line.basket < line.count;
  const canDrop = (line: ShopLine) => !busy && line.basket > 0;
  const step = (side: Side, line: ShopLine, by: 1 | -1) => {
    if (by > 0 ? !canAdd(line) : !canDrop(line)) return;
    const key = KEY[side];
    const basket: Record<string, number> = { ...view[key] };
    basket[line.item] = Math.max(0, (basket[line.item] ?? 0) + by);
    if (basket[line.item] === 0) delete basket[line.item];
    choose(side, line.item);
    intent("look", { [key]: basket });
  };
  const nextMember = (by: 1 | -1) => {
    const ids = view.members.map(([id]) => id);
    if (ids.length < 2) return;
    const at = ids.indexOf(view.member);
    intent("look", { member: ids[(at + by + ids.length) % ids.length] });
  };
  const leave = () => {
    if (full && !leaving) setLeaving(true);
    else actions.close("shop");
  };
  const move = (by: 1 | -1) => {
    if (!chosen) return;
    const list = lines(chosen.side);
    const at = list.findIndex((l) => l.item === chosen.item);
    const next = list[Math.min(list.length - 1, Math.max(0, at + by))];
    if (next) choose(chosen.side, next.item);
  };
  const switchSide = () => {
    const side: Side = chosen?.side === "wares" ? "bag" : "wares";
    const first = lines(side)[0];
    if (first) choose(side, first.item);
  };

  const onKey = (event: KeyboardEvent) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const key = event.key;
    const handled = (() => {
      if ((key === "+" || key === "=") && chosen && current) return step(chosen.side, current, 1), true;
      if (key === "-" && chosen && current) return step(chosen.side, current, -1), true;
      if (key === "ArrowDown") return move(1), true;
      if (key === "ArrowUp") return move(-1), true;
      if (key === "ArrowLeft" || key === "ArrowRight") return switchSide(), true;
      if (key === "h" && offerHaggle) return intent("haggle"), true;
      if (key === "p" && canPay) return intent("pay"), true;
      if (key === "m") return nextMember(1), true;
      return false;
    })();
    if (handled) event.preventDefault();
  };

  return (
    <Sheet
      title="Shop"
      className="shop-sheet"
      onClose={leave}
      onKey={onKey}
      aside={
        <span className="shop-who">
          <b className="shop-merchant">{view.merchant_name}</b>
          {view.attitude && <span className="muted"> · {view.attitude}</span>}
        </span>
      }
      footer={
        <>
          <div className="keys shop-keys">
            <span>
              <kbd>+</kbd>
              <kbd>−</kbd> basket
            </span>
            <span>
              <kbd>↑</kbd>
              <kbd>↓</kbd>
              <kbd>←</kbd>
              <kbd>→</kbd> choose
            </span>
            <span>
              <kbd>m</kbd> compare for
            </span>
          </div>
          <button type="button" className="btn btn-quiet" onClick={leave}>
            Leave
          </button>
          {offerHaggle && (
            <button type="button" className="btn" disabled={busy} onClick={() => intent("haggle")}>
              Haggle
            </button>
          )}
          <button type="button" className="btn btn-primary" disabled={!canPay} onClick={() => intent("pay")}>
            Pay
          </button>
        </>
      }
    >
      <div className="shop-top">
        {view.members.length > 1 && (
          <div className="member-picker" role="group" aria-label="Compare for">
            <span className="label">Compare for</span>
            {view.members.map(([id, name]) => (
              <button
                key={id}
                type="button"
                className="btn btn-small"
                aria-pressed={id === view.member}
                disabled={busy}
                onClick={() => id !== view.member && intent("look", { member: id })}
              >
                {name}
              </button>
            ))}
          </div>
        )}
        <p className="shop-purse">
          {view.haggle && <span className="shop-haggle">{view.haggle}</span>}
          <span>
            purse {view.coins} {view.currency} <span className="coin">●</span>
          </span>
        </p>
      </div>

      <div className="screen-grid">
        {SIDES.map(([side, title]) => (
          <section key={side} className="box shop-side" role="region" aria-label={title}>
            <h3 className="label">{title}</h3>
            {lines(side).length === 0 ? (
              <p className="muted">Nothing.</p>
            ) : (
              <ul className="list">
                {lines(side).map((line) => {
                  const isChosen = chosen?.side === side && chosen.item === line.item;
                  return (
                    <li
                      key={line.item}
                      className={`list-row${isChosen ? " chosen" : ""}${line.count === 0 ? " muted-row" : ""}`}
                    >
                      <button
                        type="button"
                        className="list-pick"
                        aria-label={line.name}
                        aria-current={isChosen ? "true" : undefined}
                        onClick={() => choose(side, line.item)}
                      >
                        <span className="list-name">{line.name}</span>
                        <span className="list-sub">
                          {line.price} {view.currency} · ×{line.count}
                          {line.note && (
                            <>
                              {" · "}
                              <i className="shop-note">{line.note}</i>
                            </>
                          )}
                        </span>
                      </button>
                      <span className="stepper">
                        <button
                          type="button"
                          className="btn"
                          aria-label={`One fewer ${line.name}`}
                          disabled={!canDrop(line)}
                          onClick={() => step(side, line, -1)}
                        >
                          −
                        </button>
                        <span className="stepper-count" aria-hidden="true">
                          {line.basket || "·"}
                        </span>
                        <button
                          type="button"
                          className="btn"
                          aria-label={`One more ${line.name}`}
                          disabled={!canAdd(line)}
                          onClick={() => step(side, line, 1)}
                        >
                          +
                        </button>
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        ))}
        <section className="box detail" role="region" aria-label={`For ${memberName}`}>
          <h3 className="label">For {memberName}</h3>
          {current ? (
            <>
              <h3>{current.name}</h3>
              {current.about.length > 0 && <Rows rows={current.about} />}
              {current.compare.length > 0 && (
                <>
                  <h4 className="label">If {memberName} wore it</h4>
                  <div className="compare">
                    <Rows rows={current.compare} />
                  </div>
                </>
              )}
              {current.note && <p className="muted">{current.note}</p>}
            </>
          ) : (
            <p className="muted">Nothing to look at.</p>
          )}
        </section>
      </div>

      <div className="shop-basket" aria-live="polite">
        {full ? (
          <>
            <p className="shop-basket-line">
              <span className="label">Basket</span>{" "}
              {[
                Object.keys(view.buys).length > 0 && `Buying: ${named(view.wares, view.buys)}`,
                Object.keys(view.sells).length > 0 && `Selling: ${named(view.bag, view.sells)}`,
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
            <p className="shop-money">{money(view)}</p>
          </>
        ) : (
          <p className="muted">Basket empty</p>
        )}
        {view.problem && full ? (
          <p className="screen-error">{view.problem}</p>
        ) : (
          view.done && view.done !== view.haggle && <p className="shop-done">{view.done}</p>
        )}
        {error && <p className="screen-error">{error}</p>}
        {leaving && <p className="screen-error">{LEAVE_FIRST}</p>}
      </div>
    </Sheet>
  );
}
