import { useEffect, useMemo, useState, type FormEvent } from "react";
import { api } from "../api/http";
import type { ArchetypeInfo, GameOptionsInfo, PackInfo } from "../protocol";
import { Picture } from "../ui/Picture";
import type { Navigate } from "../routing";
import { Bar } from "../ui";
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
        title: title.trim() || `The tale of ${hero.trim()}`,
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
        {archetypes && (
          <Callings archetypes={archetypes} chosen={archetypeId} onChoose={setArchetypeId} />
        )}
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
            <input
              className="input"
              value={title}
              placeholder={hero.trim() ? `The tale of ${hero.trim()}` : ""}
              onChange={(e) => setTitle(e.target.value)}
              maxLength={120}
            />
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

const words = (id: string) => id.replaceAll("_", " ");

/** Packs bring dozens of callings: a list to search beside the chosen one's details. */
function Callings({
  archetypes,
  chosen,
  onChoose,
}: {
  archetypes: ArchetypeInfo[];
  chosen: string;
  onChoose: (id: string) => void;
}) {
  const [find, setFind] = useState("");
  const shown = useMemo(() => {
    const wanted = find.trim().toLowerCase();
    if (!wanted) return archetypes;
    return archetypes.filter(
      (a) =>
        a.name.toLowerCase().includes(wanted) ||
        Object.keys(a.skills).some((k) => words(k).includes(wanted)) ||
        a.abilities.some((ab) => words(ab).toLowerCase().includes(wanted)),
    );
  }, [archetypes, find]);
  const highest = useMemo(() => {
    const top: Record<string, number> = {};
    for (const a of archetypes) for (const [k, v] of Object.entries(a.attributes)) top[k] = Math.max(top[k] ?? 0, v);
    return top;
  }, [archetypes]);
  const detail = archetypes.find((a) => a.id === chosen);
  return (
    <div className="calling">
      <div className="calling-pick">
        <input
          className="input"
          aria-label="Find a calling"
          placeholder={`Find a calling among ${archetypes.length}…`}
          value={find}
          onChange={(e) => setFind(e.target.value)}
        />
        <div className="calling-options">
          {shown.map((a) => (
            <label key={a.id} className={`calling-option pictured${a.id === chosen ? " chosen" : ""}`}>
              <input
                type="radio"
                name="archetype"
                value={a.id}
                checked={a.id === chosen}
                onChange={() => onChoose(a.id)}
              />
              <Picture src={a.picture} name={a.name} size={36} />
              <span className="calling-name">{a.name}</span>
              <span className="calling-hint">{a.abilities.map(words).join(", ")}</span>
            </label>
          ))}
          {shown.length === 0 && <p className="muted">No calling by that name.</p>}
        </div>
      </div>
      {detail && (
        <section className="calling-detail box" role="region" aria-label={detail.name}>
          <Picture src={detail.picture} name={detail.name} size={140} shape="card" />
          <h3 className="choice-name">{detail.name}</h3>
          <dl className="calling-attributes">
            {Object.entries(detail.attributes).map(([k, v]) => (
              <div key={k} className="calling-attribute">
                <dt>{k}</dt>
                <dd>{v}</dd>
                <Bar value={v} max={highest[k] ?? v} kind="xp" label={k} />
              </div>
            ))}
          </dl>
          {Object.keys(detail.skills).length > 0 && (
            <>
              <h4 className="label">Skills</h4>
              <p className="calling-list-text">
                {Object.entries(detail.skills)
                  .map(([k, v]) => `${words(k)} ${v}`)
                  .join(" · ")}
              </p>
            </>
          )}
          {detail.abilities.length > 0 && (
            <>
              <h4 className="label">Abilities</h4>
              <p className="calling-list-text">✦ {detail.abilities.map(words).join(", ")}</p>
            </>
          )}
        </section>
      )}
    </div>
  );
}
