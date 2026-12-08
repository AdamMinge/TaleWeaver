/** The story as a journal page: blocks by kind, turn rules, cards, and the live narration. */
import { memo, useLayoutEffect, useRef } from "react";
import type { Panel, StoryBlock } from "../../protocol";
import { Rows } from "../../ui";
import { Picture } from "../../ui/Picture";
import type { FeedItem } from "../state";
import { RollLine } from "./RollView";

const LOSS = /^[-−]/;
const PREVIOUSLY = "Previously: ";

function paragraphs(text: string) {
  return text
    .split(/\n\s*\n/)
    .map((p) => p.trim())
    .filter(Boolean)
    .map((p, i) => <p key={i}>{p}</p>);
}

export const StoryBlockView = memo(function StoryBlockView({ block }: { block: StoryBlock }) {
  switch (block.kind) {
    case "player":
      return (
        <div className="st st-player fade-in">
          <span className="st-mark" aria-hidden="true">
            ›
          </span>
          <span>{block.text}</span>
        </div>
      );
    case "roll":
      if (block.roll) return <RollLine roll={block.roll} text={block.text} tone={block.tone ?? "none"} />;
      return (
        <div className={`st st-roll tone-${block.tone ?? "none"} fade-in`}>
          <span className="st-mark" aria-hidden="true">
            ◇
          </span>
          <span>{block.text}</span>
        </div>
      );
    case "change": {
      const loss = LOSS.test(block.text);
      return (
        <div className={`st st-change${loss ? " loss" : ""} fade-in`}>
          {!loss && (
            <span className="st-mark" aria-hidden="true">
              ✚
            </span>
          )}
          <span>{block.text}</span>
        </div>
      );
    }
    case "dialogue": {
      const portrait = block.speaker_picture ?? "";
      return (
        <figure
          className={`st st-dialogue voice-${voiceOf(block.speaker ?? "")}${portrait ? " with-portrait" : ""} fade-in`}
        >
          {portrait && (
            <span className="st-portrait">
              <Picture src={portrait} name={block.speaker ?? ""} size={48} />
            </span>
          )}
          <div className="st-said">
            {block.speaker && <figcaption className="st-speaker">{block.speaker}</figcaption>}
            <blockquote>{paragraphs(block.text)}</blockquote>
          </div>
        </figure>
      );
    }
    case "system":
      return (
        <div className={`st st-system${block.text.startsWith(PREVIOUSLY) ? " st-previously" : ""} fade-in`}>
          {paragraphs(block.text)}
        </div>
      );
    default:
      return <div className="st st-narration fade-in">{paragraphs(block.text)}</div>;
  }
});

export const Card = memo(function Card({ panel }: { panel: Panel }) {
  return (
    <section className="card fade-in" role="region" aria-label={panel.title}>
      <Picture src={panel.picture} name={panel.title} size={120} shape="card" />
      <h3 className="card-title">{panel.title}</h3>
      {panel.rows.length > 0 ? <Rows rows={panel.rows} /> : <p className="muted">Nothing yet.</p>}
    </section>
  );
});

function TurnRule({ turn }: { turn: number }) {
  return (
    <div className="turn-rule" aria-hidden="true">
      <span>{turn === 0 ? "the beginning" : `turn ${turn}`}</span>
    </div>
  );
}

function ItemView({ item }: { item: FeedItem }) {
  if (item.kind === "block") return <StoryBlockView block={item.block} />;
  if (item.kind === "card") return <Card panel={item.panel} />;
  return <p className={`feed-line line-${item.tone} fade-in`}>{item.text}</p>;
}

export const VOICES = 6;

/** A speaker's voice (0–5): the same name always gets the same colour. */
export function voiceOf(speaker: string): number {
  let h = 0;
  for (const ch of speaker.trim().toLowerCase()) h = (h * 31 + ch.codePointAt(0)!) >>> 0;
  return h % VOICES;
}

export function StoryFeed({
  items,
  earlierTurns,
  onShowEarlier,
  live,
  pendingAction,
  busy,
}: {
  items: FeedItem[];
  earlierTurns: number;
  onShowEarlier: () => void;
  live: string | null;
  pendingAction: string | null;
  busy: boolean;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const stuck = useRef(true); // following the newest line unless the player scrolled up

  useLayoutEffect(() => {
    const el = scroller.current;
    if (el && stuck.current) el.scrollTop = el.scrollHeight;
  }, [items, live, pendingAction]);

  let turn: number | null = null;
  const rows = items.map((item) => {
    const blockTurn = item.kind === "block" ? item.block.turn : null;
    const rule = blockTurn !== null && blockTurn !== turn ? blockTurn : null;
    if (blockTurn !== null) turn = blockTurn;
    return (
      <div key={item.key} className="feed-item">
        {rule !== null && <TurnRule turn={rule} />}
        <ItemView item={item} />
      </div>
    );
  });

  return (
    <div
      className="feed"
      ref={scroller}
      onScroll={(e) => {
        const el = e.currentTarget;
        stuck.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
      }}
    >
      <div className="feed-page" role="log" aria-live="polite" aria-label="The story">
        {earlierTurns > 0 && (
          <button type="button" className="btn btn-quiet btn-small feed-earlier" onClick={onShowEarlier}>
            Show {earlierTurns} earlier {earlierTurns === 1 ? "turn" : "turns"}
          </button>
        )}
        {rows}
        {pendingAction !== null && (
          <div className="st st-player st-pending">
            <span className="st-mark" aria-hidden="true">
              ›
            </span>
            <span>{pendingAction}</span>
          </div>
        )}
        {live !== null && live !== "" && (
          <div className="st st-narration st-live">
            {paragraphs(live)}
            <span className="caret" aria-hidden="true" />
          </div>
        )}
        {busy && !live && (
          <p className="feed-thinking" aria-hidden="true">
            <span>✦</span>
            <span>✦</span>
            <span>✦</span>
          </p>
        )}
      </div>
    </div>
  );
}
