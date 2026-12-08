import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { fight, loot } from "../test/messages";
import type { Screen } from "../play/state";
import { Fight } from "./Fight";
import { Loot } from "./Loot";
import type { ScreenActions } from "./ScreenHost";

function actions(): ScreenActions & { [k: string]: ReturnType<typeof vi.fn> } {
  return { send: vi.fn(), close: vi.fn(), command: vi.fn(), rest: vi.fn() };
}

const open = (over: Partial<Extract<Screen, { kind: "fight" }>> = {}, view = fight()): Extract<Screen, { kind: "fight" }> => ({
  kind: "fight",
  view,
  pending: false,
  ended: "",
  error: "",
  ...over,
});

const intent = (choice: number, step = 4) => ["fight", { type: "intent", screen: "fight", choice, step }];

test("the sides, the turn order and the log are drawn", () => {
  render(<Fight screen={open()} actions={actions()} reconnecting={false} />);
  const foes = screen.getByRole("region", { name: "Foes" });
  expect(within(foes).getByText("Wolf A")).toBeInTheDocument();
  expect(within(foes).getByText("Bleeding")).toBeInTheDocument();
  expect(within(foes).getByText("weak: Fire")).toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Party" })).getByText("Mira")).toBeInTheDocument();
  expect(within(screen.getByRole("list", { name: "Turn order" })).getAllByRole("listitem")).toHaveLength(2);
  expect(screen.getByText("Wolf A bites Mira for 3.")).toBeInTheDocument();
});

test("the one acting is marked, in the turn order and on their card", () => {
  const view = fight({ next_up: ["Mira", "Wolf A"], turn_order: ["mira", "wolf_a"] });
  render(<Fight screen={open({}, view)} actions={actions()} reconnecting={false} />);
  const [first, second] = within(screen.getByRole("list", { name: "Turn order" })).getAllByRole("listitem");
  expect(first).toHaveTextContent("▶ Mira");
  expect(first).toHaveClass("now");
  expect(second).not.toHaveClass("now");
  expect(within(screen.getByRole("region", { name: "Party" })).getByLabelText("acting now")).toBeInTheDocument();
});

test("actions are grouped by tab, each action once", async () => {
  render(<Fight screen={open()} actions={actions()} reconnecting={false} />);
  const moves = screen.getByRole("group", { name: "Moves" });
  expect(within(moves).getAllByRole("button").map((b) => b.textContent)).toEqual(["1Attack›", "2Defend"]);
  await userEvent.click(screen.getByRole("tab", { name: /Abilities/ }));
  expect(within(screen.getByRole("group", { name: "Moves" })).getByText("Fireball")).toBeInTheDocument();
  expect(screen.getByText("4 MP · Strikes every foe")).toBeInTheDocument();
});

test("a move with one choice is sent at once", async () => {
  const a = actions();
  render(<Fight screen={open()} actions={a} reconnecting={false} />);
  await userEvent.click(screen.getByRole("button", { name: /Defend/ }));
  expect(a.send).toHaveBeenCalledWith(...intent(2));
  await userEvent.click(screen.getByRole("tab", { name: /Abilities/ }));
  await userEvent.click(screen.getByRole("button", { name: /Fireball/ }));
  expect(a.send).toHaveBeenLastCalledWith(...intent(3));
});

test("a move with several targets asks whom, by card or by list, and Esc steps back", async () => {
  const a = actions();
  render(<Fight screen={open()} actions={a} reconnecting={false} />);
  await userEvent.click(screen.getByRole("button", { name: /Attack/ }));
  expect(screen.getByText("Attack → whom?")).toBeInTheDocument();
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  expect(screen.queryByText("Attack → whom?")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /Attack/ }));
  await userEvent.click(screen.getByRole("button", { name: "Target Wolf B" }));
  expect(a.send).toHaveBeenCalledWith(...intent(1));
});

test("number keys pick moves, then targets", () => {
  const a = actions();
  render(<Fight screen={open()} actions={a} reconnecting={false} />);
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "1" });
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "1" });
  expect(a.send).toHaveBeenCalledWith(...intent(0));
});

test("a pick in flight disables the others", () => {
  render(<Fight screen={open({ pending: true })} actions={actions()} reconnecting={false} />);
  for (const b of within(screen.getByRole("group", { name: "Moves" })).getAllByRole("button")) expect(b).toBeDisabled();
});

test("the outcome shows, and Continue (or Enter) closes the screen", async () => {
  const a = actions();
  render(<Fight screen={open({}, fight({ outcome: "victory", actor: "", choices: [] }))} actions={a} reconnecting={false} />);
  expect(screen.getByText("Victory")).toBeInTheDocument();
  expect(screen.getByText("The fight is won.")).toBeInTheDocument();
  expect(screen.queryByRole("list", { name: "Turn order" })).not.toBeInTheDocument();
  expect(screen.queryByText("choose")).not.toBeInTheDocument();
  expect(screen.getByText("continue")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(a.close).toHaveBeenCalledWith("fight");
});

test("a fight that ended while away says so and can be closed", async () => {
  const a = actions();
  render(<Fight screen={open({ ended: "The fight is over." })} actions={a} reconnecting={false} />);
  expect(screen.getByText("The fight is over.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(a.close).toHaveBeenCalledWith("fight");
});

test("the log keeps what earlier steps said", () => {
  const { rerender } = render(<Fight screen={open()} actions={actions()} reconnecting={false} />);
  rerender(<Fight screen={open({}, fight({ step: 5, log: ["Mira hits Wolf A for 6."] }))} actions={actions()} reconnecting={false} />);
  expect(screen.getByText("Wolf A bites Mira for 3.")).toBeInTheDocument();
  expect(screen.getByText("Mira hits Wolf A for 6.")).toBeInTheDocument();
});

test("a browser whose scrollIntoView returns a promise survives the next step", () => {
  // Chromium's scrollIntoView returns a Promise; an effect must not hand it to React as a cleanup.
  const before = Element.prototype.scrollIntoView;
  Element.prototype.scrollIntoView = () => Promise.resolve() as unknown as void;
  try {
    const { rerender } = render(<Fight screen={open()} actions={actions()} reconnecting={false} />);
    const next = () =>
      rerender(<Fight screen={open({}, fight({ step: 5, log: ["Mira hits Wolf A for 6."] }))} actions={actions()} reconnecting={false} />);
    expect(next).not.toThrow();
    expect(screen.getByText("Mira hits Wolf A for 6.")).toBeInTheDocument();
  } finally {
    Element.prototype.scrollIntoView = before;
  }
});

test("loot lists what dropped; Continue closes, Gear opens the gear screen", async () => {
  const a = actions();
  render(<Loot view={loot()} actions={a} />);
  expect(screen.getByText("Wolf Pelt")).toBeInTheDocument();
  expect(screen.getByText("×2")).toBeInTheDocument();
  expect(screen.getByText("+12 gold")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Gear" }));
  expect(a.close).toHaveBeenCalledWith("loot");
  expect(a.command).toHaveBeenCalledWith("gear");
});

test("each combatant has a picture", () => {
  const { container } = render(<Fight screen={open()} actions={actions()} reconnecting={false} />);
  const paths = [...container.querySelectorAll("[data-picture]")].map((e) => e.getAttribute("data-picture"));
  expect(paths).toEqual(expect.arrayContaining(["games/g1/pictures/member/hero", "games/g1/pictures/creature/wolf"]));
});

test("each spoil has a picture", () => {
  const { container } = render(<Loot view={loot()} actions={actions()} />);
  expect(container.ownerDocument.querySelector('[data-picture="games/g1/pictures/item/pelt"]')).not.toBeNull();
});

const approaching = () =>
  fight({
    approach: true,
    actor: "",
    step: -1,
    rating: "hard (40% win)",
    choices: [
      { index: 0, label: "Fight", group: "approach", detail: "Meet them head on", action: "approach:fight", action_label: "Fight", target: "", target_id: "" },
      { index: 1, label: "Talk them down", group: "approach", detail: "Mira · Presence 3 vs DC 16 · 40%", action: "approach:talk", action_label: "Talk them down", target: "", target_id: "" },
      { index: 2, label: "Slip away", group: "approach", detail: "Mira · Agility 2 vs DC 16 · 35%", action: "approach:sneak", action_label: "Slip away", target: "", target_id: "" },
    ],
    log: [],
  });

test("before the first blow it shows the danger and the ways to meet them", async () => {
  const a = actions();
  render(<Fight screen={open({}, approaching())} actions={a} reconnecting={false} />);
  expect(screen.getByText("How do you meet them?")).toBeInTheDocument();
  expect(screen.getByText("hard")).toBeInTheDocument();
  expect(screen.getByText("40% to win a fight")).toBeInTheDocument();
  const ways = screen.getByRole("group", { name: "How to meet them" });
  expect(within(ways).getAllByRole("button").map((b) => b.querySelector(".move-label")?.textContent)).toEqual([
    "Fight",
    "Talk them down",
    "Slip away",
  ]);
  expect(screen.getByText("Mira · Presence 3 vs DC 16 · 40%")).toBeInTheDocument();
  await userEvent.click(within(ways).getByText("Talk them down"));
  expect(a.send).toHaveBeenCalledWith(...intent(1, -1));
});

test("a number key picks a way to meet them", () => {
  const a = actions();
  render(<Fight screen={open({}, approaching())} actions={a} reconnecting={false} />);
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "3" });
  expect(a.send).toHaveBeenCalledWith(...intent(2, -1));
});

test("an avoided fight says so", () => {
  render(<Fight screen={open({}, fight({ outcome: "avoided", choices: [], actor: "" }))} actions={actions()} reconnecting={false} />);
  expect(screen.getByText("Avoided")).toBeInTheDocument();
  expect(screen.getByText("You got past without a blow.")).toBeInTheDocument();
});
