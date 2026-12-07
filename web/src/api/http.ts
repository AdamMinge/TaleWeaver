/** The server's REST API, same-origin: the session cookie travels by itself, and every
 * call carries X-TaleWeaver: web, without which the server ignores the cookie. */
import type {
  ArchetypeInfo,
  CreatedResponse,
  ErrorResponse,
  GameSummary,
  NewGameRequest,
  PackInfo,
  SandboxGame,
  ScenarioInfo,
  UserInfo,
} from "../protocol";

const BASE = "/api/v1";
const UNREACHABLE = "Can't reach the server.";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details: string[] = [],
  ) {
    super(message);
    this.name = "ApiError";
  }
}

let onUnauthorized: () => void = () => {};

/** What to do when the session has gone (expired, logged out elsewhere): show the login. */
export function setUnauthorizedHandler(handler: () => void): void {
  onUnauthorized = handler;
}

/** The session is gone: tell whoever shows the login (also used by the play socket). */
export function sessionGone(): void {
  onUnauthorized();
}

function isErrorResponse(body: unknown): body is ErrorResponse {
  return typeof body === "object" && body !== null && "code" in body && "message" in body;
}

async function call<T>(
  method: string,
  path: string,
  body?: unknown,
  { loggingIn = false }: { loggingIn?: boolean } = {},
): Promise<T> {
  const headers: Record<string, string> = { "X-TaleWeaver": "web", Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, {
      method,
      headers,
      credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "unreachable", UNREACHABLE);
  }
  if (response.status === 204) return undefined as T;
  const parsed: unknown = await response.json().catch(() => undefined);
  if (response.ok) return parsed as T;
  if (response.status === 401 && !loggingIn) sessionGone();
  if (isErrorResponse(parsed)) {
    throw new ApiError(response.status, parsed.code, parsed.message, parsed.details ?? []);
  }
  throw new ApiError(
    response.status,
    "bad_reply",
    `The server didn't answer properly (${response.status}).`,
  );
}

/** A picture, by the path a view carried (relative to the API root): the raw response, so the
 * caller can tell 200 (here), 202 (being made) and 404 (none) apart. */
export function fetchPicture(path: string, signal?: AbortSignal): Promise<Response> {
  return fetch(`${BASE}/${path}`, {
    headers: { "X-TaleWeaver": "web" },
    credentials: "same-origin",
    signal,
  });
}

export const api = {
  login: (username: string, password: string) =>
    call<UserInfo>("POST", "/auth/session", { username, password }, { loggingIn: true }),
  redeem: (code: string, username: string, password: string) =>
    call<UserInfo>("POST", "/auth/session/redeem", { code, username, password }, { loggingIn: true }),
  logout: () => call<void>("DELETE", "/auth/session", undefined, { loggingIn: true }),
  me: () => call<UserInfo>("GET", "/me", undefined, { loggingIn: true }),
  games: () => call<GameSummary[]>("GET", "/games"),
  createGame: (request: NewGameRequest) => call<CreatedResponse>("POST", "/games", request),
  archiveGame: (gameId: string) => call<void>("DELETE", `/games/${encodeURIComponent(gameId)}`),
  packs: () => call<PackInfo[]>("GET", "/packs"),
  archetypes: (packId: string) =>
    call<ArchetypeInfo[]>("GET", `/packs/${encodeURIComponent(packId)}/archetypes`),
  scenarios: () => call<ScenarioInfo[]>("GET", "/sandbox/scenarios"),
  startScenario: (scenarioId: string) =>
    call<SandboxGame>("POST", `/sandbox/scenarios/${encodeURIComponent(scenarioId)}`),
};
