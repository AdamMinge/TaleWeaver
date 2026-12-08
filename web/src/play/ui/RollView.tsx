/** A roll as the rules settled it: the die tumbles in, then what was added, the total, and
 * what it had to beat. A lucky roll shows the die it dropped. The line's own text stays
 * for screen readers; the drawing is for the eye. */
import type { RollSide, RollView as Roll } from "../../protocol";

const OUTCOME: Record<string, string> = {
  critical: "Critical!",
  success: "Success",
  partial: "Partial",
  fail: "Fail",
};

export function Die({ value, sides = 20, dropped = false }: { value: number; sides?: number; dropped?: boolean }) {
  const edge = value === sides ? " die-top" : value === 1 ? " die-bottom" : "";
  return (
    <span className={`die${dropped ? " die-dropped" : edge}`} title={dropped ? "dropped (luck)" : `d${sides}`}>
      <svg viewBox="0 0 40 40" aria-hidden="true">
        <polygon points="20,2 36,11 36,29 20,38 4,29 4,11" />
        <path d="M4 11 L20 17 L36 11 M20 17 L20 38" />
      </svg>
      <span className="die-face">{value}</span>
    </span>
  );
}

function Side({ side, sides }: { side: RollSide; sides: number }) {
  return (
    <div className="roll-side">
      <span className="roll-dice">
        <Die value={side.natural} sides={sides} />
        {side.dropped !== null && side.dropped !== undefined && <Die value={side.dropped} sides={sides} dropped />}
      </span>
      <span className="roll-math">
        <span className="roll-who">{side.name}</span>
        <span className="roll-sum">
          <span className="roll-nat">{side.natural}</span>
          {side.bonuses.map(([label, n]) => (
            <span key={label} className="roll-bonus">
              {n < 0 ? "−" : "+"} {Math.abs(n)} <span className="roll-label">{label}</span>
            </span>
          ))}
          <span className="roll-total">= {side.total}</span>
        </span>
      </span>
    </div>
  );
}

export function RollLine({ roll, text, tone }: { roll: Roll; text: string; tone: string }) {
  const outcome = OUTCOME[roll.outcome] ?? roll.outcome;
  return (
    <div className={`st st-roll st-dice tone-${tone} fade-in`}>
      <span className="sr-only">{text}</span>
      <div className="roll-sides" aria-hidden="true">
        {roll.sides.map((side, i) => (
          <div key={i} className="roll-row">
            {i > 0 && <span className="roll-versus">vs</span>}
            <Side side={side} sides={roll.die} />
          </div>
        ))}
      </div>
      <div className="roll-verdict" aria-hidden="true">
        {roll.dc !== null && roll.dc !== undefined && <span className="roll-dc">vs DC {roll.dc}</span>}
        <span className="roll-outcome">{outcome}</span>
        {roll.sides.some((s) => s.dropped !== null && s.dropped !== undefined) && (
          <span className="roll-luck">✦ luck</span>
        )}
      </div>
      {roll.reason && (
        <div className="roll-why" aria-hidden="true">
          {roll.reason}
        </div>
      )}
    </div>
  );
}
