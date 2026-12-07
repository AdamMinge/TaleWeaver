import { useEffect, useState } from "react";
import { ApiError, api } from "../api/http";
import type { ScenarioInfo } from "../protocol";
import type { Navigate } from "../routing";
import { Alert, messageOf } from "./Frame";

const ADMINS_ONLY = "Test mode is for admins.";
const NO_TEST_MODE = "This server has no test mode.";

function explain(error: unknown): string {
  if (error instanceof ApiError && error.status === 403) return ADMINS_ONLY;
  if (error instanceof ApiError && error.status === 404) return NO_TEST_MODE;
  return messageOf(error);
}

export function TestMode({ navigate }: { navigate: Navigate }) {
  const [scenarios, setScenarios] = useState<ScenarioInfo[] | null>(null);
  const [error, setError] = useState("");
  const [starting, setStarting] = useState("");

  useEffect(() => {
    api
      .scenarios()
      .then(setScenarios)
      .catch((e: unknown) => setError(explain(e)));
  }, []);

  const start = async (scenario: ScenarioInfo) => {
    setStarting(scenario.id);
    setError("");
    try {
      const started = await api.startScenario(scenario.id);
      navigate({ page: "play", gameId: started.game.id, command: started.command });
    } catch (e) {
      setError(explain(e));
      setStarting("");
    }
  };

  return (
    <section className="games fade-in">
      <div className="games-head">
        <div>
          <p className="label">Test mode · no game master</p>
          <h1 className="games-title">Prepared scenarios</h1>
        </div>
        <button type="button" className="btn btn-quiet" onClick={() => navigate({ page: "games" })}>
          Back to your games
        </button>
      </div>
      <Alert text={error} />
      <ul className="scenario-list">
        {scenarios?.map((s) => (
          <li key={s.id}>
            <button
              type="button"
              className="scenario box"
              disabled={starting !== ""}
              onClick={() => void start(s)}
            >
              <span className="scenario-opens label">{s.opens}</span>
              <span className="choice-name">{s.title}</span>
              <span className="choice-text">{s.summary}</span>
              {starting === s.id && <span className="muted">Setting the scene…</span>}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
