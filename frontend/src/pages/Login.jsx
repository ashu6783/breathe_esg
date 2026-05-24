import React, { useState } from "react";
import { api } from "../api.js";

export default function Login({ onLogin }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit() {
    setErr("");
    setBusy(true);
    try {
      const { token } = await api.login(username.trim(), password);
      if (!token) throw new Error("No token returned");
      onLogin(token);
    } catch (e) {
      setErr(e.status === 400 ? "Wrong username or password." : (e.message || "Login failed."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-wrap">
      <div className="login-card">
        <h1>Breathe ESG</h1>
        <p className="sub">Ingestion review console</p>

        <label htmlFor="u">Username</label>
        <input
          id="u"
          value={username}
          autoFocus
          onChange={(e) => setUsername(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && submit()}
        />

        <label htmlFor="p">Password</label>
        <input
          id="p"
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && submit()}
        />

        {err && <div className="banner err" style={{ marginTop: 14 }}>{err}</div>}

        <button className="primary" onClick={submit} disabled={busy || !username || !password}>
          {busy ? "Signing in…" : "Sign in"}
        </button>

        <div className="hint">
          Demo logins — analyst: <code>analyst / analyst12345</code><br />
          admin (can reopen locked rows): <code>admin / admin12345</code>
        </div>
      </div>
    </div>
  );
}
