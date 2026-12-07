import { render, screen } from "@testing-library/react";
import { ApiError, api, sessionGone } from "./api/http";
import { App } from "./App";
import { MIRA } from "./test/fixtures";

vi.mock("./api/http", async (importOriginal) => {
  const real = await importOriginal<typeof import("./api/http")>();
  return { ...real, api: { me: vi.fn(), games: vi.fn(), logout: vi.fn() } };
});

const mocked = vi.mocked(api);

beforeEach(() => window.history.replaceState(null, "", "/"));
afterEach(() => vi.clearAllMocks());

test("signed in, the games list opens", async () => {
  mocked.me.mockResolvedValue(MIRA);
  mocked.games.mockResolvedValue([]);
  render(<App />);
  expect(await screen.findByText(/No tales yet/)).toBeInTheDocument();
});

test("signed out, the login opens", async () => {
  mocked.me.mockRejectedValue(new ApiError(401, "unauthorized", "not logged in"));
  render(<App />);
  expect(await screen.findByRole("button", { name: "Enter" })).toBeInTheDocument();
});

test("401 goes to login", async () => {
  mocked.me.mockResolvedValue(MIRA);
  mocked.games.mockImplementation(async () => {
    sessionGone();
    throw new ApiError(401, "unauthorized", "not logged in");
  });
  render(<App />);
  expect(await screen.findByRole("button", { name: "Enter" })).toBeInTheDocument();
  expect(window.location.pathname).toBe("/login");
});

test("an unreachable server says so and offers to try again", async () => {
  mocked.me.mockRejectedValue(new ApiError(0, "unreachable", "Can't reach the server."));
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Can't reach the server.");
  expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
});
