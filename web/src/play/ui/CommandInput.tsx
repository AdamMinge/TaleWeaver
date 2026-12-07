/** Where the player writes: Enter acts, Shift+Enter breaks a line, "/" completes commands
 * from the server's catalogue, ↑ brings back what was sent before. */
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import type { CommandCatalog } from "../../protocol";
import { completions } from "../complete";

export function CommandInput({
  catalog,
  disabled,
  onSubmit,
  focusKey,
}: {
  catalog: CommandCatalog | null;
  disabled: boolean;
  onSubmit: (line: string) => boolean; // false: keep the text
  focusKey?: unknown; // focus again when this changes
}) {
  const [text, setText] = useState("");
  const [chosen, setChosen] = useState(-1); // -1: nothing highlighted by the player
  const [closed, setClosed] = useState(false);
  const history = useRef<string[]>([]);
  const back = useRef(-1);
  const area = useRef<HTMLTextAreaElement>(null);
  const listId = useId();

  const options = useMemo(() => (closed ? [] : completions(text, catalog)), [text, catalog, closed]);

  useEffect(() => {
    if (!disabled) area.current?.focus();
  }, [disabled, focusKey]);

  useEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [text]);

  const change = (value: string) => {
    setText(value);
    setChosen(-1);
    setClosed(false);
    back.current = -1;
  };

  const take = (index: number) => {
    const option = options[Math.max(0, index)];
    if (option) change(option.text);
  };

  const submit = () => {
    if (onSubmit(text)) {
      if (text.trim()) history.current = [text.trim(), ...history.current.filter((h) => h !== text.trim())].slice(0, 50);
      change("");
    }
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (options.length > 0) {
      if (event.key === "Tab") {
        event.preventDefault();
        take(chosen);
        return;
      }
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const step = event.key === "ArrowDown" ? 1 : -1;
        setChosen((c) => (c + step + options.length) % options.length);
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        setClosed(true);
        return;
      }
      if (event.key === "Enter" && !event.shiftKey && chosen >= 0) {
        event.preventDefault();
        take(chosen);
        return;
      }
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
      return;
    }
    const atStart = event.currentTarget.selectionStart === 0 && event.currentTarget.selectionEnd === 0;
    if (event.key === "ArrowUp" && (atStart || text === "") && history.current.length) {
      event.preventDefault();
      back.current = Math.min(back.current + 1, history.current.length - 1);
      setText(history.current[back.current]!);
    } else if (event.key === "ArrowDown" && back.current >= 0) {
      event.preventDefault();
      back.current -= 1;
      setText(back.current >= 0 ? history.current[back.current]! : "");
    }
  };

  return (
    <div className="command">
      {options.length > 0 && (
        <ul className="complete" role="listbox" id={listId} aria-label="Commands">
          {options.map((o, i) => (
            <li
              key={o.text + i}
              role="option"
              aria-selected={i === chosen}
              className={i === chosen ? "chosen" : ""}
              onMouseDown={(e) => {
                e.preventDefault();
                take(i);
                area.current?.focus();
              }}
            >
              <span className="complete-label">{o.label}</span>
              {o.note && <span className="complete-note">{o.note}</span>}
            </li>
          ))}
        </ul>
      )}
      <span className="command-mark" aria-hidden="true">
        ›
      </span>
      <textarea
        ref={area}
        className="command-input"
        rows={1}
        value={text}
        disabled={disabled}
        aria-label="What do you do?"
        aria-controls={options.length ? listId : undefined}
        aria-autocomplete="list"
        placeholder="What do you do?   (/ for commands)"
        maxLength={2000}
        onChange={(e) => change(e.target.value)}
        onKeyDown={onKeyDown}
      />
      <button type="button" className="btn btn-primary command-send" disabled={disabled} onClick={submit}>
        Act
      </button>
    </div>
  );
}

export function Suggestions({ items, onPick }: { items: string[]; onPick: (text: string) => void }) {
  if (items.length === 0) return null;
  return (
    <div className="suggestions fade-in" aria-label="Suggestions">
      {items.map((s, i) => (
        <button key={s} type="button" className="suggestion" onClick={() => onPick(s)}>
          <kbd>{i + 1}</kbd>
          <span>{s}</span>
        </button>
      ))}
    </div>
  );
}
