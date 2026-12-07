import type { ArchetypeInfo, GameSummary, PackInfo, ScenarioInfo, UserInfo } from "../protocol";

export const MIRA: UserInfo = { id: "u1", username: "mira", role: "player" };
export const ROOT: UserInfo = { id: "u2", username: "root", role: "admin" };

export function game(over: Partial<GameSummary> = {}): GameSummary {
  return {
    id: "g1",
    title: "Drowned Road",
    pack_id: "base",
    hero_name: "Mira",
    hero_level: 2,
    last_played_at: "2026-12-01T10:00:00Z",
    status: "active",
    sandbox: false,
    ...over,
  };
}

export const PACKS: PackInfo[] = [
  { pack_id: "witcher", name: "The Witcher", description: "Monsters for coin.", builtin: true, revision: 1, default: false },
  { pack_id: "warhammer_fantasy", name: "Warhammer Fantasy", description: "Grim and perilous.", builtin: true, revision: 1, default: true },
];

export const ARCHETYPES: ArchetypeInfo[] = [
  { id: "soldier", name: "Soldier", attributes: { STR: 14, AGI: 11 }, skills: { blades: 2 }, abilities: ["Shield Bash"] },
  { id: "witch_hunter", name: "Witch Hunter", attributes: { STR: 12, WIL: 14 }, skills: { lore: 2 }, abilities: [] },
];

export const SCENARIOS: ScenarioInfo[] = [
  { id: "wolves", title: "Wolves at dusk", summary: "Three wolves.", opens: "fight" },
  { id: "haske", title: "Haske's stall", summary: "A merchant.", opens: "shop" },
];
