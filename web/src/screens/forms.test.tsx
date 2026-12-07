import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { camp, gear, levelup } from "../test/messages";
import type { Screen } from "../play/state";
import type { GearView, LevelUpView } from "../protocol";
import { fraction } from "../ui";
import { Camp } from "./Camp";
import { Gear } from "./Gear";
import { LevelUp } from "./LevelUp";
import type { ScreenActions } from "./ScreenHost";

function actions(): ScreenActions & { [k: string]: ReturnType<typeof vi.fn> } {
  return { send: vi.fn(), close: vi.fn(), command: vi.fn(), rest: vi.fn() };
}

const gearScreen = (view: GearView = gear(), waiting = false): Extract<Screen, { kind: "gear" }> => ({
  kind: "gear",
  view,
  waiting,
  error: "",
});

const levelScreen = (view: LevelUpView = levelup(), waiting = false): Extract<Screen, { kind: "levelup" }> => ({
  kind: "levelup",
  view,
  waiting,
  error: "",
});

test("fraction reads 'a/b' and nothing else", () => {
  expect(fraction("21/30")).toEqual([21, 30]);
  expect(fraction("0/0")).toEqual([0, 0]);
  expect(fraction("down")).toBeNull();
});

describe("Gear", () => {
  test("what's worn, the bag and the stats are drawn", () => {
    render(<Gear screen={gearScreen()} actions={actions()} reconnecting={false} />);
    const worn = screen.getByRole("region", { name: "Worn" });
    expect(within(worn).getByText("Main hand")).toBeInTheDocument();
    expect(within(worn).getByText("Sword")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Bag" })).getByText("Mail Shirt")).toBeInTheDocument();
    expect(screen.getByText("21/30")).toBeInTheDocument();
    expect(screen.getByText("Defense")).toBeInTheDocument();
  });

  test("wear, drink and take off send their intents", async () => {
    const a = actions();
    render(<Gear screen={gearScreen()} actions={a} reconnecting={false} />);
    await userEvent.click(screen.getByRole("button", { name: "Wear Mail Shirt" }));
    expect(a.send).toHaveBeenLastCalledWith("gear", { type: "gear", member: "mira", action: "wear", item: "mail" });
    await userEvent.click(screen.getByRole("button", { name: "Drink Potion" }));
    expect(a.send).toHaveBeenLastCalledWith("gear", { type: "gear", member: "mira", action: "use", item: "potion" });
    await userEvent.click(screen.getByRole("button", { name: "Take off Sword" }));
    expect(a.send).toHaveBeenLastCalledWith("gear", { type: "gear", member: "mira", action: "take_off", slot: "main_hand" });
    expect(screen.queryByRole("button", { name: /Wolf Pelt/ })?.textContent ?? "").not.toMatch(/Wear|Drink/);
  });

  test("another member is looked at", async () => {
    const a = actions();
    render(<Gear screen={gearScreen()} actions={a} reconnecting={false} />);
    await userEvent.click(within(screen.getByRole("group", { name: "Whose gear" })).getByRole("button", { name: "Tomas" }));
    expect(a.send).toHaveBeenLastCalledWith("gear", { type: "gear", member: "tomas", action: "look" });
  });

  test("the chosen line's card says what wearing or taking it off would change", async () => {
    render(<Gear screen={gearScreen()} actions={actions()} reconnecting={false} />);
    await userEvent.click(screen.getByRole("button", { name: "Mail Shirt" }));
    const card = screen.getByRole("region", { name: "If worn" });
    expect(within(card).getByText("1 -> 4")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Main hand: Sword" }));
    expect(within(screen.getByRole("region", { name: "If taken off" })).getByText("6 -> 2")).toBeInTheDocument();
  });

  test("Enter acts on the chosen line; nothing is sent while waiting", () => {
    const a = actions();
    const { rerender } = render(<Gear screen={gearScreen()} actions={a} reconnecting={false} />);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Enter" });
    expect(a.send).toHaveBeenLastCalledWith("gear", { type: "gear", member: "mira", action: "take_off", slot: "main_hand" });
    vi.mocked(a.send).mockClear();
    rerender(<Gear screen={gearScreen(gear(), true)} actions={a} reconnecting={false} />);
    expect(screen.getByRole("button", { name: "Wear Mail Shirt" })).toBeDisabled();
  });

  test("a done line is told, and Esc closes", () => {
    const a = actions();
    render(<Gear screen={gearScreen(gear({ done: "Mira puts on the Mail Shirt." }))} actions={a} reconnecting={false} />);
    expect(screen.getByText("Mira puts on the Mail Shirt.")).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(a.close).toHaveBeenCalledWith("gear");
  });
});

describe("LevelUp", () => {
  const plan = (over: object = {}) => [
    "levelup",
    { type: "levelup", member: "mira", action: "look", raises: {}, ranks: {}, learn: [], ...over },
  ];

  test("points, sections and the XP are drawn", () => {
    render(<LevelUp screen={levelScreen()} actions={actions()} reconnecting={false} />);
    expect(screen.getByText("2 attribute")).toBeInTheDocument();
    expect(screen.getByText("1 skill")).toBeInTheDocument();
    expect(screen.getByText("1 ability")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Attributes" })).getByText("Strength")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Abilities" })).getByText("needs level 4")).toBeInTheDocument();
  });

  test("+ and − stage the plan and send look with all of it", async () => {
    const a = actions();
    const { rerender } = render(<LevelUp screen={levelScreen()} actions={a} reconnecting={false} />);
    await userEvent.click(screen.getByRole("button", { name: "Raise Strength" }));
    expect(a.send).toHaveBeenLastCalledWith(...plan({ raises: { strength: 1 } }));
    await userEvent.click(screen.getByRole("button", { name: "Raise Lore" }));
    expect(a.send).toHaveBeenLastCalledWith(...plan({ ranks: { lore: 1 } }));
    await userEvent.click(screen.getByRole("button", { name: "Learn Fireball" }));
    expect(a.send).toHaveBeenLastCalledWith(...plan({ learn: ["fireball"] }));

    const staged = levelup({
      raises: { strength: 1 },
      learn: ["fireball"],
      attributes: [{ ...levelup().attributes[0]!, staged: 1 }, levelup().attributes[1]!],
      abilities: [{ ...levelup().abilities[0]!, staged: 1 }, levelup().abilities[1]!],
      preview: [["Max hp", "30 -> 33"]],
    });
    rerender(<LevelUp screen={levelScreen(staged)} actions={a} reconnecting={false} />);
    expect(screen.getByText("30 -> 33")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Lower Strength" }));
    expect(a.send).toHaveBeenLastCalledWith(...plan({ learn: ["fireball"] }));
    await userEvent.click(screen.getByRole("button", { name: "Unlearn Fireball" }));
    expect(a.send).toHaveBeenLastCalledWith(...plan({ raises: { strength: 1 } }));
  });

  test("a row that can't take more can't be raised", () => {
    render(<LevelUp screen={levelScreen()} actions={actions()} reconnecting={false} />);
    expect(screen.getByRole("button", { name: "Learn Smite" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Lower Strength" })).toBeDisabled();
  });

  test("Save sends save; it's refused while there's a problem or nothing staged", async () => {
    const a = actions();
    const { rerender } = render(<LevelUp screen={levelScreen()} actions={a} reconnecting={false} />);
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    rerender(<LevelUp screen={levelScreen(levelup({ raises: { strength: 3 }, problem: "Only 2 attribute points." }))} actions={a} reconnecting={false} />);
    expect(screen.getByText("Only 2 attribute points.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    rerender(<LevelUp screen={levelScreen(levelup({ raises: { strength: 1 } }))} actions={a} reconnecting={false} />);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(a.send).toHaveBeenLastCalledWith(...plan({ action: "save", raises: { strength: 1 } }));
  });

  test("another member starts a fresh plan", async () => {
    const a = actions();
    render(<LevelUp screen={levelScreen(levelup({ raises: { strength: 1 } }))} actions={a} reconnecting={false} />);
    await userEvent.click(within(screen.getByRole("group", { name: "Who" })).getByRole("button", { name: "Tomas" }));
    expect(a.send).toHaveBeenLastCalledWith(...plan({ member: "tomas" }));
  });

  test("leaving with a staged plan asks first", () => {
    const a = actions();
    render(<LevelUp screen={levelScreen(levelup({ raises: { strength: 1 } }))} actions={a} reconnecting={false} />);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.getByText("Leave without saving? Esc again to leave.")).toBeInTheDocument();
    expect(a.close).not.toHaveBeenCalled();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(a.close).toHaveBeenCalledWith("levelup");
  });
});

describe("Camp", () => {
  test("the party is drawn, the fallen marked", () => {
    render(<Camp view={camp()} actions={actions()} />);
    const mira = screen.getByRole("listitem", { name: "Mira" });
    expect(within(mira).getByRole("meter", { name: "Mira HP" })).toHaveAttribute("aria-valuenow", "21");
    expect(within(mira).getByText("2 points")).toBeInTheDocument();
    expect(within(screen.getByRole("listitem", { name: "Tomas" })).getByText("down")).toBeInTheDocument();
    expect(screen.getByText("Day 3, 18:00 · Millbrook")).toBeInTheDocument();
    expect(screen.getByText("Usable: Potion x2")).toBeInTheDocument();
  });

  test("rest closes the camp and rests", async () => {
    const a = actions();
    render(<Camp view={camp()} actions={a} />);
    await userEvent.click(screen.getByRole("button", { name: "Rest" }));
    expect(a.close).toHaveBeenCalledWith("camp");
    expect(a.rest).toHaveBeenCalled();
  });

  test("gear and level up open for the member", async () => {
    const a = actions();
    render(<Camp view={camp()} actions={a} />);
    await userEvent.click(screen.getByRole("button", { name: "Gear for Tomas" }));
    expect(a.close).toHaveBeenCalledWith("camp");
    expect(a.command).toHaveBeenLastCalledWith("gear", ["tomas"]);
    await userEvent.click(screen.getByRole("button", { name: "Level up Mira" }));
    expect(a.command).toHaveBeenLastCalledWith("levelup", ["mira"]);
  });

  test("keys: g, l and r act for the chosen member", () => {
    const a = actions();
    render(<Camp view={camp()} actions={a} />);
    const sheet = screen.getByRole("dialog");
    fireEvent.keyDown(sheet, { key: "ArrowDown" });
    fireEvent.keyDown(sheet, { key: "g" });
    expect(a.command).toHaveBeenLastCalledWith("gear", ["tomas"]);
    fireEvent.keyDown(sheet, { key: "r" });
    expect(a.rest).toHaveBeenCalled();
  });

  test("each member has a picture", () => {
    render(<Camp view={camp()} actions={actions()} />);
    const tomas = screen.getByRole("listitem", { name: "Tomas" });
    expect(tomas.querySelector('[data-picture="games/g1/pictures/member/tomas"]')).not.toBeNull();
  });
});
