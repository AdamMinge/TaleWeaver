import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ApiError, api } from "../api/http";
import { ARCHETYPES, MIRA, PACKS, ROOT, SCENARIOS, game } from "../test/fixtures";
import { Games } from "./Games";
import { Login } from "./Login";
import { NewGame } from "./NewGame";
import { TestMode } from "./TestMode";

vi.mock("../api/http", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api/http")>();
  return {
    ...real,
    api: {
      login: vi.fn(),
      redeem: vi.fn(),
      logout: vi.fn(),
      me: vi.fn(),
      games: vi.fn(),
      createGame: vi.fn(),
      archiveGame: vi.fn(),
      packs: vi.fn(),
      archetypes: vi.fn(),
      scenarios: vi.fn(),
      startScenario: vi.fn(),
    },
  };
});

const mocked = vi.mocked(api);

afterEach(() => vi.clearAllMocks());

describe("Login", () => {
  test("logs in with a username and password", async () => {
    const onLoggedIn = vi.fn();
    mocked.login.mockResolvedValue(MIRA);
    render(<Login onLoggedIn={onLoggedIn} />);
    await userEvent.type(screen.getByLabelText("Username"), "mira");
    await userEvent.type(screen.getByLabelText("Password"), "correct horse");
    await userEvent.click(screen.getByRole("button", { name: "Enter" }));
    expect(mocked.login).toHaveBeenCalledWith("mira", "correct horse");
    expect(onLoggedIn).toHaveBeenCalledWith(MIRA);
  });

  test("shows the server's message when it refuses", async () => {
    mocked.login.mockRejectedValue(new ApiError(401, "unauthorized", "wrong username or password"));
    render(<Login onLoggedIn={vi.fn()} />);
    await userEvent.type(screen.getByLabelText("Username"), "mira");
    await userEvent.type(screen.getByLabelText("Password"), "nope");
    await userEvent.click(screen.getByRole("button", { name: "Enter" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("wrong username or password");
  });

  test("an invite asks for the code too", async () => {
    const onLoggedIn = vi.fn();
    mocked.redeem.mockResolvedValue(MIRA);
    render(<Login onLoggedIn={onLoggedIn} />);
    await userEvent.click(screen.getByRole("button", { name: "I have an invite" }));
    await userEvent.type(screen.getByLabelText("Invite code"), "abc-123");
    await userEvent.type(screen.getByLabelText("Username"), "newbie");
    await userEvent.type(screen.getByLabelText("Password"), "a long password");
    await userEvent.click(screen.getByRole("button", { name: "Join" }));
    expect(mocked.redeem).toHaveBeenCalledWith("abc-123", "newbie", "a long password");
    expect(onLoggedIn).toHaveBeenCalledWith(MIRA);
  });
});

describe("Games", () => {
  test("lists the games, newest first, and continues one", async () => {
    const navigate = vi.fn();
    mocked.games.mockResolvedValue([
      game({ id: "old", title: "Old Road", last_played_at: "2026-11-01T10:00:00Z" }),
      game({ id: "new", title: "New Road", last_played_at: "2026-12-05T10:00:00Z" }),
    ]);
    render(<Games user={MIRA} navigate={navigate} />);
    const titles = await screen.findAllByRole("heading", { level: 3 });
    expect(titles.map((t) => t.textContent)).toEqual(["New Road", "Old Road"]);
    await userEvent.click(screen.getAllByRole("button", { name: /Continue/ })[0]!);
    expect(navigate).toHaveBeenCalledWith({ page: "play", gameId: "new" });
  });

  test("archives a game after asking", async () => {
    mocked.games.mockResolvedValue([game()]);
    mocked.archiveGame.mockResolvedValue(undefined);
    render(<Games user={MIRA} navigate={vi.fn()} />);
    await userEvent.click(await screen.findByRole("button", { name: "Archive" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Archive “Drowned Road”?");
    await userEvent.click(within(dialog).getByRole("button", { name: "Archive" }));
    expect(mocked.archiveGame).toHaveBeenCalledWith("g1");
    await waitFor(() => expect(screen.queryByText("Drowned Road")).not.toBeInTheDocument());
  });

  test("test mode is offered to admins only", async () => {
    mocked.games.mockResolvedValue([]);
    const { unmount } = render(<Games user={MIRA} navigate={vi.fn()} />);
    expect(await screen.findByText(/No tales yet/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Test mode" })).not.toBeInTheDocument();
    unmount();
    render(<Games user={ROOT} navigate={vi.fn()} />);
    expect(await screen.findByRole("button", { name: "Test mode" })).toBeInTheDocument();
  });
});

describe("NewGame", () => {
  beforeEach(() => {
    mocked.packs.mockResolvedValue(PACKS);
    mocked.archetypes.mockResolvedValue(ARCHETYPES);
  });

  test("starts on the server's default pack and needs a hero name", async () => {
    render(<NewGame navigate={vi.fn()} />);
    const pack = await screen.findByRole("radio", { name: /Warhammer Fantasy/ });
    expect(pack).toBeChecked();
    await waitFor(() => expect(mocked.archetypes).toHaveBeenCalledWith("warhammer_fantasy"));
    await screen.findByRole("radio", { name: /Soldier/ });
    await userEvent.click(screen.getByRole("button", { name: "Begin the tale" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Your hero needs a name.");
    expect(mocked.createGame).not.toHaveBeenCalled();
  });

  test("a long list of callings can be searched, and the chosen one is described", async () => {
    render(<NewGame navigate={vi.fn()} />);
    await screen.findByRole("radio", { name: /Soldier/ });
    await userEvent.type(screen.getByLabelText("Find a calling"), "hunt");
    expect(screen.queryByRole("radio", { name: /Soldier/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: /Witch Hunter/ }));
    const details = screen.getByRole("region", { name: "Witch Hunter" });
    expect(within(details).getByText("WIL")).toBeInTheDocument();
    expect(within(details).getByText("14")).toBeInTheDocument();
    expect(within(details).getByText(/lore 2/)).toBeInTheDocument();
  });

  test("sends the pack, class, names and options, then plays", async () => {
    const navigate = vi.fn();
    mocked.createGame.mockResolvedValue({ id: "g9" });
    render(<NewGame navigate={navigate} />);
    await userEvent.click(await screen.findByRole("radio", { name: /Witch Hunter/ }));
    await userEvent.type(screen.getByLabelText("Hero name"), "Ulrich");
    await userEvent.type(screen.getByLabelText(/Title/), "Ashes");
    await userEvent.clear(screen.getByLabelText("Narration language"));
    await userEvent.type(screen.getByLabelText("Narration language"), "Polski");
    await userEvent.selectOptions(screen.getByLabelText("Rolls shown"), "many");
    await userEvent.click(screen.getByLabelText("Permadeath"));
    await userEvent.click(screen.getByRole("button", { name: "Begin the tale" }));
    expect(mocked.createGame).toHaveBeenCalledWith({
      pack_id: "warhammer_fantasy",
      archetype_id: "witch_hunter",
      hero_name: "Ulrich",
      title: "Ashes",
      premise: "",
      options: { narration_language: "Polski", suggestions: true, rolls: "many", permadeath: true },
    });
    await waitFor(() => expect(navigate).toHaveBeenCalledWith({ page: "play", gameId: "g9" }));
  });

  test("the narration language must be 2 to 30 letters", async () => {
    render(<NewGame navigate={vi.fn()} />);
    await userEvent.click(await screen.findByRole("radio", { name: /Witch Hunter/ }));
    await userEvent.type(screen.getByLabelText("Hero name"), "Ulrich");
    await userEvent.clear(screen.getByLabelText("Narration language"));
    await userEvent.type(screen.getByLabelText("Narration language"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Begin the tale" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Narration language: 2 to 30 letters.");
    expect(mocked.createGame).not.toHaveBeenCalled();
  });

  test("a game left untitled is named after its hero (the server needs a title)", async () => {
    mocked.createGame.mockResolvedValue({ id: "g9" });
    render(<NewGame navigate={vi.fn()} />);
    await userEvent.click(await screen.findByRole("radio", { name: /Witch Hunter/ }));
    await userEvent.type(screen.getByLabelText("Hero name"), "  Ulrich Brandt ");
    await userEvent.click(screen.getByRole("button", { name: "Begin the tale" }));
    expect(mocked.createGame).toHaveBeenCalledWith(
      expect.objectContaining({ hero_name: "Ulrich Brandt", title: "The tale of Ulrich Brandt" }),
    );
  });
});

describe("TestMode", () => {
  test("starts a scenario and plays it with its command", async () => {
    const navigate = vi.fn();
    mocked.scenarios.mockResolvedValue(SCENARIOS);
    mocked.startScenario.mockResolvedValue({ game: game({ id: "t1", sandbox: true }), command: "/shop haske" });
    render(<TestMode navigate={navigate} />);
    await userEvent.click(await screen.findByRole("button", { name: /Haske's stall/ }));
    expect(mocked.startScenario).toHaveBeenCalledWith("haske");
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith({ page: "play", gameId: "t1", command: "/shop haske" }),
    );
  });

  test("a player who isn't an admin is told so", async () => {
    mocked.scenarios.mockRejectedValue(new ApiError(403, "forbidden", "admins only"));
    render(<TestMode navigate={vi.fn()} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Test mode is for admins.");
  });
});
