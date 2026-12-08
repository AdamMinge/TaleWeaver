/** Playing one game: the connection, the story, the journal, the input and the screens. */
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { sessionGone } from "../api/http";
import { PlayConnection, playUrl, type ConnectionOptions } from "../play/connection";
import { InvalidInput, parseInput } from "../play/input";
import {
  MEMBER_TABS,
  NOT_CONNECTED,
  TAB_COMMANDS,
  TABS,
  canAct,
  initialState,
  playReducer,
  type FormKind,
  type ScreenKind,
  type Tab,
} from "../play/state";
import { CommandInput, Suggestions } from "../play/ui/CommandInput";
import { SceneBanner } from "../play/ui/SceneBanner";
import { SidePanel } from "../play/ui/SidePanel";
import { StatusBar, THINKING } from "../play/ui/StatusBar";
import { StoryFeed } from "../play/ui/StoryFeed";
import "../play/ui/play.css";
import { CLOSE_UNAUTHORIZED, type ClientMessage, type UserInfo } from "../protocol";
import type { Navigate } from "../routing";
import { ScreenHost, type ScreenActions } from "../screens/ScreenHost";

export interface ConnectionLike {
  start(): void;
  send(message: ClientMessage): boolean;
  close(): void;
}
export type Connect = (url: string, options: ConnectionOptions) => ConnectionLike;

const realConnect: Connect = (url, options) => new PlayConnection(url, options);
const INVALID = "That's too long or not valid.";
export const REST = "We make camp and rest."; // the GM judges whether it's safe

export function Play({
  gameId,
  command,
  navigate,
  connect = realConnect,
}: {
  user: UserInfo;
  gameId: string;
  command: string;
  navigate: Navigate;
  connect?: Connect;
}) {
  const [state, dispatch] = useReducer(playReducer, undefined, initialState);
  const [panelOpen, setPanelOpen] = useState(false);
  const stateRef = useRef(state);
  stateRef.current = state;
  const connRef = useRef<ConnectionLike | null>(null);
  const firstCommand = useRef(command);

  const send = useCallback((message: ClientMessage) => connRef.current?.send(message) ?? false, []);

  const quietly = useCallback(
    (name: string, args: string[] = [], panel = name) => {
      dispatch({ t: "quiet", name: panel });
      if (!send({ type: "command", name, args })) dispatch({ t: "unquiet", name: panel });
    },
    [send],
  );

  const fetchTab = useCallback(
    (tab: Tab | null, member: string) => {
      if (tab === null) return;
      const args = member && MEMBER_TABS.has(tab) ? [member] : [];
      quietly(TAB_COMMANDS[tab] ?? tab, args, tab);
    },
    [quietly],
  );

  const refresh = useCallback(() => {
    quietly("party");
    fetchTab(stateRef.current.tab, stateRef.current.tabMember);
  }, [quietly, fetchTab]);

  // the connection, for as long as this game is open
  useEffect(() => {
    const conn = connect(playUrl(gameId), {
      afterSeq: () => stateRef.current.lastSeq,
      onMessage: (m) => dispatch({ t: "server", m }),
      onOpen: (reconnect) => {
        dispatch({ t: "opened", reconnect });
        quietly("help");
        quietly("party");
        fetchTab(stateRef.current.tab, stateRef.current.tabMember);
        const open = stateRef.current.screen;
        if (reconnect && open) resync(open, send); // answers lost with the old connection
      },
      onState: (s) => {
        dispatch({ t: "connection", state: s });
        if (s.kind === "ended" && s.code === CLOSE_UNAUTHORIZED) sessionGone();
      },
    });
    connRef.current = conn;
    conn.start();
    return () => {
      connRef.current = null;
      conn.close();
    };
  }, [gameId, connect, quietly, fetchTab, send]);

  // a test game's command: once, when the first status line says the game is up
  useEffect(() => {
    if (!state.status || !firstCommand.current) return;
    const line = firstCommand.current;
    firstCommand.current = "";
    const parsed = parseInput(line, []);
    if (parsed.kind === "send" && parsed.message.type === "command") {
      dispatch({ t: "command", name: parsed.message.name });
      send(parsed.message);
    }
  }, [state.status, send]);

  // after each turn, and whenever a screen opens or closes, the journal catches up
  const screenKind = state.screen?.kind ?? "";
  const seen = useRef({ turns: 0, screen: "" });
  useEffect(() => {
    const changed = state.turnsDone !== seen.current.turns || screenKind !== seen.current.screen;
    seen.current = { turns: state.turnsDone, screen: screenKind };
    if (changed) refresh();
  }, [state.turnsDone, screenKind, refresh]);

  const leave = useCallback(() => {
    navigate(stateRef.current.game?.sandbox ? { page: "test" } : { page: "games" });
  }, [navigate]);

  const act = useCallback(
    (text: string): boolean => {
      const why = canAct(stateRef.current);
      if (why) {
        dispatch({ t: "line", text: why, tone: "warning" });
        return false;
      }
      if (!send({ type: "action", text })) {
        dispatch({ t: "line", text: NOT_CONNECTED, tone: "warning" });
        return false;
      }
      dispatch({ t: "action", text });
      return true;
    },
    [send],
  );

  const runCommand = useCallback(
    (name: string, args: string[] = []) => {
      dispatch({ t: "command", name });
      if (!send({ type: "command", name, args })) dispatch({ t: "line", text: NOT_CONNECTED, tone: "warning" });
    },
    [send],
  );

  const submit = (line: string): boolean => {
    let parsed;
    try {
      parsed = parseInput(line, stateRef.current.suggestions);
    } catch (e) {
      if (!(e instanceof InvalidInput)) throw e;
      dispatch({ t: "line", text: INVALID, tone: "error" });
      return false;
    }
    if (parsed.kind === "none") return true;
    if (parsed.kind === "local") {
      if (parsed.name === "quit") leave();
      else dispatch({ t: "clear" });
      return true;
    }
    if (parsed.message.type === "command") {
      runCommand(parsed.message.name, parsed.message.args ?? []);
      return true;
    }
    return act(parsed.message.text);
  };

  const selectTab = useCallback(
    (tab: Tab | null, member: string) => {
      dispatch({ t: "tab", tab, member });
      fetchTab(tab, member);
      if (tab !== null) setPanelOpen(true);
    },
    [fetchTab],
  );

  // Alt+1 … Alt+8 open the journal's pages (not while a screen is open)
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!event.altKey || stateRef.current.screen) return;
      const n = Number(event.key);
      if (Number.isInteger(n) && n >= 1 && n <= TABS.length) {
        event.preventDefault();
        selectTab(TABS[n - 1]!, stateRef.current.tabMember);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selectTab]);

  const actions: ScreenActions = {
    send: (kind: FormKind | "fight", message: ClientMessage) => {
      if (send(message)) dispatch({ t: "waiting", kind });
      else dispatch({ t: "line", text: NOT_CONNECTED, tone: "warning" });
    },
    close: (kind: ScreenKind) => dispatch({ t: "closeScreen", kind }),
    command: runCommand,
    rest: () => void act(REST),
  };

  const test = state.game?.sandbox ?? false;
  const connection = state.connection;
  const stateText =
    connection.kind === "connecting"
      ? "Connecting…"
      : connection.kind === "reconnecting"
        ? "Reconnecting…"
        : connection.kind === "ended"
          ? ""
          : state.busy
            ? THINKING
            : "";
  const leaveLabel = test ? "Scenarios" : "Your games";

  return (
    <div className="play">
      <StatusBar
        title={state.game?.title ?? ""}
        status={state.status}
        state={stateText}
        test={test}
        onLeave={leave}
        onTogglePanel={() => setPanelOpen((o) => !o)}
        onLuck={() => runCommand("luck")}
        leaveLabel={leaveLabel}
      />
      <div className="play-main">
        <section className="play-story" aria-label="Story">
          <SceneBanner status={state.status} />
          <StoryFeed
            items={state.items}
            earlierTurns={state.earlierTurns}
            onShowEarlier={() => dispatch({ t: "showEarlier" })}
            live={state.live}
            pendingAction={state.pendingAction}
            busy={state.busy}
          />
          <div className="play-bottom">
            {state.ended ? (
              <div className="ended fade-in">
                <p className="error-line">{state.ended.message}</p>
                <button type="button" className="btn btn-primary" onClick={leave}>
                  {test ? "Back to the scenarios" : "Back to your games"}
                </button>
              </div>
            ) : (
              <>
                <Suggestions items={state.suggestions} onPick={(text) => void act(text)} />
                <CommandInput
                  catalog={state.catalog}
                  disabled={connection.kind === "ended"}
                  onSubmit={submit}
                  focusKey={state.screen === null}
                />
              </>
            )}
          </div>
        </section>
        <SidePanel
          party={state.party}
          members={state.members}
          tab={state.tab}
          member={state.tabMember}
          panels={state.tabs}
          open={panelOpen}
          onTab={selectTab}
          onClose={() => setPanelOpen(false)}
        />
      </div>
      <ScreenHost
        screen={state.screen}
        status={state.status}
        connection={connection}
        actions={actions}
      />
    </div>
  );
}

/** After a reconnect, an open form asks again for what it showed. */
function resync(screen: NonNullable<ReturnType<typeof initialState>["screen"]>, send: (m: ClientMessage) => boolean) {
  const view = screen.view;
  if (view.kind === "shop") {
    send({ type: "shop", merchant: view.merchant, action: "look", buys: view.buys, sells: view.sells, member: view.member });
  } else if (view.kind === "gear") {
    send({ type: "gear", member: view.member, action: "look" });
  } else if (view.kind === "levelup") {
    send({ type: "levelup", member: view.member, action: "look", raises: view.raises, ranks: view.ranks, learn: view.learn });
  }
}
