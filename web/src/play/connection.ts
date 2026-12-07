/** One game's play socket: Hello with the last story seq, then messages; it reconnects
 * after a drop (1, 2, 5, 10 s, then every 10 s) unless the close says not to. */
import {
  CLOSE_BAD_HANDSHAKE,
  CLOSE_INCOMPATIBLE,
  CLOSE_NOT_FOUND,
  CLOSE_REPLACED,
  CLOSE_UNAUTHORIZED,
  PROTOCOL_VERSION,
  type ClientMessage,
  type ServerMessage,
} from "../protocol";

export const DEFAULT_BACKOFF = [1, 2, 5, 10];

export const FINAL_CLOSES: Record<number, string> = {
  [CLOSE_REPLACED]: "This game was opened somewhere else.",
  [CLOSE_UNAUTHORIZED]: "You were logged out. Please log in again.",
  [CLOSE_NOT_FOUND]: "This game no longer exists.",
  [CLOSE_INCOMPATIBLE]: "This server runs a newer TaleWeaver. Reload the page.",
  [CLOSE_BAD_HANDSHAKE]: "The server didn't understand the client.",
};
const NORMAL_CLOSES = new Set([1000, 1001]);

export type ConnState =
  | { kind: "connecting" }
  | { kind: "open" }
  | { kind: "reconnecting"; message: string }
  | { kind: "ended"; code: number; message: string };

export interface ConnectionOptions {
  afterSeq: () => number;
  onMessage: (message: ServerMessage) => void;
  onOpen: (reconnect: boolean) => void;
  onState: (state: ConnState) => void;
  backoff?: number[];
  WebSocketImpl?: typeof WebSocket;
  setTimer?: (run: () => void, ms: number) => unknown;
}

export function playUrl(gameId: string, where: { protocol: string; host: string } = window.location): string {
  const scheme = where.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${where.host}/api/v1/games/${encodeURIComponent(gameId)}/play`;
}

function parse(data: unknown): ServerMessage | null {
  if (typeof data !== "string") return null;
  try {
    const value: unknown = JSON.parse(data);
    if (typeof value === "object" && value !== null && typeof (value as { type?: unknown }).type === "string") {
      return value as ServerMessage;
    }
  } catch {
    // not JSON: ignored
  }
  return null;
}

export class PlayConnection {
  private socket: WebSocket | null = null;
  private welcomed = false;
  private everOpened = false;
  private stopped = false;
  private attempt = 0;
  private readonly backoff: number[];
  private readonly Impl: typeof WebSocket;
  private readonly setTimer: (run: () => void, ms: number) => unknown;

  constructor(
    private readonly url: string,
    private readonly options: ConnectionOptions,
  ) {
    this.backoff = options.backoff?.length ? options.backoff : DEFAULT_BACKOFF;
    this.Impl = options.WebSocketImpl ?? WebSocket;
    this.setTimer = options.setTimer ?? ((run, ms) => window.setTimeout(run, ms));
  }

  start(): void {
    this.options.onState({ kind: "connecting" });
    this.open();
  }

  private open(): void {
    if (this.stopped) return;
    const socket = new this.Impl(this.url);
    this.socket = socket;
    this.welcomed = false;
    socket.onopen = () => {
      socket.send(
        JSON.stringify({ type: "hello", protocol_version: PROTOCOL_VERSION, after_seq: this.options.afterSeq() }),
      );
    };
    socket.onmessage = (event: MessageEvent) => {
      if (socket !== this.socket) return;
      const message = parse(event.data);
      if (message === null) return;
      if (message.type === "welcome" && !this.welcomed) {
        this.welcomed = true;
        this.attempt = 0;
        const reconnect = this.everOpened;
        this.everOpened = true;
        this.options.onState({ kind: "open" });
        this.options.onOpen(reconnect);
      }
      this.options.onMessage(message);
    };
    socket.onclose = (event: CloseEvent) => {
      if (socket !== this.socket) return;
      this.socket = null;
      this.closed(event.code);
    };
  }

  private closed(code: number): void {
    if (this.stopped) return;
    const final = FINAL_CLOSES[code];
    if (final !== undefined) {
      this.stopped = true;
      this.options.onState({ kind: "ended", code, message: final });
      return;
    }
    const message = NORMAL_CLOSES.has(code) ? "The server closed the connection." : "Connection lost.";
    this.options.onState({ kind: "reconnecting", message });
    const steps = this.backoff;
    const delay = steps[Math.min(this.attempt, steps.length - 1)]!;
    this.attempt += 1;
    this.setTimer(() => this.open(), delay * 1000);
  }

  /** False when there is no open, welcomed socket to send on. */
  send(message: ClientMessage): boolean {
    const socket = this.socket;
    if (!socket || !this.welcomed || socket.readyState !== 1) return false;
    socket.send(JSON.stringify(message));
    return true;
  }

  close(): void {
    this.stopped = true;
    const socket = this.socket;
    this.socket = null;
    socket?.close(1000);
  }
}
