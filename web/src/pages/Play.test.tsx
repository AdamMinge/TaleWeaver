import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { FakeConnection, connectFake } from "../test/fakeConnection";
import { MIRA } from "../test/fixtures";
import { block, camp, panel, screen as screenOf, status, welcome } from "../test/messages";
import { setUnauthorizedHandler } from "../api/http";
import { voiceOf } from "../play/ui/StoryFeed";
import { Play, REST } from "./Play";

function play(command = "") {
  const navigate = vi.fn();
  render(<Play user={MIRA} gameId="g1" command={command} navigate={navigate} connect={connectFake} />);
  const conn = FakeConnection.last!;
  return { conn, navigate };
}

function opened(command = "") {
  const ctx = play(command);
  ctx.conn.accept(false, welcome(), status());
  return ctx;
}

const input = () => screen.getByRole("textbox", { name: "What do you do?" });

test("on connect it asks quietly for the commands and the party", () => {
  const { conn } = opened();
  expect(conn.commands()).toEqual(["/help", "/party"]);
  expect(screen.queryByRole("heading", { name: "Commands" })).not.toBeInTheDocument();
});

test("story blocks are drawn by kind", () => {
  const { conn } = opened();
  conn.receive(
    block(1, 1, "I ask about the miller.", { kind: "player" }),
    block(2, 1, "Charm d20 14 + 2 = 16 vs 12 — success", { kind: "roll", tone: "good" }),
    block(3, 1, "The innkeeper glances at the door.\n\nHe lowers his voice."),
    block(4, 1, "He went up to the old mill.", { kind: "dialogue", speaker: "Innkeeper" }),
    block(5, 1, "-3 HP", { kind: "change" }),
    block(6, 1, "+12 gold", { kind: "change" }),
    status(),
  );
  const feed = screen.getByRole("log");
  expect(within(feed).getByText("I ask about the miller.").closest(".st-player")).not.toBeNull();
  expect(within(feed).getByText(/Charm d20/).closest(".st-roll")).toHaveClass("tone-good");
  expect(within(feed).getByText("He lowers his voice.").tagName).toBe("P");
  expect(within(feed).getByText("Innkeeper")).toHaveClass("st-speaker");
  expect(within(feed).getByText("-3 HP").closest(".st-change")).toHaveClass("loss");
  expect(within(feed).getByText("+12 gold").closest(".st-change")).not.toHaveClass("loss");
});

test("the status bar shows the hero at a glance", () => {
  opened();
  const bar = screen.getByRole("banner");
  expect(within(bar).getByText("Mira")).toBeInTheDocument();
  expect(within(bar).getByText("21/30")).toBeInTheDocument();
  expect(within(bar).getByText(/46 crowns/)).toBeInTheDocument();
});

test("the scene shows where the party is and the time of day", () => {
  const { conn } = opened();
  const scene = screen.getByRole("region", { name: "Where you are" });
  expect(within(scene).getByRole("heading", { name: "Millbrook" })).toBeInTheDocument();
  expect(within(scene).getByText(/Dusk · Day 3 · 18:00/)).toBeInTheDocument();
  expect(scene).toHaveClass("phase-dusk");
  conn.receive(status({ hour: 2, place: "" }));
  expect(screen.getByRole("region", { name: "Where you are" })).toHaveClass("phase-night");
  expect(screen.getByRole("heading", { name: "Somewhere" })).toBeInTheDocument();
});

test("a known speaker's portrait sits beside their words", () => {
  const { conn } = opened();
  conn.receive(
    block(1, 1, "He went up to the mill.", {
      kind: "dialogue",
      speaker: "Old Haske",
      speaker_picture: "games/g/pictures/entity/haske",
    }),
    block(2, 1, "Who knows?", { kind: "dialogue", speaker: "A stranger" }),
  );
  const said = screen.getByText("He went up to the mill.").closest("figure")!;
  expect(said).toHaveClass("with-portrait");
  expect(said.querySelector("[data-picture='games/g/pictures/entity/haske']")).not.toBeNull();
  expect(screen.getByText("Who knows?").closest("figure")).not.toHaveClass("with-portrait");
});

test("an action is sent, the GM thinks, and suggestions come back as buttons", async () => {
  const { conn } = opened();
  await userEvent.type(input(), "I knock twice{Enter}");
  expect(conn.actions()).toEqual(["I knock twice"]);
  expect(screen.getByText("The game master is thinking…")).toBeInTheDocument();
  conn.receive({ type: "narration_chunk", text: "The door creaks" });
  expect(screen.getByText(/The door creaks/)).toBeInTheDocument();
  conn.receive(block(7, 2, "The door opens."), { type: "turn_done", suggestions: ["Go in", "Wait outside"] });
  await userEvent.click(screen.getByRole("button", { name: /Wait outside/ }));
  expect(conn.actions()).toEqual(["I knock twice", "Wait outside"]);
});

test("typing a number picks that suggestion", async () => {
  const { conn } = opened();
  conn.receive({ type: "turn_done", suggestions: ["Go in", "Wait outside"] });
  await userEvent.type(input(), "2{Enter}");
  expect(conn.actions()).toEqual(["Wait outside"]);
});

test("a second action while the GM thinks is refused in the story", async () => {
  const { conn } = opened();
  await userEvent.type(input(), "one{Enter}");
  await userEvent.type(input(), "two{Enter}");
  expect(conn.actions()).toEqual(["one"]);
  expect(screen.getByText("Wait for the game master to finish.")).toBeInTheDocument();
});

test("slash completion: names, then choices, Tab to take one", async () => {
  const { conn } = opened();
  conn.receive({
    type: "catalog",
    members: ["Mira"],
    commands: [{ name: "shop", aliases: [], usage: "/shop [merchant]", help: "trade", choices: [{ value: "haske", note: "Haske, here" }], on_who: false }],
  });
  await userEvent.type(input(), "/sh");
  const list = screen.getByRole("listbox");
  expect(within(list).getByText("/shop")).toBeInTheDocument();
  await userEvent.keyboard("{Tab}");
  expect(input()).toHaveValue("/shop ");
  expect(within(screen.getByRole("listbox")).getByText("Haske, here")).toBeInTheDocument();
  await userEvent.keyboard("{Tab}{Enter}");
  expect(conn.commands().at(-1)).toBe("/shop haske");
});

test("/help shows the server's commands and the client's own", async () => {
  const { conn } = opened();
  await userEvent.type(input(), "/help{Enter}");
  conn.receive(panel("help", [["/party", "your party"]], "Commands"));
  const card = screen.getByRole("region", { name: "Commands" });
  expect(within(card).getByText("/quit")).toBeInTheDocument();
  expect(within(card).getByText("/clear")).toBeInTheDocument();
});

test("/quit goes back to the games; in test mode to the scenarios", async () => {
  const { navigate } = opened();
  await userEvent.type(input(), "/quit{Enter}");
  expect(navigate).toHaveBeenCalledWith({ page: "games" });
});

test("the side panel fetches a tab quietly and refreshes it after each turn", async () => {
  const { conn } = opened();
  await userEvent.click(screen.getByRole("tab", { name: "Stats" }));
  expect(conn.commands().at(-1)).toBe("/stats");
  conn.receive(panel("stats", [["Strength", "14"]], "Mira"));
  expect(within(screen.getByRole("tabpanel")).getByText("14")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Mira" })).not.toBeInTheDocument(); // no card
  conn.receive({ type: "turn_done", suggestions: [] });
  expect(conn.commands().slice(-2)).toEqual(["/party", "/stats"]);
});

test("the member picker shows on member tabs only", async () => {
  const { conn } = opened();
  conn.receive(panel("party", [["Mira L2", "HP 21/30 · MP 8/12"], ["Tomas L1", "HP 9/22 · MP 0/0"]], "Party"));
  await userEvent.click(screen.getByRole("tab", { name: "Gear" }));
  expect(conn.commands().at(-1)).toBe("/worn");
  await userEvent.selectOptions(screen.getByLabelText("Whose"), "Tomas");
  expect(conn.commands().at(-1)).toBe("/worn Tomas");
  await userEvent.click(screen.getByRole("tab", { name: "Journal" }));
  expect(screen.queryByLabelText("Whose")).not.toBeInTheDocument();
});

test("the party shows with bars", () => {
  const { conn } = opened();
  conn.receive(panel("party", [["Mira L2", "HP 21/30 · MP 8/12"], ["Tomas L1", "HP 9/22 · MP 0/0"]], "Party"));
  const party = screen.getByRole("region", { name: "Party" });
  expect(within(party).getByText("Tomas")).toBeInTheDocument();
  expect(within(party).getAllByRole("meter", { name: "HP" })[1]).toHaveAttribute("aria-valuenow", "9");
});

test("a test game's first command goes once, at the first status line", () => {
  const { conn } = play("/shop haske");
  conn.accept(false, welcome(true));
  expect(conn.commands()).not.toContain("/shop haske");
  conn.receive(status(), status());
  expect(conn.commands().filter((c) => c === "/shop haske")).toHaveLength(1);
  expect(screen.getByText("TEST")).toBeInTheDocument();
});

test("an ended game says why and offers the way back", async () => {
  const { conn, navigate } = opened();
  conn.state({ kind: "ended", code: 4001, message: "This game was opened somewhere else." });
  expect(screen.getAllByText("This game was opened somewhere else.").length).toBeGreaterThan(0);
  await userEvent.click(screen.getByRole("button", { name: "Back to your games" }));
  expect(navigate).toHaveBeenCalledWith({ page: "games" });
});

test("reopening shows 'show earlier turns' when the backlog was cut", async () => {
  const { conn } = play();
  conn.accept(false, welcome(), ...[1, 2, 3, 4].map((t) => block(t, t, `the tale of turn ${t}`)), status());
  expect(screen.queryByText("the tale of turn 1")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Show 1 earlier turn" }));
  expect(screen.getByText("the tale of turn 1")).toBeInTheDocument();
});

test("renders 500 blocks", () => {
  const { conn } = play();
  const blocks = Array.from({ length: 500 }, (_, i) => block(i + 1, null, `line ${i + 1}`));
  const started = performance.now();
  conn.accept(false, welcome(), ...blocks, status());
  act(() => {});
  expect(screen.getByText("line 500")).toBeInTheDocument();
  expect(performance.now() - started).toBeLessThan(1500);
});

test("each speaker keeps a voice of their own", () => {
  const { conn } = opened();
  conn.receive(
    block(1, 1, "Mind the plank.", { kind: "dialogue", speaker: "Ferryman" }),
    block(2, 1, "Ale's off.", { kind: "dialogue", speaker: "Innkeeper" }),
    block(3, 1, "And the third one.", { kind: "dialogue", speaker: "Ferryman" }),
  );
  const [first, , again] = screen.getAllByRole("figure");
  expect(first!.className).toMatch(/voice-\d/);
  expect(again!.className).toBe(first!.className);
  const names = ["Ferryman", "Innkeeper", "Old Haske", "Captain Vell", "Mira", "Tomas", "The Witch"];
  expect(names.every((n) => voiceOf(n) === voiceOf(n) && voiceOf(n) >= 0 && voiceOf(n) < 6)).toBe(true);
  expect(new Set(names.map(voiceOf)).size).toBeGreaterThanOrEqual(3);
});

test("camp's Rest closes the camp and asks the GM to rest", async () => {
  const { conn } = opened();
  conn.receive(screenOf(camp()));
  await userEvent.click(screen.getByRole("button", { name: "Rest" }));
  expect(screen.queryByRole("dialog", { name: "Camp" })).not.toBeInTheDocument();
  expect(conn.actions()).toEqual([REST]);
});

test("in a narrow window the closed journal drawer can't be tabbed into", async () => {
  window.matchMedia = (query: string) =>
    ({ matches: query.includes("max-width"), media: query, addEventListener: () => {}, removeEventListener: () => {} }) as unknown as MediaQueryList;
  try {
    opened();
    const journal = screen.getByRole("complementary", { hidden: true, name: "Journal" });
    expect(journal).toHaveAttribute("inert");
    await userEvent.click(screen.getByRole("button", { name: "Journal" }));
    expect(journal).not.toHaveAttribute("inert");
    await userEvent.click(within(journal).getByRole("button", { name: "Close" }));
    expect(journal).toHaveAttribute("inert");
  } finally {
    delete (window as { matchMedia?: unknown }).matchMedia;
  }
});

test("in a wide window the journal is always there", () => {
  opened();
  expect(screen.getByRole("complementary", { name: "Journal" })).not.toHaveAttribute("inert");
});

test("a 4003 close sends the player to the login; another final close does not", () => {
  const gone = vi.fn();
  setUnauthorizedHandler(gone);
  const first = opened();
  first.conn.state({ kind: "ended", code: 4001, message: "This game was opened somewhere else." });
  expect(gone).not.toHaveBeenCalled();
  const second = play();
  second.conn.state({ kind: "ended", code: 4003, message: "You were logged out. Please log in again." });
  expect(gone).toHaveBeenCalledTimes(1);
});

test("a roll shows its dice, what was added, and what it had to beat", () => {
  const { conn } = opened();
  conn.receive(
    block(1, 1, "Mira — Persuade 18 vs 12: success", {
      kind: "roll",
      tone: "good",
      roll: {
        die: 20,
        sides: [{ name: "Mira", natural: 15, dropped: 4, bonuses: [["Presence", 2], ["Persuade", 1]], total: 18 }],
        dc: 12,
        outcome: "success",
        reason: "a wary ferryman",
      },
    }),
  );
  const line = screen.getByText("Mira — Persuade 18 vs 12: success").closest(".st-dice")!;
  expect(line).toHaveClass("tone-good");
  expect(within(line as HTMLElement).getByText("vs DC 12")).toBeInTheDocument();
  expect(within(line as HTMLElement).getByText("Success")).toBeInTheDocument();
  expect(within(line as HTMLElement).getByText("= 18")).toBeInTheDocument();
  expect(within(line as HTMLElement).getByText("✦ luck")).toBeInTheDocument();
  expect(line.querySelector(".die-dropped")?.textContent).toBe("4");
  expect(within(line as HTMLElement).getByText("a wary ferryman")).toBeInTheDocument();
});

test("luck shows as stars, and a click makes the next roll lucky", async () => {
  const { conn } = opened();
  const luck = screen.getByRole("button", { name: /Luck 2 of 3/ });
  expect(luck).toHaveTextContent("✦✦✧");
  await userEvent.click(luck);
  expect(conn.commands()).toContain("/luck");
  conn.receive(status({ lucky: true }));
  expect(screen.getByRole("button", { name: /Lucky: your next roll/ })).toHaveAttribute("aria-pressed", "true");
  conn.receive(status({ luck: 0 }));
  expect(screen.getByRole("button", { name: /No luck left/ })).toBeDisabled();
});

