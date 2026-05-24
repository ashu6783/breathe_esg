import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api.js";

const SOURCES = [
  { id: "sap", name: "SAP", hint: "Fuel & procurement export (semicolon CSV)" },
  { id: "utility", name: "Utility", hint: "Electricity portal export (CSV)" },
  { id: "travel", name: "Travel", hint: "Concur / Navan expenses (JSON)" },
];

export default function Upload() {
  const [source, setSource] = useState("sap");
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [err, setErr] = useState("");
  const nav = useNavigate();

  async function submit() {
    if (!file) return;
    setBusy(true);
    setErr("");
    setResult(null);
    try {
      const batch = await api.upload(source, file);
      setResult(batch);
    } catch (e) {
      setErr(e.data?.detail || e.message || "Upload failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="upload-card">
      <h1>Ingest a data file</h1>
      <p className="muted">
        Pick the source system, then choose the export file. The file is parsed, normalized,
        and validated on upload; nothing is approved automatically.
      </p>

      <div className="source-pick">
        {SOURCES.map((s) => (
          <button
            key={s.id}
            className={`source-opt ${source === s.id ? "sel" : ""}`}
            onClick={() => setSource(s.id)}
          >
            <strong>{s.name}</strong>
            <span>{s.hint}</span>
          </button>
        ))}
      </div>

      <input
        type="file"
        accept=".csv,.json,.txt,text/csv,application/json"
        onChange={(e) => { setFile(e.target.files[0]); setResult(null); }}
      />

      {err && <div className="error-text">{err}</div>}

      <div style={{ marginTop: 18 }}>
        <button className="primary" onClick={submit} disabled={busy || !file}>
          {busy ? "Ingesting…" : "Upload & ingest"}
        </button>
      </div>

      {result && (
        <div className="result-box">
          <strong>Ingested “{result.original_filename}”</strong>
          <div className="nums">
            <div><b>{result.rows_received}</b><span className="muted">received</span></div>
            <div><b>{result.rows_loaded}</b><span className="muted">loaded</span></div>
            <div><b style={{ color: "var(--block)" }}>{result.rows_failed}</b><span className="muted">failed to parse</span></div>
            <div><b style={{ color: "var(--flagged)" }}>{result.rows_flagged}</b><span className="muted">flagged</span></div>
          </div>
          {result.error_summary && <div className="muted" style={{ marginTop: 8, fontSize: 12 }}>{result.error_summary}</div>}
          <div style={{ marginTop: 14 }}>
            <button className="primary" onClick={() => nav("/")}>Review these rows →</button>
          </div>
        </div>
      )}
    </div>
  );
}
