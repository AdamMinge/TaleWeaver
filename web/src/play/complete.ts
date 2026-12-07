/** Slash-command completion from the server's CommandCatalog: names, then the argument's
 * choices, then " on <member>" for commands that take one. */
import type { CatalogEntry, CommandCatalog } from "../protocol";

export interface Completion {
  label: string;
  note: string;
  text: string; // the whole line once it is picked
}

const LOCAL: CatalogEntry[] = [
  { name: "quit", aliases: [], usage: "/quit", help: "back to your games", choices: [], on_who: false },
  { name: "clear", aliases: [], usage: "/clear", help: "clear the story (it is kept on the server)", choices: [], on_who: false },
];

const starts = (value: string, partial: string) => value.toLowerCase().startsWith(partial.toLowerCase());

export function completions(text: string, catalog: CommandCatalog | null): Completion[] {
  if (!text.startsWith("/")) return [];
  const entries = [...(catalog?.commands ?? []), ...LOCAL];
  const space = text.indexOf(" ");
  if (space < 0) {
    const partial = text.slice(1);
    return entries
      .filter((e) => starts(e.name, partial) || e.aliases.some((a) => starts(a, partial)))
      .map((e) => ({ label: `/${e.name}`, note: `${e.usage} — ${e.help}`, text: `/${e.name} ` }));
  }
  const name = text.slice(1, space).toLowerCase();
  const entry = entries.find((e) => e.name === name || e.aliases.includes(name));
  if (!entry) return [];
  const rest = text.slice(space + 1);
  const on = entry.on_who ? rest.toLowerCase().lastIndexOf(" on ") : -1;
  if (on >= 0) {
    const head = text.slice(0, space + 1 + on + 4);
    const partial = rest.slice(on + 4);
    return (catalog?.members ?? [])
      .filter((m) => starts(m, partial) && m !== partial)
      .map((m) => ({ label: m, note: "", text: `${head}${m}` }));
  }
  const exact = entry.choices.some((c) => c.value.toLowerCase() === rest.toLowerCase());
  if (exact) return [];
  return entry.choices
    .filter((c) => starts(c.value, rest))
    .map((c) => ({
      label: c.value,
      note: c.note,
      text: `/${entry.name} ${c.value}${entry.on_who ? " " : ""}`,
    }));
}
