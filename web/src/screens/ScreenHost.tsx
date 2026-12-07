/** The open mechanic screen, drawn over the story. */
import type { ClientMessage, StatusLine } from "../protocol";
import type { ConnState } from "../play/connection";
import type { FormKind, Screen, ScreenKind } from "../play/state";
import { Camp } from "./Camp";
import { Fight } from "./Fight";
import { Gear } from "./Gear";
import { LevelUp } from "./LevelUp";
import { Loot } from "./Loot";
import { Shop } from "./Shop";
import "./screens.css";

export interface ScreenActions {
  send: (kind: FormKind | "fight", message: ClientMessage) => void;
  close: (kind: ScreenKind) => void;
  command: (name: string, args?: string[]) => void;
  rest: () => void;
}

export function ScreenHost({
  screen,
  connection,
  actions,
}: {
  screen: Screen | null;
  status: StatusLine | null;
  connection: ConnState;
  actions: ScreenActions;
}) {
  if (!screen) return null;
  const reconnecting = connection.kind === "reconnecting";
  switch (screen.kind) {
    case "fight":
      return <Fight screen={screen} actions={actions} reconnecting={reconnecting} />;
    case "loot":
      return <Loot view={screen.view} actions={actions} />;
    case "shop":
      return <Shop screen={screen} actions={actions} reconnecting={reconnecting} />;
    case "gear":
      return <Gear screen={screen} actions={actions} reconnecting={reconnecting} />;
    case "levelup":
      return <LevelUp screen={screen} actions={actions} reconnecting={reconnecting} />;
    case "camp":
      return <Camp view={screen.view} actions={actions} />;
  }
}
