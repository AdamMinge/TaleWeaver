import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api/http";
import type { ArchetypeInfo, GameOptionsInfo, PackInfo } from "../protocol";
import type { Navigate } from "../routing";
import { Alert, messageOf } from "./Frame";

const NEEDS_A_NAME = "Your hero needs a name.";
const LANGUAGE = "Narration language: 2 to 30 letters.";

export function NewGame({ navigate }: { navigate: Navigate }) {
  const [packs, setPacks] = useState<PackInfo[] | null>(null);
  const [packId, setPackId] = useState("");
  const [archetypes, setArchetypes] = useState<ArchetypeInfo[] | null>(null);
  const [archetypeId, setArchetypeId] = useState("");
  const [hero, setHero] = useState("");
  const [title, setTitle] = useState("");
  const [premise, setPremise] = useState("");
  const [options, setOptions] = useState<Required<GameOptionsInfo>>({
    narration_language: "English",
    suggestions: true,
    rolls: "normal",
    permadeath: false,
  });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .packs()
      .then((list) => {
        const first = list.find((p) => p.default) ?? list[0];
        setPacks(first ? [first, ...list.filter((p) => p !== first)] : []);
        setPackId(first?.pack_id ?? "");
      })
      .catch((e: unknown) => setError(messageOf(e)));
  }, []);

  useEffect(() => {
    if (!packId) return;
    let live = true;
    setArchetypes(null);
    api
      .archetypes(packId)
      .then((list) => {
        if (!live) return;
        setArchetypes(list);
        setArchetypeId(list[0]?.id ?? "");
      })
      .catch((e: unknown) => live && setError(messageOf(e)));
    return () => {
      live = false;
    };
  }, [packId]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!hero.trim()) return setError(NEEDS_A_NAME);
    const language = options.narration_language.trim();
    if (language.length < 2 || language.length > 30) return setError(LANGUAGE);
    setBusy(true);
    setError("");
    try {
      const created = await api.createGame({
        pack_id: packId,
        archetype_id: archetypeId,
        hero_name: hero.trim(),
        title: title.trim(),
        premise: premise.trim(),
        options: { ...options, narration_language: language },
      });
      navigate({ page: "play", gameId: created.id });
    } catch (e) {
      setError(messageOf(e));
      setBusy(false);
    }
  };

  const set = <K extends keyof GameOptionsInfo>(key: K, value: Required<GameOptionsInfo>[K]) =>
    setOptions((o) => ({ ...o, [key]: value }));

  return (
    <form className="new-game fade-in" onSubmit={submit} noValidate>
      <div className="games-head">
        <div>
          <p className="label">A new tale</p>
          <h1 className="games-title">Who sets out, and into which world?</h1>
        </div>
        <button type="button" className="btn btn-quiet" onClick={() => navigate({ page: "games" })}>
          Back to your games
        </button>
      </div>

      <fieldset className="choice-group">
        <legend className="label">The world</legend>
        {packs === null && !error && <p className="muted">Unrolling the maps…</p>}
        <div className="choice-grid">
          {packs?.map((p) => (
            <label key={p.pack_id} className={`choice box${p.pack_id === packId ? " chosen" : ""}`}>
              <input
                type="radio"
                name="pack"
                value={p.pack_id}
                checked={p.pack_id === packId}
                onChange={() => setPackId(p.pack_id)}
              />
              <span className="choice-name">{p.name}</span>
              <span className="choice-text">{p.description}</span>
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset className="choice-group">
        <legend className="label">The calling</legend>
        {archetypes === null && packId && <p className="muted">Reading the rolls…</p>}
        <div className="choice-grid">
          {archetypes?.map((a) => (
            <label key={a.id} className={`choice box${a.id === archetypeId ? " chosen" : ""}`}>
              <input
                type="radio"
                name="archetype"
                value={a.id}
                checked={a.id === archetypeId}
                onChange={() => setArchetypeId(a.id)}
              />
              <span className="choice-name">{a.name}</span>
              <span className="choice-stats">
                {Object.entries(a.attributes).map(([k, v]) => (
                  <span key={k}>
                    {k} <b>{v}</b>
                  </span>
                ))}
              </span>
              {Object.keys(a.skills).length > 0 && (
                <span className="choice-text">
                  {Object.entries(a.skills)
                    .map(([k, v]) => `${k.replaceAll("_", " ")} ${v}`)
                    .join(" · ")}
                </span>
              )}
              {a.abilities.length > 0 && <span className="choice-text">✦ {a.abilities.join(", ")}</span>}
            </label>
          ))}
        </div>
      </fieldset>

      <div className="form-columns">
        <fieldset className="choice-group">
          <legend className="label">The hero</legend>
          <label className="field">
            <span className="label">Hero name</span>
            <input className="input" value={hero} onChange={(e) => setHero(e.target.value)} maxLength={60} />
          </label>
          <label className="field">
            <span className="label">Title (optional)</span>
            <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} />
          </label>
          <label className="field">
            <span className="label">Premise (optional)</span>
            <textarea
              className="textarea"
              value={premise}
              onChange={(e) => setPremise(e.target.value)}
              maxLength={2000}
              placeholder="A debt, a missing brother, a map with one corner burnt…"
            />
          </label>
        </fieldset>
        <fieldset className="choice-group">
          <legend className="label">How it is told</legend>
          <label className="field">
            <span className="label">Narration language</span>
            <input
              className="input"
              value={options.narration_language}
              onChange={(e) => set("narration_language", e.target.value)}
              maxLength={30}
            />
          </label>
          <label className="field">
            <span className="label">Rolls shown</span>
            <select
              className="select"
              value={options.rolls}
              onChange={(e) => set("rolls", e.target.value as "few" | "normal" | "many")}
            >
              <option value="few">few</option>
              <option value="normal">normal</option>
              <option value="many">many</option>
            </select>
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={options.suggestions}
              onChange={(e) => set("suggestions", e.target.checked)}
            />
            Suggested actions
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={options.permadeath}
              onChange={(e) => set("permadeath", e.target.checked)}
            />
            Permadeath
          </label>
        </fieldset>
      </div>

      <div className="form-foot">
        <Alert text={error} />
        <button type="submit" className="btn btn-primary" disabled={busy || !archetypeId}>
          Begin the tale
        </button>
      </div>
    </form>
  );
}
