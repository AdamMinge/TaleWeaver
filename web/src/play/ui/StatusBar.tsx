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
  leaveLabel,
}: {
  title: string;
  status: StatusLine | null;
  state: string; // "", "Connecting…", "Reconnecting…", THINKING …
  test: boolean;
  onLeave: () => void;
  onTogglePanel: () => void;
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
          <span className="status-where muted">
            {clock(status.day, status.hour)}
            {status.place ? ` · ${status.place}` : ""}
          </span>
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
