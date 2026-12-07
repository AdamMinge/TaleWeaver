/** Playing one game: everything the play page shows, as a pure reducer over what the server
 * sends and what the player does. Its rules are the terminal client's, carried over. */
import type {
  CampView,
  CommandCatalog,
  FightView,
  GameSummary,
  GearView,
  LevelUpView,
  LootView,
  Panel,
  ScreenView,
  ServerMessage,
  ShopView,
  StatusLine,
  StoryBlock,
} from "../protocol";
import type { ConnState } from "./connection";

export const RECENT_TURNS = 3;
export const WAIT = "Wait for the game master to finish.";
export const NOT_CONNECTED = "Not connected — one moment.";
export const FIGHT_OVER = "The fight is over.";
export const RECONNECTED = "Reconnected.";
export const TABS = ["stats", "skills", "abilities", "gear", "inventory", "journal", "codex", "notes"] as const;
export type Tab = (typeof TABS)[number];
export const TAB_COMMANDS: Partial<Record<Tab, string>> = { gear: "worn" }; // /gear opens the screen
export const MEMBER_TABS = new Set<Tab>(["stats", "skills", "abilities", "gear"]);
const HELP = "help";
const PARTY = "party";

export type LineTone = "notice" | "error" | "warning" | "good" | "dim";

export type FeedItem =
  | { kind: "block"; key: string; block: StoryBlock }
  | { kind: "card"; key: string; panel: Panel }
  | { kind: "line"; key: string; text: string; tone: LineTone };

export type FormKind = "shop" | "gear" | "levelup";
export type Screen =
  | { kind: "fight"; view: FightView; pending: boolean; ended: string; error: string }
  | { kind: "loot"; view: LootView }
  | { kind: "camp"; view: CampView }
  | { kind: "shop"; view: ShopView; waiting: boolean; error: string }
  | { kind: "gear"; view: GearView; waiting: boolean; error: string }
  | { kind: "levelup"; view: LevelUpView; waiting: boolean; error: string };
export type ScreenKind = Screen["kind"];

export type PlayEvent =
  | { t: "server"; m: ServerMessage }
  | { t: "opened"; reconnect: boolean }
  | { t: "connection"; state: ConnState }
  | { t: "action"; text: string }
  | { t: "command"; name: string }
  | { t: "quiet"; name: string }
  | { t: "unquiet"; name: string }
  | { t: "waiting"; kind: FormKind | "fight" }
  | { t: "closeScreen"; kind: ScreenKind }
  | { t: "showEarlier" }
  | { t: "clear" }
  | { t: "line"; text: string; tone: LineTone }
  | { t: "tab"; tab: Tab | null; member: string };

export interface PlayState {
  game: GameSummary | null;
  currency: string;
  connection: ConnState;
  ended: { code: number; message: string } | null;
  items: FeedItem[];
  earlier: FeedItem[]; // held back when the game opened, until "show earlier"
  earlierTurns: number;
  lastSeq: number;
  shown: ReadonlySet<number>; // every stored block in the feed, by seq: a replay never repeats one
  backlog: Map<number, StoryBlock> | null; // while a game opens
  nextKey: number;
  live: string | null; // narration as it is written
  pendingAction: string | null; // what the player did, until the turn's own blocks arrive
  busy: boolean;
  turnsDone: number;
  suggestions: string[];
  status: StatusLine | null;
  catalog: CommandCatalog | null;
  commands: [string, string][]; // the server's /help rows
  members: string[];
  party: Panel | null;
  tab: Tab | null;
  tabMember: string; // "": the hero
  tabs: Partial<Record<string, Panel>>;
  quiet: string[]; // a panel name per quiet request still unanswered
  screen: Screen | null;
  queue: Screen[];
  lootWaiting: LootView | null;
  dropping: string[];
  rejoined: boolean;
  fightResent: boolean;
}

export function initialState(): PlayState {
  return {
    game: null,
    currency: "",
    connection: { kind: "connecting" },
    ended: null,
    items: [],
    earlier: [],
    earlierTurns: 0,
    lastSeq: 0,
    shown: new Set(),
    backlog: null,
    nextKey: 0,
    live: null,
    pendingAction: null,
    busy: false,
    turnsDone: 0,
    suggestions: [],
    status: null,
    catalog: null,
    commands: [],
    members: [],
    party: null,
    tab: null,
    tabMember: "",
    tabs: {},
    quiet: [],
    screen: null,
    queue: [],
    lootWaiting: null,
    dropping: [],
    rejoined: false,
    fightResent: false,
  };
}

/** "" when an action may be sent now, else why not. */
export function canAct(state: PlayState): string {
  if (state.ended) return state.ended.message;
  if (state.connection.kind !== "open") return NOT_CONNECTED;
  if (state.busy) return WAIT;
  return "";
}

export function localHelp(testMode: boolean): [string, string][] {
  return [
    ["/quit", testMode ? "back to the scenarios" : "back to your games"],
    ["/clear", "clear the story (it is kept on the server)"],
  ];
}

/** The party panel's members, from rows like "Mira L2" (the hero first). */
export function memberNames(party: Panel): string[] {
  return party.rows
    .filter(([, value]) => value !== "")
    .map(([label]) => {
      const at = label.lastIndexOf(" L");
      return at > 0 && /^\d+$/.test(label.slice(at + 2)) ? label.slice(0, at) : label;
    });
}

/** The blocks of the last `turns` turns, and the earlier ones (unnumbered blocks are kept). */
export function recent(blocks: StoryBlock[], turns = RECENT_TURNS): { shown: StoryBlock[]; earlier: StoryBlock[]; cut: number } {
  const numbered = [...new Set(blocks.flatMap((b) => (b.turn === null ? [] : [b.turn])))].sort((a, b) => a - b);
  if (numbered.length <= turns) return { shown: blocks, earlier: [], cut: 0 };
  const keep = new Set(numbered.slice(-turns));
  return {
    shown: blocks.filter((b) => b.turn === null || keep.has(b.turn)),
    earlier: blocks.filter((b) => b.turn !== null && !keep.has(b.turn)),
    cut: numbered.length - turns,
  };
}

// --- helpers -------------------------------------------------------------------------

function blockItem(s: PlayState, block: StoryBlock): [FeedItem, number] {
  const key = block.seq === null ? `u${s.nextKey}` : `b${block.seq}`;
  return [{ kind: "block", key, block }, s.nextKey + 1];
}

function addBlock(s: PlayState, block: StoryBlock): PlayState {
  const [item, nextKey] = blockItem(s, block);
  return { ...s, items: [...s.items, item], nextKey, live: null, pendingAction: null };
}

function addLine(s: PlayState, text: string, tone: LineTone): PlayState {
  const item: FeedItem = { kind: "line", key: `l${s.nextKey}`, text, tone };
  return { ...s, items: [...s.items, item], nextKey: s.nextKey + 1 };
}

function addCard(s: PlayState, panel: Panel): PlayState {
  const item: FeedItem = { kind: "card", key: `c${s.nextKey}`, panel };
  return { ...s, items: [...s.items, item], nextKey: s.nextKey + 1 };
}

function flush(s: PlayState): PlayState {
  if (s.backlog === null) return s;
  const held = [...s.backlog.entries()].sort(([a], [b]) => a - b).map(([, block]) => block);
  const { shown, earlier, cut } = recent(held);
  let next: PlayState = { ...s, backlog: null, shown: new Set([...s.shown, ...s.backlog.keys()]) };
  const earlierItems: FeedItem[] = [];
  for (const block of earlier) {
    const [item, nextKey] = blockItem(next, block);
    earlierItems.push(item);
    next = { ...next, nextKey };
  }
  next = { ...next, earlier: [...earlierItems, ...next.earlier], earlierTurns: next.earlierTurns + cut };
  for (const block of shown) next = addBlock(next, block);
  return next;
}

function takeStored(s: PlayState, block: StoryBlock & { seq: number }): PlayState {
  if (s.backlog !== null) {
    const backlog = new Map(s.backlog);
    if (!backlog.has(block.seq)) backlog.set(block.seq, block);
    return { ...s, backlog, lastSeq: Math.max(s.lastSeq, block.seq) };
  }
  if (s.shown.has(block.seq)) return s; // already shown: the server replays from our last seq
  const next = { ...s, lastSeq: Math.max(s.lastSeq, block.seq), shown: new Set(s.shown).add(block.seq) };
  const after = s.items.findIndex((i) => i.kind === "block" && i.block.seq !== null && i.block.seq > block.seq);
  if (after < 0) return addBlock(next, block);
  // a replayed block a newer one overtook (the turn kept running while we reconnected): put it in its place
  const [item, nextKey] = blockItem(next, block);
  return { ...next, items: [...s.items.slice(0, after), item, ...s.items.slice(after)], nextKey };
}

const FORMS = new Set<ScreenKind>(["shop", "gear", "levelup"]);

function allScreens(s: PlayState): Screen[] {
  return s.screen ? [s.screen, ...s.queue] : s.queue;
}

function openScreen(s: PlayState, screen: Screen): PlayState {
  return s.screen === null ? { ...s, screen } : { ...s, queue: [...s.queue, screen] };
}

function mapScreens(s: PlayState, change: (screen: Screen) => Screen): PlayState {
  return { ...s, screen: s.screen && change(s.screen), queue: s.queue.map(change) };
}

function showScreen(s: PlayState, view: ScreenView): PlayState {
  const fightOpen = allScreens(s).some((x) => x.kind === "fight");
  if (view.kind === "fight") {
    if (fightOpen) {
      return {
        ...mapScreens(s, (x) => (x.kind === "fight" ? { ...x, view, pending: false, ended: "", error: "" } : x)),
        fightResent: true,
      };
    }
    const kept = allScreens(s).filter((x) => !FORMS.has(x.kind)); // the server refuses those now
    const fight: Screen = { kind: "fight", view, pending: false, ended: "", error: "" };
    return { ...s, screen: fight, queue: kept, fightResent: true };
  }
  if (view.kind === "loot") {
    return fightOpen ? { ...s, lootWaiting: view } : openScreen(s, { kind: "loot", view });
  }
  if (fightOpen) return s; // nothing opens over a fight
  if (view.kind === "camp") return openScreen(s, { kind: "camp", view });
  const kind = view.kind;
  const open = allScreens(s).some((x) => x.kind === kind);
  if (!open && s.dropping.includes(kind)) return { ...s, dropping: s.dropping.filter((k) => k !== kind) };
  if (open) {
    return mapScreens(s, (x) => (x.kind === kind ? ({ ...x, view, waiting: false, error: "" } as Screen) : x));
  }
  return openScreen(s, { kind, view, waiting: false, error: "" } as Screen);
}

function closeScreen(s: PlayState, kind: ScreenKind): PlayState {
  if (s.screen?.kind !== kind) return s;
  const closing = s.screen;
  let next: PlayState = { ...s, screen: s.queue[0] ?? null, queue: s.queue.slice(1) };
  if ("waiting" in closing && closing.waiting) next = { ...next, dropping: [...next.dropping, kind] };
  if (kind === "fight" && s.lootWaiting) {
    next = openScreen({ ...next, lootWaiting: null }, { kind: "loot", view: s.lootWaiting });
  }
  return next;
}

function showError(s: PlayState, message: string): PlayState {
  const freed = mapScreens(s, (x) => {
    if (x.kind === "fight") return { ...x, pending: false, error: message };
    if ("waiting" in x) return { ...x, waiting: false, error: message } as Screen;
    return x;
  });
  return addLine({ ...freed, quiet: [], busy: false, live: null, pendingAction: null }, message, "error");
}

function showPanel(s: PlayState, panel: Panel): PlayState {
  let next = s;
  if (panel.panel === HELP) next = { ...next, commands: panel.rows };
  if (panel.panel === PARTY) next = { ...next, members: memberNames(panel), party: panel };
  if ((TABS as readonly string[]).includes(panel.panel)) next = { ...next, tabs: { ...next.tabs, [panel.panel]: panel } };
  const asked = next.quiet.indexOf(panel.panel);
  if (asked >= 0) {
    return { ...next, quiet: next.quiet.filter((_, i) => i !== asked) }; // one reply per request
  }
  if (panel.panel === HELP) {
    panel = { ...panel, rows: [...panel.rows, ...localHelp(next.game?.sandbox ?? false)] };
  }
  return addCard(next, panel);
}

function onStatus(s: PlayState, status: StatusLine): PlayState {
  let next: PlayState = { ...s, status, rejoined: false };
  if (s.rejoined && s.screen?.kind === "fight" && !s.fightResent) {
    next = mapScreens(next, (x) => (x.kind === "fight" ? { ...x, ended: FIGHT_OVER, pending: false } : x));
    next = addLine(next, FIGHT_OVER, "warning");
  }
  return next;
}

function onServer(s: PlayState, m: ServerMessage): PlayState {
  if (m.type === "story" && m.seq !== null) return takeStored(s, m as StoryBlock & { seq: number });
  if (m.type === "narration_chunk") return { ...s, live: (s.live ?? "") + m.text };
  if (m.type === "welcome") return { ...s, game: m.game, currency: m.currency }; // before the backlog
  const next = flush(s);
  switch (m.type) {
    case "story":
      return addBlock(next, m);
    case "status":
      return onStatus(next, m);
    case "turn_done":
      return {
        ...next,
        busy: false,
        live: null,
        pendingAction: null,
        suggestions: m.suggestions,
        turnsDone: next.turnsDone + 1,
      };
    case "panel":
      return showPanel(next, m);
    case "catalog":
      return { ...next, catalog: m, members: m.members.length ? m.members : next.members };
    case "notice":
      return addLine(next, m.text, "notice");
    case "error":
      return showError(next, m.message);
    case "screen":
      return showScreen(next, m.view);
    default:
      return next;
  }
}

function onConnection(s: PlayState, state: ConnState): PlayState {
  const next = { ...s, connection: state };
  if (state.kind === "reconnecting") {
    const quiet = { ...next, busy: false, live: null };
    return s.connection.kind === "reconnecting" ? quiet : addLine(quiet, state.message, "warning"); // told once
  }
  if (state.kind !== "ended") return next;
  const ended = mapScreens(
    { ...next, ended: { code: state.code, message: state.message }, busy: false, live: null, pendingAction: null, lootWaiting: null },
    (x) => (x.kind === "fight" ? { ...x, ended: state.message, pending: false } : x),
  );
  return addLine(flush(ended), state.message, "error");
}

export function playReducer(s: PlayState, e: PlayEvent): PlayState {
  switch (e.t) {
    case "server":
      return onServer(s, e.m);
    case "opened": {
      const next: PlayState = {
        ...s,
        connection: { kind: "open" },
        backlog: s.lastSeq === 0 ? new Map() : null,
        busy: false,
        live: null,
        pendingAction: null,
        rejoined: e.reconnect,
        fightResent: false,
        quiet: e.reconnect ? [] : s.quiet,
      };
      return e.reconnect ? addLine(next, RECONNECTED, "good") : next;
    }
    case "connection":
      return onConnection(s, e.state);
    case "action":
      return { ...s, busy: true, suggestions: [], live: "", pendingAction: e.text };
    case "command":
      return {
        ...s,
        quiet: s.quiet.filter((q) => q !== e.name),
        dropping: s.dropping.filter((d) => d !== e.name),
      };
    case "quiet":
      return { ...s, quiet: [...s.quiet, e.name] }; // one entry per request in flight
    case "unquiet": {
      const at = s.quiet.lastIndexOf(e.name);
      return at < 0 ? s : { ...s, quiet: s.quiet.filter((_, i) => i !== at) };
    }
    case "waiting":
      return mapScreens(s, (x) => {
        if (x.kind !== e.kind) return x;
        if (x.kind === "fight") return { ...x, pending: true, error: "" };
        return { ...x, waiting: true, error: "" } as Screen;
      });
    case "closeScreen":
      return closeScreen(s, e.kind);
    case "showEarlier":
      return { ...s, items: [...s.earlier, ...s.items], earlier: [], earlierTurns: 0 };
    case "clear":
      return { ...s, items: [], earlier: [], earlierTurns: 0 };
    case "line":
      return addLine(s, e.text, e.tone);
    case "tab":
      return {
        ...s,
        tab: e.tab,
        tabMember: e.member,
        tabs: e.member === s.tabMember ? s.tabs : {}, // another member's tabs
      };
  }
}
