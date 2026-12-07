import { act } from "@testing-library/react";
import type { ConnectionOptions, ConnState } from "../play/connection";
import type { ClientMessage, ServerMessage } from "../protocol";

/** Stands in for PlayConnection: the test plays the server. */
export class FakeConnection {
  static last: FakeConnection | null = null;
  sent: ClientMessage[] = [];
  open = false;
  closed = false;
  constructor(
    readonly url: string,
    readonly options: ConnectionOptions,
  ) {
    FakeConnection.last = this;
  }
  start() {
    this.options.onState({ kind: "connecting" });
  }
  send(message: ClientMessage): boolean {
    if (!this.open) return false;
    this.sent.push(message);
    return true;
  }
  close() {
    this.closed = true;
  }
  /** The server says welcome (and whatever follows). */
  accept(reconnect = false, ...then: ServerMessage[]) {
    act(() => {
      this.open = true;
      this.options.onState({ kind: "open" });
      this.options.onOpen(reconnect);
    });
    this.receive(...then);
  }
  receive(...messages: ServerMessage[]) {
    act(() => {
      for (const m of messages) this.options.onMessage(m);
    });
  }
  state(state: ConnState) {
    act(() => {
      this.open = state.kind === "open";
      this.options.onState(state);
    });
  }
  commands(): string[] {
    return this.sent.flatMap((m) => (m.type === "command" ? [`/${m.name}${m.args?.length ? ` ${m.args.join(" ")}` : ""}`] : []));
  }
  actions(): string[] {
    return this.sent.flatMap((m) => (m.type === "action" ? [m.text] : []));
  }
}

export const connectFake = (url: string, options: ConnectionOptions) => new FakeConnection(url, options);
