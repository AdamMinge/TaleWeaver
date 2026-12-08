/** Small shared pieces of the Field journal look. */
import { useEffect, useRef, type ReactNode } from "react";

export function Bar({
  value,
  max,
  kind,
  label,
}: {
  value: number;
  max: number;
  kind: "hp" | "mp" | "xp";
  label?: string;
}) {
  const share = max > 0 ? Math.min(1, Math.max(0, value / max)) : 0;
  const low = kind === "hp" && max > 0 && share <= 0.25;
  return (
    <div
      className={`bar bar-${kind}${low ? " bar-low" : ""}`}
      role="meter"
      aria-label={label ?? kind.toUpperCase()}
      aria-valuenow={value}
      aria-valuemin={0}
      aria-valuemax={max}
    >
      <div className="bar-fill" style={{ width: `${Math.round(share * 100)}%` }} />
    </div>
  );
}

/** "21/30" → [21, 30]; anything else → null. */
export function fraction(text: string): [number, number] | null {
  const found = /^\s*(-?\d+)\s*\/\s*(\d+)\s*$/.exec(text);
  return found ? [Number(found[1]), Number(found[2])] : null;
}

/** "Mira of Talabheim" → "MT": a monogram where a portrait will one day go. */
export function initials(name: string): string {
  const words = name.split(/\s+/).filter((w) => /^\p{L}/u.test(w));
  const picked = words.length > 1 ? [words[0]!, words[words.length - 1]!] : words;
  return picked.map((w) => w[0]!.toUpperCase()).join("") || "?";
}

export function Sigil({ name, size = 40, foe = false }: { name: string; size?: number; foe?: boolean }) {
  return (
    <span
      className={`sigil${foe ? " sigil-foe" : ""}`}
      style={{ width: size, height: size, fontSize: Math.round(size * 0.36) }}
      aria-hidden="true"
    >
      {initials(name)}
    </span>
  );
}

/** Label/value rows the server computed; a row with an empty value is a heading. */
export function Rows({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="rows">
      {rows.map(([label, value], i) =>
        value === "" ? (
          <h4 key={i} className="rows-heading">
            {label}
          </h4>
        ) : (
          <Row key={i} label={label} value={value} />
        ),
      )}
    </dl>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="row">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

export function Box({
  title,
  aside,
  className = "",
  children,
}: {
  title?: ReactNode;
  aside?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section className={`box ${className}`}>
      {(title || aside) && (
        <div className="box-title">
          {title && <h3 className="label">{title}</h3>}
          {aside}
        </div>
      )}
      {children}
    </section>
  );
}

export function Keys({ keys }: { keys: [string, string][] }) {
  return (
    <div className="keys">
      {keys.map(([key, what]) => (
        <span key={key}>
          <kbd>{key}</kbd> {what}
        </span>
      ))}
    </div>
  );
}

const FOCUSABLE =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** A modal sheet: focus moves in and stays in, Esc asks to close, focus goes back after. */
export function Sheet({
  title,
  aside,
  onClose,
  footer,
  narrow = false,
  className = "",
  onKey,
  children,
}: {
  title: ReactNode;
  aside?: ReactNode;
  onClose?: () => void;
  footer?: ReactNode;
  narrow?: boolean;
  className?: string;
  onKey?: (event: React.KeyboardEvent) => void; // a screen's own keys; preventDefault() takes the key
  children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    const sheet = ref.current;
    if (sheet && !sheet.contains(document.activeElement)) {
      (sheet.querySelector<HTMLElement>("[data-autofocus]") ?? sheet).focus();
    }
    return () => before?.focus?.();
  }, []);
  const onKeyDown = (event: React.KeyboardEvent) => {
    onKey?.(event);
    if (event.defaultPrevented) return;
    if (event.key === "Escape" && closeRef.current) {
      event.stopPropagation();
      closeRef.current();
      return;
    }
    if (event.key !== "Tab" || !ref.current) return;
    const items = [...ref.current.querySelectorAll<HTMLElement>(FOCUSABLE)];
    if (items.length === 0) return;
    const first = items[0]!;
    const last = items[items.length - 1]!;
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };
  return (
    <div className="sheet-backdrop">
      <div
        ref={ref}
        className={`sheet${narrow ? " sheet-narrow" : ""} ${className}`}
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === "string" ? title : undefined}
        tabIndex={-1}
        onKeyDown={onKeyDown}
      >
        <header className="sheet-head">
          <h2 className="sheet-title">{title}</h2>
          {aside}
        </header>
        <div className="sheet-body">{children}</div>
        {footer && <footer className="sheet-foot">{footer}</footer>}
      </div>
    </div>
  );
}
