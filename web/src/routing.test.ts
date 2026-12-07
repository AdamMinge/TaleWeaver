import { parseRoute, pathOf, type Route } from "./routing";

const GAME = "7f3c2a1e-0000-4000-8000-000000000001";

test.each<[string, Route]>([
  ["/", { page: "games" }],
  ["/login", { page: "login" }],
  ["/new", { page: "new" }],
  ["/test", { page: "test" }],
  [`/play/${GAME}`, { page: "play", gameId: GAME }],
])("%s is a page and back", (path, route) => {
  expect(parseRoute(path)).toEqual(route);
  expect(pathOf(route)).toBe(path);
});

test("anything else is the games list", () => {
  expect(parseRoute("/nowhere")).toEqual({ page: "games" });
  expect(parseRoute("/play/")).toEqual({ page: "games" });
});

test("a test game's first command never goes into the address", () => {
  expect(pathOf({ page: "play", gameId: GAME, command: "/shop haske" })).toBe(`/play/${GAME}`);
});
