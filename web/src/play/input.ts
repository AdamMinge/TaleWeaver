/** What a typed line means: a message for the server, the client's own command, or nothing. */
import type { Action, Command } from "../protocol";

export const MAX_ACTION = 2000;
export const LOCAL_COMMANDS = ["quit", "clear"] as const;
export type LocalName = (typeof LOCAL_COMMANDS)[number];

export class InvalidInput extends Error {
  constructor() {
    super("That's too long or not valid.");
    this.name = "InvalidInput";
  }
}

export type Parsed =
  | { kind: "none" }
  | { kind: "local"; name: LocalName }
  | { kind: "send"; message: Action | Command };

export function parseInput(text: string, suggestions: readonly string[]): Parsed {
  const line = text.trim();
  if (!line) return { kind: "none" };
  if (line.startsWith("/")) {
    const [name = "", ...args] = line.slice(1).split(/\s+/).filter(Boolean);
    const local = LOCAL_COMMANDS.find((c) => c === name.toLowerCase());
    if (local) return { kind: "local", name: local };
    return { kind: "send", message: { type: "command", name, args } };
  }
  if (/^\d+$/.test(line)) {
    const picked = suggestions[Number(line) - 1];
    if (picked !== undefined && Number(line) >= 1) return { kind: "send", message: { type: "action", text: picked } };
  }
  if (line.length > MAX_ACTION) throw new InvalidInput();
  return { kind: "send", message: { type: "action", text: line } };
}
