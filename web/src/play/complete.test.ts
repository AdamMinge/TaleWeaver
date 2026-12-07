import type { CommandCatalog } from "../protocol";
import { completions } from "./complete";

const CATALOG: CommandCatalog = {
  type: "catalog",
  members: ["Mira", "Tomas"],
  commands: [
    { name: "help", aliases: [], usage: "/help", help: "this list", choices: [], on_who: false },
    { name: "shop", aliases: [], usage: "/shop [merchant]", help: "trade", choices: [{ value: "haske", note: "Haske, here" }, { value: "bertha", note: "" }], on_who: false },
    { name: "raise", aliases: [], usage: "/raise <attribute> [on who]", help: "spend a point", choices: [{ value: "Strength", note: "14" }, { value: "Wits", note: "11" }], on_who: true },
    { name: "stats", aliases: ["st"], usage: "/stats [who]", help: "attributes", choices: [], on_who: false },
  ],
};

test("a slash lists every command, the client's own included", () => {
  const names = completions("/", CATALOG).map((c) => c.label);
  expect(names).toEqual(["/help", "/shop", "/raise", "/stats", "/quit", "/clear"]);
});

test("a partial name narrows the list, aliases too, and says what each does", () => {
  expect(completions("/s", CATALOG).map((c) => c.label)).toEqual(["/shop", "/stats"]);
  const st = completions("/st", CATALOG);
  expect(st).toEqual([{ label: "/stats", note: "/stats [who] — attributes", text: "/stats " }]);
});

test("after the name, the argument's choices with their notes", () => {
  const shop = completions("/shop h", CATALOG);
  expect(shop).toEqual([{ label: "haske", note: "Haske, here", text: "/shop haske" }]);
  expect(completions("/shop ", CATALOG).map((c) => c.label)).toEqual(["haske", "bertha"]);
});

test("a whole argument then offers ' on ' members", () => {
  expect(completions("/raise str", CATALOG)[0]).toEqual({ label: "Strength", note: "14", text: "/raise Strength " });
  expect(completions("/raise Strength on ", CATALOG)).toEqual([
    { label: "Mira", note: "", text: "/raise Strength on Mira" },
    { label: "Tomas", note: "", text: "/raise Strength on Tomas" },
  ]);
  expect(completions("/raise Strength on t", CATALOG).map((c) => c.label)).toEqual(["Tomas"]);
});

test("nothing to offer for actions, unknown commands or a finished line", () => {
  expect(completions("I go north", CATALOG)).toEqual([]);
  expect(completions("/zap ", CATALOG)).toEqual([]);
  expect(completions("/shop haske", CATALOG)).toEqual([]);
  expect(completions("/", null).map((c) => c.label)).toEqual(["/quit", "/clear"]);
});
