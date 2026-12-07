import { useEffect, useState } from "react";
import { api } from "../api/http";
import type { GameSummary, UserInfo } from "../protocol";
import type { Navigate } from "../routing";
import { Sheet } from "../ui";
import { Picture } from "../ui/Picture";
import { Alert, messageOf } from "./Frame";

const ago = new Intl.RelativeTimeFormat("en", { numeric: "auto" });

export function whenPlayed(iso: string, now = Date.now()): string {
  const minutes = Math.round((new Date(iso).getTime() - now) / 60000);
  if (Math.abs(minutes) < 60) return ago.format(minutes, "minute");
  const hours = Math.round(minutes / 60);
  if (Math.abs(hours) < 24) return ago.format(hours, "hour");
  const days = Math.round(hours / 24);
  if (Math.abs(days) < 30) return ago.format(days, "day");
  return new Date(iso).toLocaleDateString("en", { day: "numeric", month: "short", year: "numeric" });
}

export function Games({ user, navigate }: { user: UserInfo; navigate: Navigate }) {
  const [games, setGames] = useState<GameSummary[] | null>(null);
  const [error, setError] = useState("");
  const [archiving, setArchiving] = useState<GameSummary | null>(null);

  useEffect(() => {
    let live = true;
    api
      .games()
      .then((list) => {
        if (!live) return;
        const mine = list.filter((g) => !g.sandbox);
        mine.sort((a, b) => b.last_played_at.localeCompare(a.last_played_at));
        setGames(mine);
      })
      .catch((e: unknown) => live && setError(messageOf(e)));
    return () => {
      live = false;
    };
  }, []);

  const archive = async (target: GameSummary) => {
    setArchiving(null);
    try {
      await api.archiveGame(target.id);
      setGames((list) => (list ?? []).filter((g) => g.id !== target.id));
    } catch (e) {
      setError(messageOf(e));
    }
  };

  return (
    <section className="games fade-in">
      <div className="games-head">
        <div>
          <p className="label">Your tales</p>
          <h1 className="games-title">Choose where to pick up the thread</h1>
        </div>
        <div className="games-actions">
          {user.role === "admin" && (
            <button type="button" className="btn" onClick={() => navigate({ page: "test" })}>
              Test mode
            </button>
          )}
          <button type="button" className="btn btn-primary" onClick={() => navigate({ page: "new" })}>
            New game
          </button>
        </div>
      </div>
      <Alert text={error} />
      {games === null && !error && <p className="muted">Opening the journal…</p>}
      {games?.length === 0 && (
        <div className="games-empty box">
          <p className="story-serif">No tales yet. Every journal starts with a blank page.</p>
          <button type="button" className="btn btn-primary" onClick={() => navigate({ page: "new" })}>
            Begin your first tale
          </button>
        </div>
      )}
      <ul className="game-list">
        {games?.map((g) => (
          <li key={g.id} className="game-card box">
            <Picture src={g.hero_picture} name={g.hero_name} size={52} />
            <div className="game-card-text">
              <h3 className="game-card-title">{g.title}</h3>
              <p className="muted">
                {g.hero_name} · level {g.hero_level} · {g.pack_id.replaceAll("_", " ")}
              </p>
              <p className="game-card-when">last played {whenPlayed(g.last_played_at)}</p>
            </div>
            <div className="game-card-actions">
              <button
                type="button"
                className="btn btn-primary"
                aria-label={`Continue ${g.title}`}
                onClick={() => navigate({ page: "play", gameId: g.id })}
              >
                Continue
              </button>
              <button type="button" className="btn btn-quiet btn-danger btn-small" onClick={() => setArchiving(g)}>
                Archive
              </button>
            </div>
          </li>
        ))}
      </ul>
      {archiving && (
        <Sheet
          title="Archive"
          narrow
          onClose={() => setArchiving(null)}
          footer={
            <>
              <button type="button" className="btn" data-autofocus onClick={() => setArchiving(null)}>
                Keep it
              </button>
              <button type="button" className="btn btn-danger" onClick={() => void archive(archiving)}>
                Archive
              </button>
            </>
          }
        >
          <p>Archive “{archiving.title}”?</p>
          <p className="muted">It leaves your list of games.</p>
        </Sheet>
      )}
    </section>
  );
}
