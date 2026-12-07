import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { shop } from "../test/messages";
import type { Screen } from "../play/state";
import type { ShopView } from "../protocol";
import { Shop } from "./Shop";
import type { ScreenActions } from "./ScreenHost";

function actions(): ScreenActions & { [k: string]: ReturnType<typeof vi.fn> } {
  return { send: vi.fn(), close: vi.fn(), command: vi.fn(), rest: vi.fn() };
}

const open = (view: ShopView = shop(), over: Partial<Extract<Screen, { kind: "shop" }>> = {}): Extract<Screen, { kind: "shop" }> => ({
  kind: "shop",
  view,
  waiting: false,
  error: "",
  ...over,
});

const look = (over: object = {}) => [
  "shop",
  { type: "shop", merchant: "haske", action: "look", buys: {}, sells: {}, member: "mira", ...over },
];

test("the wares, the bag and the purse are drawn", () => {
  render(<Shop screen={open()} actions={actions()} reconnecting={false} />);
  const wares = screen.getByRole("region", { name: "Wares" });
  expect(within(wares).getByText("Sword")).toBeInTheDocument();
  expect(within(wares).getByText("sold out")).toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Your bag" })).getByText("Wolf Pelt")).toBeInTheDocument();
  expect(screen.getByText("Haske")).toBeInTheDocument();
  expect(screen.getByText(/purse 50 gold/)).toBeInTheDocument();
});

test("+ and − send the whole basket", async () => {
  const a = actions();
  const { rerender } = render(<Shop screen={open()} actions={a} reconnecting={false} />);
  await userEvent.click(screen.getByRole("button", { name: "One more Sword" }));
  expect(a.send).toHaveBeenLastCalledWith(...look({ buys: { sword: 1 } }));
  await userEvent.click(screen.getByRole("button", { name: "One more Wolf Pelt" }));
  expect(a.send).toHaveBeenLastCalledWith(...look({ sells: { pelt: 1 } }));

  const sword = { ...shop().wares[0]!, basket: 2 };
  rerender(<Shop screen={open(shop({ buys: { sword: 2 }, sells: { pelt: 1 }, wares: [sword, shop().wares[1]!], total: 21 }))} actions={a} reconnecting={false} />);
  await userEvent.click(screen.getByRole("button", { name: "One fewer Sword" }));
  expect(a.send).toHaveBeenLastCalledWith(...look({ buys: { sword: 1 }, sells: { pelt: 1 } }));
});

test("a sold-out ware can't be added, and an empty line can't be taken from", () => {
  render(<Shop screen={open()} actions={actions()} reconnecting={false} />);
  expect(screen.getByRole("button", { name: "One more Rope" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "One fewer Sword" })).toBeDisabled();
});

test("choosing another member sends member", async () => {
  const a = actions();
  render(<Shop screen={open(shop({ buys: { sword: 1 } }))} actions={a} reconnecting={false} />);
  const who = screen.getByRole("group", { name: "Compare for" });
  expect(within(who).getByRole("button", { name: "Mira" })).toHaveAttribute("aria-pressed", "true");
  await userEvent.click(within(who).getByRole("button", { name: "Tomas" }));
  expect(a.send).toHaveBeenLastCalledWith(...look({ buys: { sword: 1 }, member: "tomas" }));
});

test("haggle is offered only when the merchant can be haggled with", async () => {
  const a = actions();
  const { rerender } = render(<Shop screen={open()} actions={a} reconnecting={false} />);
  await userEvent.click(screen.getByRole("button", { name: "Haggle" }));
  expect(a.send).toHaveBeenLastCalledWith(...look({ action: "haggle" }));
  rerender(<Shop screen={open(shop({ can_haggle: false }))} actions={a} reconnecting={false} />);
  expect(screen.queryByRole("button", { name: "Haggle" })).not.toBeInTheDocument();
  rerender(<Shop screen={open(shop({ haggle: "10% off" }))} actions={a} reconnecting={false} />);
  expect(screen.queryByRole("button", { name: "Haggle" })).not.toBeInTheDocument();
  expect(screen.getByText("10% off")).toBeInTheDocument();
});

test("pay is refused while there is a problem, and sends pay otherwise", async () => {
  const a = actions();
  const { rerender } = render(
    <Shop screen={open(shop({ buys: { sword: 9 }, total: 108, problem: "You can't afford that." }))} actions={a} reconnecting={false} />,
  );
  expect(screen.getByText("You can't afford that.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Pay/ })).toBeDisabled();
  rerender(<Shop screen={open(shop({ buys: { sword: 1 }, total: 12 }))} actions={a} reconnecting={false} />);
  expect(screen.getByText("Pay 12 gold")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /Pay/ }));
  expect(a.send).toHaveBeenLastCalledWith(...look({ action: "pay", buys: { sword: 1 } }));
});

test("an empty basket has nothing to pay, and a sale says what comes back", () => {
  const { rerender } = render(<Shop screen={open()} actions={actions()} reconnecting={false} />);
  expect(screen.getByRole("button", { name: /Pay/ })).toBeDisabled();
  expect(screen.getByText("Basket empty")).toBeInTheDocument();
  rerender(<Shop screen={open(shop({ sells: { pelt: 2 }, total: -6 }))} actions={actions()} reconnecting={false} />);
  expect(screen.getByText("Receive 6 gold")).toBeInTheDocument();
  expect(screen.getByText(/Selling: Wolf Pelt ×2/)).toBeInTheDocument();
});

test("the chosen line's card shows what it is and what it changes", async () => {
  render(<Shop screen={open()} actions={actions()} reconnecting={false} />);
  const card = screen.getByRole("region", { name: "For Mira" });
  expect(within(card).getByText("Sword")).toBeInTheDocument();
  expect(within(card).getByText("main hand")).toBeInTheDocument();
  expect(within(card).getByText("4 -> 6")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Wolf Pelt" }));
  expect(within(screen.getByRole("region", { name: "For Mira" })).getByText("Wolf Pelt")).toBeInTheDocument();
});

test("keys: + adds to the chosen line, h haggles, p pays", () => {
  const a = actions();
  render(<Shop screen={open(shop({ buys: { sword: 1 }, total: 12 }))} actions={a} reconnecting={false} />);
  const sheet = screen.getByRole("dialog");
  fireEvent.keyDown(sheet, { key: "+" });
  expect(a.send).toHaveBeenLastCalledWith(...look({ buys: { sword: 2 } }));
  fireEvent.keyDown(sheet, { key: "h" });
  expect(a.send).toHaveBeenLastCalledWith(...look({ action: "haggle", buys: { sword: 1 } }));
  fireEvent.keyDown(sheet, { key: "p" });
  expect(a.send).toHaveBeenLastCalledWith(...look({ action: "pay", buys: { sword: 1 } }));
});

test("leaving with a full basket asks first; an empty one just leaves", () => {
  const a = actions();
  const { rerender } = render(<Shop screen={open(shop({ buys: { sword: 1 } }))} actions={a} reconnecting={false} />);
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  expect(a.close).not.toHaveBeenCalled();
  expect(screen.getByText("Leave without paying? Esc again to leave.")).toBeInTheDocument();
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  expect(a.close).toHaveBeenCalledWith("shop");
  vi.mocked(a.close).mockClear();
  rerender(<Shop screen={open()} actions={a} reconnecting={false} />);
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  expect(a.close).toHaveBeenCalledWith("shop");
});

test("while an answer is awaited nothing more is sent, and a done sale is told", () => {
  const a = actions();
  const { rerender } = render(<Shop screen={open(shop(), { waiting: true })} actions={a} reconnecting={false} />);
  expect(screen.getByRole("button", { name: "One more Sword" })).toBeDisabled();
  rerender(<Shop screen={open(shop({ done: "Haske wraps your purchases." }))} actions={a} reconnecting={false} />);
  expect(screen.getByText("Haske wraps your purchases.")).toBeInTheDocument();
});

test("a haggle's outcome is told once, at the top", () => {
  const said = "Old Haske's prices -10% today.";
  render(<Shop screen={open(shop({ haggle: said, done: said }))} actions={actions()} reconnecting={false} />);
  expect(screen.getAllByText(said)).toHaveLength(1);
});

test("each ware has a picture", () => {
  render(<Shop screen={open()} actions={actions()} reconnecting={false} />);
  const wares = screen.getByRole("region", { name: "Wares" });
  expect(wares.querySelector('[data-picture="games/g1/pictures/item/sword"]')).not.toBeNull();
});
