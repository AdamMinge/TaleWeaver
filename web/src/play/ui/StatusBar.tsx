import type { StatusLine } from "../../protocol";
import { Bar } from "../../ui";

export const THINKING = "The game master is thinking…";

export function clock(day: number, hour: number): string {
  return `Day ${day} · ${String(hour).padStart(2, "0")}:00`;
}

export function StatusBar({
  title,
  status,
  state,
  test,
  onLeave,
  onTogglePanel,
  onLuck = () => {},
  leaveLabel,
}: {
  title: string;
  status: StatusLine | null;
  state: string; // "", "Connecting…", "Reconnecting…", THINKING …
  test: boolean;
  onLeave: () => void;
  onTogglePanel: () => void;
  onLuck?: () => void; // arm the next roll's luck, or put it away
  leaveLabel: string;
}) {
  return (
    <header className="status" role="banner">
      <div className="status-title">
        <span className="status-mark" aria-hidden="true">
          ✦
        </span>
        <span className="status-game">{title || "TaleWeaver"}</span>
        {test && <span className="badge">TEST</span>}
      </div>
      {status && (
        <div className="status-hero">
          <span className="status-name">{status.hero}</span>
          <span className="muted">L{status.level}</span>
          <span className="status-meter">
            <span className="status-key" aria-hidden="true">
              ♥
            </span>
            <Bar value={status.hp} max={status.max_hp} kind="hp" />
            <span>{`${status.hp}/${status.max_hp}`}</span>
          </span>
          {status.max_mp > 0 && (
            <span className="status-meter">
              <span className="status-key mp" aria-hidden="true">
                ◆
              </span>
              <Bar value={status.mp} max={status.max_mp} kind="mp" />
              <span>{`${status.mp}/${status.max_mp}`}</span>
            </span>
          )}
          <span className="status-coins">● {`${status.coins} ${status.currency}`}</span>
          {status.luck_max > 0 && <Luck status={status} onLuck={onLuck} />}
        </div>
      )}
      <div className="status-side">
        {state && (
          <span className={`status-state${state === THINKING ? " thinking" : ""}`} role="status">
            {state}
          </span>
        )}
        <button type="button" className="btn btn-quiet btn-small status-panel-toggle" onClick={onTogglePanel}>
          Journal
        </button>
        <button type="button" className="btn btn-small" onClick={onLeave}>
          {leaveLabel}
        </button>
      </div>
    </header>
  );
}

/** Luck as stars, one per point: a button that makes the next roll lucky (or not). */
export function Luck({ status, onLuck }: { status: StatusLine; onLuck: () => void }) {
  const stars = Array.from({ length: status.luck_max }, (_, i) => (i < status.luck ? "✦" : "✧")).join("");
  const label = status.lucky
    ? `Lucky: your next roll uses two dice and keeps the better. Put luck away (${status.luck} of ${status.luck_max} left)`
    : status.luck > 0
      ? `Luck ${status.luck} of ${status.luck_max}: make your next roll lucky`
      : "No luck left: a night's rest brings a point back";
  return (
    <button
      type="button"
      className={`status-luck${status.lucky ? " lucky" : ""}`}
      onClick={onLuck}
      disabled={status.luck === 0 && !status.lucky}
      aria-pressed={status.lucky}
      aria-label={label}
      title={label}
    >
      <span aria-hidden="true">{stars}</span>
      {status.lucky && <span className="status-luck-armed">lucky</span>}
    </button>
  );
}
