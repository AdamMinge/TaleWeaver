/** The journal beside the story: the party, then Stats … Notes for the hero or a member. */
import { useSyncExternalStore } from "react";
import type { Panel } from "../../protocol";
import { Bar, Rows } from "../../ui";
import { Picture } from "../../ui/Picture";
import { MEMBER_TABS, TABS, type Tab } from "../state";

/** Under 1000 px the journal is a drawer (play.css): closed, it must not take focus. */
const DRAWER = "(max-width: 1000px)";

function useDrawer(): boolean {
  return useSyncExternalStore(
    (changed) => {
      const query = window.matchMedia?.(DRAWER);
      query?.addEventListener("change", changed);
      return () => query?.removeEventListener("change", changed);
    },
    () => window.matchMedia?.(DRAWER).matches ?? false,
  );
}

const LABEL: Record<Tab, string> = {
  stats: "Stats",
  skills: "Skills",
  abilities: "Abilities",
  gear: "Gear",
  inventory: "Inventory",
  journal: "Journal",
  codex: "Codex",
  notes: "Notes",
};

function numbers(text: string, key: string): [number, number] | null {
  const found = new RegExp(`${key} (-?\\d+)/(\\d+)`).exec(text);
  return found ? [Number(found[1]), Number(found[2])] : null;
}

function PartyMember({ label, value, picture }: { label: string; value: string; picture: string }) {
  const at = label.lastIndexOf(" L");
  const name = at > 0 ? label.slice(0, at) : label;
  const level = at > 0 ? label.slice(at + 1) : "";
  const hp = numbers(value, "HP");
  const mp = numbers(value, "MP");
  return (
    <li className={`member${hp && hp[0] <= 0 ? " down" : ""}`}>
      <Picture src={picture} name={name} size={34} />
      <div className="member-text">
        <div className="member-line">
          <span className="member-name">{name}</span>
          <span className="muted">{level}</span>
        </div>
        {hp && <Bar value={hp[0]} max={hp[1]} kind="hp" label="HP" />}
        {mp && mp[1] > 0 && <Bar value={mp[0]} max={mp[1]} kind="mp" label="MP" />}
        {!hp && <span className="muted">{value}</span>}
      </div>
    </li>
  );
}

export function SidePanel({
  party,
  place = null,
  members,
  tab,
  member,
  panels,
  open,
  onTab,
  onClose,
}: {
  party: Panel | null;
  place?: { name: string; picture: string } | null; // where the party is, for the banner
  members: string[];
  tab: Tab | null;
  member: string;
  panels: Partial<Record<string, Panel>>;
  open: boolean;
  onTab: (tab: Tab, member: string) => void;
  onClose: () => void;
}) {
  const drawer = useDrawer();
  const panel = tab ? panels[tab] : undefined;
  const whose = tab !== null && MEMBER_TABS.has(tab) && members.length > 1;
  return (
    <aside className={`side${open ? " open" : ""}`} aria-label="Journal" inert={drawer && !open}>
      <button type="button" className="btn btn-quiet btn-small side-close" onClick={onClose}>
        Close
      </button>
      <section className="side-party" role="region" aria-label="Party">
        {place && <Picture src={place.picture} name={place.name} size={96} shape="banner" />}
        <h2 className="label">Party</h2>
        <ul className="members">
          {party?.rows.map(([label, value], i) =>
            value === "" ? null : (
              <PartyMember key={label} label={label} value={value} picture={party.pictures[i] ?? ""} />
            ),
          )}
        </ul>
      </section>
      <div className="tabs" role="tablist" aria-label="Journal pages">
        {TABS.map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            aria-selected={t === tab}
            className={`tab${t === tab ? " chosen" : ""}`}
            onClick={() => onTab(t, member)}
          >
            {LABEL[t]}
          </button>
        ))}
      </div>
      {tab === null ? (
        <p className="side-hint muted">Pick a page of the journal. Alt+1 to Alt+8 work too.</p>
      ) : (
        <div className="tab-body" role="tabpanel" aria-label={LABEL[tab]}>
          {whose && (
            <label className="whose">
              <span className="label">Whose</span>
              <select className="select" value={member} onChange={(e) => onTab(tab, e.target.value)}>
                {members.map((m, i) => (
                  <option key={m} value={i === 0 ? "" : m}>
                    {m}
                  </option>
                ))}
              </select>
            </label>
          )}
          {panel ? (
            <>
              <Picture src={panel.picture} name={panel.title} size={120} shape="card" />
              {panel.title && panel.title !== LABEL[tab] && <h3 className="tab-title">{panel.title}</h3>}
              <Rows rows={panel.rows} />
            </>
          ) : (
            <p className="muted">Turning the page…</p>
          )}
        </div>
      )}
    </aside>
  );
}
