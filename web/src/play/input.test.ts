import { InvalidInput, parseInput } from "./input";

test("an empty line is nothing", () => {
  expect(parseInput("   ", [])).toEqual({ kind: "none" });
});

test("a slash line is a command with arguments", () => {
  expect(parseInput("/shop haske", [])).toEqual({
    kind: "send",
    message: { type: "command", name: "shop", args: ["haske"] },
  });
  expect(parseInput("/", [])).toEqual({ kind: "send", message: { type: "command", name: "", args: [] } });
});

test("quit and clear are the client's own", () => {
  expect(parseInput("/quit", [])).toEqual({ kind: "local", name: "quit" });
  expect(parseInput("/CLEAR", [])).toEqual({ kind: "local", name: "clear" });
});

test("a number picks a shown suggestion; out of range it is just a number", () => {
  const shown = ["Go to the mill", "Ask who else knew"];
  expect(parseInput("2", shown)).toEqual({ kind: "send", message: { type: "action", text: "Ask who else knew" } });
  expect(parseInput("3", shown)).toEqual({ kind: "send", message: { type: "action", text: "3" } });
});

test("anything else is what the hero does", () => {
  expect(parseInput("  I knock twice  ", [])).toEqual({ kind: "send", message: { type: "action", text: "I knock twice" } });
});

test("an action over 2000 characters is refused", () => {
  expect(() => parseInput("x".repeat(2001), [])).toThrow(InvalidInput);
});
