import type {
  CampView,
  FightView,
  GearView,
  LevelUpView,
  LootView,
  Panel,
  ScreenState,
  ShopView,
  StatusLine,
  StoryBlock,
  Welcome,
} from "../protocol";
import { game } from "./fixtures";

export const welcome = (sandbox = false): Welcome => ({ type: "welcome", game: game({ sandbox }), currency: "gold" });

export function block(seq: number | null, turn: number | null, text = `block ${seq}`, over: Partial<StoryBlock> = {}): StoryBlock {
  return { type: "story", seq, kind: "narration", text, speaker: null, tone: null, turn, speaker_picture: "", roll: null, ...over };
}

export function status(over: Partial<StatusLine> = {}): StatusLine {
  return { type: "status", hero: "Mira", level: 2, hp: 21, max_hp: 30, mp: 8, max_mp: 12, coins: 46, currency: "crowns", day: 3, hour: 18, place: "Millbrook", hero_picture: "games/g1/pictures/member/hero", place_picture: "games/g1/pictures/entity/millbrook", luck: 2, luck_max: 3, lucky: false, ...over };
}

export const panel = (name: string, rows: [string, string][] = [["a", "1"]], title = name): Panel => ({ type: "panel", panel: name, title, rows, picture: "", pictures: [] });

export function fight(over: Partial<FightView> = {}): FightView {
  return {
    kind: "fight",
    actor: "Mira",
    combatants: [
      { id: "mira", name: "Mira", side: "party", hp: 20, max_hp: 30, mp: 5, max_mp: 10, alive: true, boss: false, statuses: [], picture: "games/g1/pictures/member/hero", known: [] },
      { id: "wolf_a", name: "Wolf A", side: "enemy", hp: 9, max_hp: 12, mp: 0, max_mp: 0, alive: true, boss: false, statuses: ["Bleeding"], picture: "games/g1/pictures/creature/wolf", known: [] },
      { id: "wolf_b", name: "Wolf B", side: "enemy", hp: 12, max_hp: 12, mp: 0, max_mp: 0, alive: true, boss: false, statuses: [], picture: "games/g1/pictures/creature/wolf", known: ["weak: Fire"] },
    ],
    next_up: ["Wolf A", "Mira"],
    choices: [
      { index: 0, label: "Attack Wolf A", group: "actions", detail: "", action: "attack", action_label: "Attack", target: "Wolf A", target_id: "wolf_a" },
      { index: 1, label: "Attack Wolf B", group: "actions", detail: "", action: "attack", action_label: "Attack", target: "Wolf B", target_id: "wolf_b" },
      { index: 2, label: "Defend", group: "actions", detail: "", action: "defend", action_label: "Defend", target: "", target_id: "" },
      { index: 3, label: "Fireball → all foes", group: "abilities", detail: "4 MP · Strikes every foe", action: "ability:fireball", action_label: "Fireball", target: "all foes", target_id: "" },
      { index: 4, label: "Use Potion", group: "items", detail: "2 left", action: "item:potion", action_label: "Use Potion", target: "Mira", target_id: "mira" },
    ],
    log: ["Wolf A bites Mira for 3."],
    outcome: "",
    rating: "Even",
    step: 4,
    approach: false,
    turn_order: ["wolf_a", "mira"],
    taunt: "",
    ...over,
  };
}

export const loot = (): LootView => ({ kind: "loot", items: [{ name: "Wolf Pelt", count: 2, rows: [["Slot", "trinket"]], picture: "games/g1/pictures/item/pelt" }], coins: 12, currency: "gold" });

export function shop(over: Partial<ShopView> = {}): ShopView {
  return {
    kind: "shop",
    merchant: "haske",
    merchant_name: "Haske",
    attitude: "friendly",
    haggle: "",
    can_haggle: true,
    member: "mira",
    members: [["mira", "Mira"], ["tomas", "Tomas"]],
    wares: [
      { item: "sword", name: "Sword", price: 12, count: 3, basket: 0, note: "", about: [["Slot", "main hand"]], compare: [["Attack", "4 -> 6"]], picture: "games/g1/pictures/item/sword" },
      { item: "rope", name: "Rope", price: 2, count: 0, basket: 0, note: "sold out", about: [], compare: [], picture: "games/g1/pictures/item/rope" },
    ],
    bag: [{ item: "pelt", name: "Wolf Pelt", price: 3, count: 2, basket: 0, note: "", about: [], compare: [], picture: "games/g1/pictures/item/pelt" }],
    buys: {},
    sells: {},
    total: 0,
    coins: 50,
    currency: "gold",
    problem: "",
    done: "",
    ...over,
  };
}

export function gear(over: Partial<GearView> = {}): GearView {
  return {
    kind: "gear",
    member: "mira",
    members: [["mira", "Mira"], ["tomas", "Tomas"]],
    worn: [
      { slot: "main_hand", label: "Main hand", item: "sword", name: "Sword", about: [["Attack", "6"]], compare: [["Attack", "6 -> 2"]], picture: "games/g1/pictures/item/sword" },
      { slot: "body", label: "Body", item: "", name: "", about: [], compare: [], picture: "" },
    ],
    bag: [
      { item: "mail", name: "Mail Shirt", count: 1, action: "wear", note: "", about: [["Defense", "3"]], compare: [["Defense", "1 -> 4"]], picture: "games/g1/pictures/item/mail" },
      { item: "potion", name: "Potion", count: 2, action: "drink", note: "", about: [["Use", "heal 10"]], compare: [], picture: "games/g1/pictures/item/potion" },
      { item: "pelt", name: "Wolf Pelt", count: 2, action: "", note: "", about: [], compare: [], picture: "games/g1/pictures/item/pelt" },
    ],
    stats: [["Attack", "6"], ["Defense", "1"]],
    hp: "21/30",
    mp: "8/12",
    done: "",
    ...over,
  };
}

export function levelup(over: Partial<LevelUpView> = {}): LevelUpView {
  return {
    kind: "levelup",
    member: "mira",
    members: [["mira", "Mira"], ["tomas", "Tomas"]],
    level: 2,
    xp: "40/100",
    attribute_points: 2,
    skill_points: 1,
    ability_picks: 1,
    attributes: [
      { id: "strength", name: "Strength", value: 12, staged: 0, can_add: true, note: "" },
      { id: "wits", name: "Wits", value: 9, staged: 0, can_add: true, note: "" },
    ],
    skills: [{ id: "lore", name: "Lore", value: 0, staged: 0, can_add: true, note: "" }],
    abilities: [
      { id: "fireball", name: "Fireball", value: 0, staged: 0, can_add: true, note: "" },
      { id: "smite", name: "Smite", value: 0, staged: 0, can_add: false, note: "needs level 4" },
    ],
    raises: {},
    ranks: {},
    learn: [],
    preview: [],
    problem: "",
    done: "",
    ...over,
  };
}

export const camp = (): CampView => ({
  kind: "camp",
  members: [
    { id: "mira", name: "Mira", level: 2, hp: "21/30", mp: "8/12", xp: "40/100", points: 2, picture: "games/g1/pictures/member/mira", down: false },
    { id: "tomas", name: "Tomas", level: 1, hp: "0/22", mp: "0/0", xp: "10/50", points: 0, picture: "games/g1/pictures/member/tomas", down: true },
  ],
  when: "Day 3, 18:00",
  place: "Millbrook",
  usable: ["Potion x2"],
});

export function screen(view: ScreenState["view"]): ScreenState {
  return { type: "screen", screen: view.kind, view };
}
