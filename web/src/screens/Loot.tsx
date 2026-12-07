import type { KeyboardEvent } from "react";
import type { LootView } from "../protocol";
import { Rows, Sheet } from "../ui";
import { Picture } from "../ui/Picture";
import { THUMB } from "./parts";
import type { ScreenActions } from "./ScreenHost";

export function Loot({ view, actions }: { view: LootView; actions: ScreenActions }) {
  const close = () => actions.close("loot");
  const gear = () => {
    close();
    actions.command("gear");
  };
  const onKey = (event: KeyboardEvent) => {
    if (event.key === "Enter" && !(event.target instanceof HTMLButtonElement)) {
      event.preventDefault();
      close();
    }
  };
  return (
    <Sheet
      title="Spoils"
      narrow
      onClose={close}
      onKey={onKey}
      footer={
        <>
          <button type="button" className="btn" onClick={gear}>
            Gear
          </button>
          <button type="button" className="btn btn-primary" data-autofocus onClick={close}>
            Continue
          </button>
        </>
      }
    >
      <p className="muted loot-note">Already in the party's bag.</p>
      <ul className="loot">
        {view.items.map((item) => (
          <li key={item.name} className="loot-item box">
            <div className="loot-line">
              <Picture src={item.picture} name={item.name} size={THUMB} />
              <span className="loot-name">{item.name}</span>
              {item.count > 1 && <span className="loot-count">×{item.count}</span>}
            </div>
            {item.rows.length > 0 && <Rows rows={item.rows} />}
          </li>
        ))}
      </ul>
      {view.coins > 0 && <p className="loot-coins">{`+${view.coins} ${view.currency}`}</p>}
    </Sheet>
  );
}
