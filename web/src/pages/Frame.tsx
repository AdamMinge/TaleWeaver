/** The journal's cover: the wordmark, who is signed in, and the page itself. */
import type { ReactNode } from "react";
import type { UserInfo } from "../protocol";
import "./pages.css";

export function Wordmark({ small = false }: { small?: boolean }) {
  return (
    <div className={`wordmark${small ? " wordmark-small" : ""}`}>
      <span className="wordmark-rule" aria-hidden="true" />
      <span className="wordmark-text">TaleWeaver</span>
      <span className="wordmark-rule" aria-hidden="true" />
    </div>
  );
}

export function PageFrame({
  user,
  onLogout,
  alert = "",
  children,
}: {
  user?: UserInfo;
  onLogout?: () => void;
  alert?: string;
  children: ReactNode;
}) {
  return (
    <div className="page">
      <header className="page-head">
        <Wordmark small />
        {user && (
          <div className="page-user">
            <span className="muted">
              {user.username}
              {user.role === "admin" ? " · admin" : ""}
            </span>
            {onLogout && (
              <button type="button" className="btn btn-quiet btn-small" onClick={onLogout}>
                Log out
              </button>
            )}
          </div>
        )}
      </header>
      <main className="page-body">
        <Alert text={alert} />
        {children}
      </main>
    </div>
  );
}

export function Alert({ text }: { text: string }) {
  return text ? (
    <p role="alert" className="error-line">
      {text}
    </p>
  ) : null;
}

export function messageOf(error: unknown, fallback = "Something went wrong."): string {
  return error instanceof Error && error.message ? error.message : fallback;
}
