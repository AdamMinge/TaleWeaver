import { block, camp, fight, gear, loot, panel, screen, shop, status, welcome } from "../test/messages";
import { canAct, initialState, playReducer, type PlayEvent, type PlayState } from "./state";
import type { ServerMessage } from "../protocol";

function run(events: (PlayEvent | ServerMessage)[], state: PlayState = initialState()): PlayState {
  return events.reduce<PlayState>(
    (s, e) => playReducer(s, "t" in e ? e : { t: "server", m: e }),
    state,
  );
}

const opened: PlayEvent = { t: "opened", reconnect: false };
const texts = (s: PlayState) => s.items.map((i) => (i.kind === "block" ? i.block.text : i.kind === "line" ? i.text : `card:${i.panel.panel}`));

describe("the story feed", () => {
  test("a reopened game shows its last 3 turns and offers the earlier ones", () => {
    const backlog = [1, 2, 3, 4, 5].map((turn) => block(turn, turn, `turn ${turn}`));
    const s = run([opened, welcome(), ...backlog, status()]);
    expect(texts(s)).toEqual(["turn 3", "turn 4", "turn 5"]);
    expect(s.earlierTurns).toBe(2);
    const shown = run([{ t: "showEarlier" }], s);
    expect(texts(shown)).toEqual(["turn 1", "turn 2", "turn 3", "turn 4", "turn 5"]);
    expect(shown.earlierTurns).toBe(0);
  });

  test("backlog blocks are kept once and in seq order", () => {
    const s = run([opened, welcome(), block(2, 1), block(1, 1), block(2, 1), status()]);
    expect(texts(s)).toEqual(["block 1", "block 2"]);
    expect(s.lastSeq).toBe(2);
  });

  test("after the backlog, a block already shown is not shown again", () => {
    const s = run([opened, welcome(), block(1, 1), status(), block(1, 1), block(2, 2)]);
    expect(texts(s)).toEqual(["block 1", "block 2"]);
  });

  test("a block that isn't stored shows at once", () => {
    const s = run([opened, welcome(), status(), block(null, null, "Previously: …")]);
    expect(texts(s)).toEqual(["Previously: …"]);
  });

  test("live narration streams, then the stored blocks replace it", () => {
    let s = run([opened, welcome(), status(), { t: "action", text: "I knock" }]);
    expect(s.busy).toBe(true);
    s = run([{ t: "server", m: { type: "narration_chunk", text: "The door " } }, { type: "narration_chunk", text: "creaks." }], s);
    expect(s.live).toBe("The door creaks.");
    s = run([block(5, 1, "I knock", { kind: "player" }), block(6, 1, "The door creaks open.")], s);
    expect(s.live).toBeNull();
    s = run([{ type: "turn_done", suggestions: ["Go in", "Wait"] }], s);
    expect(s.busy).toBe(false);
    expect(s.suggestions).toEqual(["Go in", "Wait"]);
    expect(s.turnsDone).toBe(1);
  });

  test("reconnect mid-turn shows each block once", () => {
    let s = run([opened, welcome(), status(), { t: "action", text: "I knock" }, { type: "narration_chunk", text: "The do" }]);
    s = run([{ t: "connection", state: { kind: "reconnecting", message: "Connection lost." } }, { t: "opened", reconnect: true }, welcome()], s);
    s = run([block(5, 1, "I knock", { kind: "player" }), block(6, 1, "The door."), block(6, 1, "The door."), status()], s);
    s = run([block(5, 1, "I knock", { kind: "player" }), { type: "narration_chunk", text: "late" }, block(6, 1, "The door.")], s);
    expect(texts(s).filter((t) => t === "The door.")).toHaveLength(1);
    expect(texts(s)).toContain("Reconnected.");
  });

  test("a new block that overtakes the replay doesn't hide the replayed one", () => {
    let s = run([opened, welcome(), block(4, 1, "Before."), status(), { t: "action", text: "I knock" }]);
    s = run([{ t: "connection", state: { kind: "reconnecting", message: "Connection lost." } }, { t: "opened", reconnect: true }, welcome()], s);
    // the turn still running sends 7 between the replayed 5 and 6
    s = run([block(5, 2, "I knock", { kind: "player" }), block(7, 2, "It opens."), block(6, 2, "The door."), status()], s);
    s = run([block(6, 2, "The door."), block(7, 2, "It opens.")], s);
    const story = texts(s).filter((t) => ["Before.", "I knock", "The door.", "It opens."].includes(t));
    expect(story).toEqual(["Before.", "I knock", "The door.", "It opens."]);
  });

  test("a dropped connection is told once, however long it takes to come back", () => {
    const lost = { t: "connection", state: { kind: "reconnecting", message: "Connection lost." } } as const;
    const s = run([opened, welcome(), status(), lost, lost, lost, lost]);
    expect(texts(s).filter((t) => t === "Connection lost.")).toHaveLength(1);
    expect(s.connection.kind).toBe("reconnecting");
  });

  test("clear empties the feed but keeps the seq", () => {
    const s = run([opened, welcome(), block(1, 1), status(), { t: "clear" }, block(1, 1)]);
    expect(s.items).toEqual([]);
  });
});

describe("acting", () => {
  test("a second action while the GM thinks is refused", () => {
    const s = run([opened, welcome(), status(), { t: "action", text: "one" }]);
    expect(canAct(s)).toBe("Wait for the game master to finish.");
    expect(canAct(run([{ type: "turn_done", suggestions: [] }], s))).toBe("");
  });

  test("no action without a connection", () => {
    expect(canAct(run([opened, welcome(), { t: "connection", state: { kind: "reconnecting", message: "x" } }]))).toBe(
      "Not connected — one moment.",
    );
  });

  test("an error ends the turn and is shown", () => {
    const s = run([opened, welcome(), status(), { t: "action", text: "one" }, { type: "error", code: "gm_trouble", message: "The GM stumbled." }]);
    expect(s.busy).toBe(false);
    expect(s.live).toBeNull();
    expect(s.items.at(-1)).toMatchObject({ kind: "line", text: "The GM stumbled.", tone: "error" });
  });

  test("acting clears the suggestions", () => {
    const s = run([opened, welcome(), status(), { type: "turn_done", suggestions: ["a"] }, { t: "action", text: "a" }]);
    expect(s.suggestions).toEqual([]);
  });
});

describe("panels", () => {
  test("quiet panels fill the help, members and tabs without a card", () => {
    const s = run([
      opened,
      welcome(),
      { t: "quiet", name: "help" },
      { t: "quiet", name: "party" },
      { t: "quiet", name: "stats" },
      panel("help", [["/party", "your party"]]),
      panel("party", [["Mira L2", "HP 21/30"], ["Tomas L1", "HP 9/22"]]),
      panel("stats", [["STR", "14"]]),
    ]);
    expect(s.items).toEqual([]);
    expect(s.commands).toEqual([["/party", "your party"]]);
    expect(s.members).toEqual(["Mira", "Tomas"]);
    expect(s.tabs.stats?.rows).toEqual([["STR", "14"]]);
  });

  test("two quiet requests in flight hide both replies", () => {
    const s = run([opened, welcome(), { t: "quiet", name: "party" }, { t: "quiet", name: "party" }, panel("party"), panel("party")]);
    expect(s.items).toEqual([]);
    expect(s.quiet).toEqual([]);
  });

  test("a panel the player asked for is a card; help adds the client's commands", () => {
    const s = run([opened, welcome(), { t: "command", name: "help" }, panel("help", [["/party", "your party"]])]);
    const card = s.items.at(-1);
    expect(card?.kind).toBe("card");
    expect(card?.kind === "card" && card.panel.rows).toEqual([
      ["/party", "your party"],
      ["/quit", "back to your games"],
      ["/clear", "clear the story (it is kept on the server)"],
    ]);
  });

  test("in test mode /quit goes back to the scenarios", () => {
    const s = run([opened, welcome(true), { t: "command", name: "help" }, panel("help", [])]);
    const card = s.items.at(-1);
    expect(card?.kind === "card" && card.panel.rows[0]).toEqual(["/quit", "back to the scenarios"]);
  });

  test("the catalog brings the command list and members", () => {
    const s = run([opened, welcome(), { type: "catalog", commands: [{ name: "shop", aliases: [], usage: "/shop [merchant]", help: "trade", choices: [], on_who: false }], members: ["Mira", "Tomas"] }]);
    expect(s.catalog?.commands[0]?.name).toBe("shop");
    expect(s.members).toEqual(["Mira", "Tomas"]);
  });

  test("notices are lines", () => {
    expect(run([opened, welcome(), { type: "notice", text: "You feel watched." }]).items.at(-1)).toMatchObject({ kind: "line", tone: "notice" });
  });
});

describe("screens", () => {
  const base = () => run([opened, welcome(), status()]);

  test("a fight opens at once and updates in place", () => {
    let s = run([screen(fight())], base());
    expect(s.screen?.kind).toBe("fight");
    s = run([screen(fight({ step: 5, log: ["Mira hits."] }))], s);
    expect(s.screen?.kind === "fight" && s.screen.view.step).toBe(5);
    expect(s.queue).toEqual([]);
  });

  test("loot from the fight waits for the fight to close", () => {
    let s = run([screen(fight({ outcome: "victory", actor: "" })), screen(loot())], base());
    expect(s.screen?.kind).toBe("fight");
    s = run([{ t: "closeScreen", kind: "fight" }], s);
    expect(s.screen?.kind).toBe("loot");
  });

  test("nothing opens over a fight, and a fight closes the open forms", () => {
    let s = run([screen(shop())], base());
    expect(s.screen?.kind).toBe("shop");
    s = run([screen(fight())], s);
    expect(s.screen?.kind).toBe("fight");
    expect(s.queue).toEqual([]);
    s = run([screen(camp()), screen(gear())], s);
    expect(s.screen?.kind).toBe("fight");
    expect(s.queue).toEqual([]);
  });

  test("a form updates in place; one closed while waiting drops its late answer", () => {
    let s = run([screen(shop())], base());
    s = run([{ t: "waiting", kind: "shop" }, screen(shop({ total: 12 }))], s);
    expect(s.screen?.kind === "shop" && s.screen.view.total).toBe(12);
    s = run([{ t: "waiting", kind: "shop" }, { t: "closeScreen", kind: "shop" }, screen(shop({ total: 24 }))], s);
    expect(s.screen).toBeNull();
    s = run([{ t: "command", name: "shop" }, screen(shop())], s);
    expect(s.screen?.kind).toBe("shop");
  });

  test("a second screen waits its turn", () => {
    let s = run([screen(camp()), screen(gear())], base());
    expect(s.screen?.kind).toBe("camp");
    s = run([{ t: "closeScreen", kind: "camp" }], s);
    expect(s.screen?.kind).toBe("gear");
  });

  test("an error shows on the open screen and frees it", () => {
    let s = run([screen(shop()), { t: "waiting", kind: "shop" }, { type: "error", code: "bad_intent", message: "Not enough gold." }], base());
    expect(s.screen?.kind === "shop" && s.screen.error).toBe("Not enough gold.");
    expect(s.screen?.kind === "shop" && s.screen.waiting).toBe(false);
    s = run([screen(shop({ total: 1 }))], s);
    expect(s.screen?.kind === "shop" && s.screen.error).toBe("");
  });

  test("a fight that ended while we were away says so after the reconnect", () => {
    let s = run([screen(fight())], base());
    s = run([{ t: "connection", state: { kind: "reconnecting", message: "Connection lost." } }, { t: "opened", reconnect: true }, welcome(), status()], s);
    expect(s.screen?.kind === "fight" && s.screen.ended).toBe("The fight is over.");
  });

  test("a fight the server sends again after the reconnect goes on", () => {
    let s = run([screen(fight())], base());
    s = run([{ t: "opened", reconnect: true }, welcome(), screen(fight({ step: 9 })), status()], s);
    expect(s.screen?.kind === "fight" && s.screen.ended).toBe("");
  });
});

describe("the end", () => {
  test("4003 is final and logs out", () => {
    const s = run([opened, welcome(), status(), { t: "action", text: "x" }, { t: "connection", state: { kind: "ended", code: 4003, message: "You were logged out. Please log in again." } }]);
    expect(s.ended).toEqual({ code: 4003, message: "You were logged out. Please log in again." });
    expect(s.busy).toBe(false);
    expect(canAct(s)).toBe("You were logged out. Please log in again.");
  });

  test("an ended fight screen says why", () => {
    const s = run([opened, welcome(), status(), screen(fight()), { t: "connection", state: { kind: "ended", code: 4001, message: "This game was opened somewhere else." } }]);
    expect(s.screen?.kind === "fight" && s.screen.ended).toBe("This game was opened somewhere else.");
  });
});
