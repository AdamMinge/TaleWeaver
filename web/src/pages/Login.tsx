import { useState, type FormEvent } from "react";
import { api } from "../api/http";
import type { UserInfo } from "../protocol";
import { Alert, Wordmark, messageOf } from "./Frame";

export function Login({ onLoggedIn }: { onLoggedIn: (user: UserInfo) => void }) {
  const [invite, setInvite] = useState(false);
  const [code, setCode] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const user = invite
        ? await api.redeem(code.trim(), username.trim(), password)
        : await api.login(username.trim(), password);
      onLoggedIn(user);
    } catch (e) {
      setError(messageOf(e));
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <div className="login-card fade-in">
        <Wordmark />
        <p className="login-tagline">Every tale needs a teller. Yours is waiting.</p>
        <form className="login-form" onSubmit={submit}>
          {invite && (
            <label className="field">
              <span className="label">Invite code</span>
              <input
                className="input"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                autoComplete="off"
                required
                autoFocus
              />
            </label>
          )}
          <label className="field">
            <span className="label">Username</span>
            <input
              className="input"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              required
              autoFocus={!invite}
            />
          </label>
          <label className="field">
            <span className="label">Password</span>
            <input
              className="input"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={invite ? "new-password" : "current-password"}
              required
            />
          </label>
          <Alert text={error} />
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {invite ? "Join" : "Enter"}
          </button>
        </form>
        <button
          type="button"
          className="btn btn-quiet btn-small login-switch"
          onClick={() => {
            setInvite(!invite);
            setError("");
          }}
        >
          {invite ? "I already have an account" : "I have an invite"}
        </button>
      </div>
    </div>
  );
}
