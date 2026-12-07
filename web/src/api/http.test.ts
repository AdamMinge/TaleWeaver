import { api, ApiError, setUnauthorizedHandler } from "./http";

function reply(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

let calls: { url: string; init: RequestInit }[] = [];

function serve(...responses: Response[]) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      calls.push({ url, init });
      const next = responses.shift();
      if (!next) throw new Error("no reply queued");
      return next;
    }),
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  setUnauthorizedHandler(() => {});
});

test("every call is same-origin with the web header", async () => {
  serve(reply(200, []));
  await api.games();
  const { url, init } = calls[0]!;
  expect(url).toBe("/api/v1/games");
  expect(init.credentials).toBe("same-origin");
  expect(new Headers(init.headers).get("X-TaleWeaver")).toBe("web");
});

test("logging in posts the credentials and answers the user", async () => {
  serve(reply(200, { id: "u1", username: "mira", role: "player" }));
  const user = await api.login("mira", "secret words");
  expect(user.username).toBe("mira");
  expect(calls[0]!.url).toBe("/api/v1/auth/session");
  expect(calls[0]!.init.method).toBe("POST");
  expect(JSON.parse(String(calls[0]!.init.body))).toEqual({ username: "mira", password: "secret words" });
});

test("an error body becomes an ApiError with the server's message", async () => {
  serve(reply(429, { code: "too_many_attempts", message: "Wait a minute.", details: [] }));
  const error = await api.login("mira", "x").catch((e: unknown) => e);
  expect(error).toBeInstanceOf(ApiError);
  expect((error as ApiError).status).toBe(429);
  expect((error as ApiError).code).toBe("too_many_attempts");
  expect((error as ApiError).message).toBe("Wait a minute.");
});

test("401 goes to login, except on the login call itself", async () => {
  const unauthorized = vi.fn();
  setUnauthorizedHandler(unauthorized);
  serve(reply(401, { code: "unauthorized", message: "not logged in", details: [] }));
  await expect(api.games()).rejects.toBeInstanceOf(ApiError);
  expect(unauthorized).toHaveBeenCalledTimes(1);
  serve(reply(401, { code: "unauthorized", message: "wrong username or password", details: [] }));
  await expect(api.login("mira", "nope")).rejects.toThrow("wrong username or password");
  expect(unauthorized).toHaveBeenCalledTimes(1);
});

test("a reply that isn't the error format still says something", async () => {
  serve(new Response("<html>bad gateway</html>", { status: 502 }));
  const error = (await api.games().catch((e: unknown) => e)) as ApiError;
  expect(error.message).toBe("The server didn't answer properly (502).");
});

test("a network failure is an ApiError too", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
  const error = (await api.games().catch((e: unknown) => e)) as ApiError;
  expect(error).toBeInstanceOf(ApiError);
  expect(error.message).toBe("Can't reach the server.");
});

test("204 answers nothing", async () => {
  serve(new Response(null, { status: 204 }));
  await expect(api.archiveGame("g1")).resolves.toBeUndefined();
  expect(calls[0]!.init.method).toBe("DELETE");
  expect(calls[0]!.url).toBe("/api/v1/games/g1");
});
