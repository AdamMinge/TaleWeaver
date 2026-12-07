/** The open mechanic screen, drawn over the story. */
import type { ClientMessage, StatusLine } from "../protocol";
import type { ConnState } from "../play/connection";
import type { FormKind, Screen, ScreenKind } from "../play/state";

export interface ScreenActions {
  send: (kind: FormKind | "fight", message: ClientMessage) => void;
  close: (kind: ScreenKind) => void;
  command: (name: string, args?: string[]) => void;
  rest: () => void;
}

export function ScreenHost(_: {
  screen: Screen | null;
  status: StatusLine | null;
  connection: ConnState;
  actions: ScreenActions;
}) {
  return null;
}
