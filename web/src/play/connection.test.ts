import { PlayConnection, playUrl, type ConnState } from "./connection";
import type { ServerMessage } from "../protocol";

class FakeSocket {
  static all: FakeSocket[] = [];
  readyState = 0;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: ((e: { code: number }) => void) | null = null;
  constructor(readonly url: string) {
    FakeSocket.all.push(this);
  }
  send(data: string) {
    this.sent.push(data);
  }
  close() {
    this.readyState = 3;
  }
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
  receive(message: object) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }
  drop(code: number) {
    this.readyState = 3;
    this.onclose?.({ code });
  }
}

const WELCOME = {
  type: "welcome",
  game: { id: "g1", title: "Road", pack_id: "base", hero_name: "Mira", hero_level: 1, last_played_at: "", status: "active", sandbox: false },
  currency: "gold",
};

function connect(afterSeq = 0) {
  FakeSocket.all = [];
  const timers: { ms: number; run: () => void }[] = [];
  const states: ConnState[] = [];
  const messages: ServerMessage[] = [];
  const opened: boolean[] = [];
  const conn = new PlayConnection("ws://x/play", {
    afterSeq: () => afterSeq,
    onMessage: (m) => messages.push(m),
    onOpen: (reconnect) => opened.push(reconnect),
    onState: (s) => states.push(s),
    WebSocketImpl: FakeSocket as unknown as typeof WebSocket,
    setTimer: (run, ms) => timers.push({ run, ms }),
  });
  conn.start();
  return { conn, timers, states, messages, opened, socket: () => FakeSocket.all[FakeSocket.all.length - 1]! };
}

test("the play url follows the page's scheme", () => {
  expect(playUrl("g1", { protocol: "https:", host: "tw.example" })).toBe("wss://tw.example/api/v1/games/g1/play");
  expect(playUrl("g1", { protocol: "http:", host: "localhost:5173" })).toBe("ws://localhost:5173/api/v1/games/g1/play");
});

test("it says hello with the protocol version and the last story seq", () => {
  const { socket, opened, messages, states } = connect(41);
  socket().open();
  expect(JSON.parse(socket().sent[0]!)).toEqual({ type: "hello", protocol_version: "1.11", after_seq: 41 });
  socket().receive(WELCOME);
  expect(opened).toEqual([false]);
  expect(messages[0]!.type).toBe("welcome");
  expect(states.at(-1)).toEqual({ kind: "open" });
});

test("a lost connection reconnects with backoff 1, 2, 5, 10, 10 seconds", () => {
  const { socket, timers, states, opened } = connect();
  socket().open();
  socket().receive(WELCOME);
  for (let i = 0; i < 5; i++) {
    socket().drop(1006);
    timers.at(-1)!.run();
  }
  expect(timers.map((t) => t.ms)).toEqual([1000, 2000, 5000, 10000, 10000]);
  expect(states).toContainEqual({ kind: "reconnecting", message: "Connection lost." });
  socket().open();
  socket().receive(WELCOME);
  expect(opened).toEqual([false, true]);
  socket().drop(1001); // after a good open the backoff starts over
  expect(timers.at(-1)!.ms).toBe(1000);
  expect(states.at(-1)).toEqual({ kind: "reconnecting", message: "The server closed the connection." });
});

test("4001 is final", () => {
  const { socket, timers, states } = connect();
  socket().open();
  socket().receive(WELCOME);
  socket().drop(4001);
  expect(timers).toHaveLength(0);
  expect(states.at(-1)).toEqual({ kind: "ended", code: 4001, message: "This game was opened somewhere else." });
});

test.each([
  [4003, "You were logged out. Please log in again."],
  [4004, "This game no longer exists."],
  [4009, "This server runs a newer TaleWeaver. Reload the page."],
  [4000, "The server didn't understand the client."],
])("close %i is final", (code, message) => {
  const { socket, timers, states } = connect();
  socket().open();
  socket().drop(code);
  expect(timers).toHaveLength(0);
  expect(states.at(-1)).toEqual({ kind: "ended", code, message });
});

test("sending needs an open socket; closing stops reconnects", () => {
  const { conn, socket, timers } = connect();
  expect(conn.send({ type: "action", text: "hi" })).toBe(false);
  socket().open();
  socket().receive(WELCOME);
  expect(conn.send({ type: "action", text: "hi" })).toBe(true);
  conn.close();
  socket().drop(1000);
  expect(timers).toHaveLength(0);
});

test("a frame that isn't a message is ignored", () => {
  const { socket, messages } = connect();
  socket().open();
  socket().onmessage?.({ data: "not json" });
  socket().onmessage?.({ data: JSON.stringify({ no: "type" }) });
  expect(messages).toHaveLength(0);
});
