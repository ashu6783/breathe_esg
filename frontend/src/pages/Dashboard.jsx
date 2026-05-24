import React, { useEffect, useState, useCallback } from "react";
import { api } from "../api.js";

const SOURCE_LABEL = { sap: "SAP", utility: "Utility", travel: "Travel" };
const STATUSES = ["", "pending", "flagged", "approved", "rejected"];

function fmtKg(n) {
  if (n === null || n === undefined) return "—";
  const v = Number(n);
  if (v >= 1000) return `${(v / 1000).toLocaleString(undefined, { maximumFractionDigits: 2 })} t`;
  return `${v.toLocaleString(undefined, { maximumFractionDigits: 2 })} kg`;
}

function StatusBadge({ status }) {
  return <span className={`badge ${status}`}>{status}</span>;
}

export default function Dashboard({ org }) {
  const [summary, setSummary] = useState(null);
  const [rows, setRows] = useState([]);
  const [count, setCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [filters, setFilters] = useState({ status: "", scope: "", source: "", flagged: "" });
  const [openId, setOpenId] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    setErr("");
    try {
      const params = {};
      Object.entries(filters).forEach(([k, v]) => { if (v) params[k] = v; });
      const [s, r] = await Promise.all([api.summary(), api.records(params)]);
      setSummary(s);
      setRows(r.results || r);
      setCount(r.count ?? (r.results ? r.results.length : r.length));
    } catch (e) {
      setErr(e.message || "Failed to load.");
    } finally {
      setLoading(false);
    }
  }, [filters]);

  useEffect(() => { load(); }, [load]);

  const c = summary?.counts;

  return (
    <div>
      {err && <div className="banner err">{err}</div>}

      <div className="tiles">
        <div className="tile">
          <div className="label">Total rows</div>
          <div className="value">{c?.total ?? "—"}</div>
        </div>
        <div className="tile">
          <div className="label">Pending</div>
          <div className="value">{c?.pending ?? "—"}</div>
        </div>
        <div className="tile">
          <div className="label">Flagged</div>
          <div className="value" style={{ color: "var(--flagged)" }}>{c?.flagged ?? "—"}</div>
        </div>
        <div className="tile accent">
          <div className="label">Approved</div>
          <div className="value">{c?.approved ?? "—"}</div>
        </div>
        <div className="tile">
          <div className="label">Approved emissions</div>
          <div className="value">
            {summary ? fmtKg(summary.approved_co2e_kg_total) : "—"}
            <small> CO₂e</small>
          </div>
        </div>
      </div>

      <div className="filters">
        <select value={filters.status} onChange={(e) => setFilters({ ...filters, status: e.target.value })}>
          {STATUSES.map((s) => <option key={s} value={s}>{s ? s[0].toUpperCase() + s.slice(1) : "All statuses"}</option>)}
        </select>
        <select value={filters.scope} onChange={(e) => setFilters({ ...filters, scope: e.target.value })}>
          <option value="">All scopes</option>
          <option value="1">Scope 1</option>
          <option value="2">Scope 2</option>
          <option value="3">Scope 3</option>
        </select>
        <select value={filters.source} onChange={(e) => setFilters({ ...filters, source: e.target.value })}>
          <option value="">All sources</option>
          <option value="sap">SAP</option>
          <option value="utility">Utility</option>
          <option value="travel">Travel</option>
        </select>
        <button
          className={filters.flagged === "true" ? "primary" : ""}
          onClick={() => setFilters({ ...filters, flagged: filters.flagged === "true" ? "" : "true" })}
        >
          {filters.flagged === "true" ? "✓ " : ""}Needs attention
        </button>
        <span className="spacer">{loading ? "Loading…" : `${count} row${count === 1 ? "" : "s"}`}</span>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Status</th>
              <th>Source</th>
              <th>Activity</th>
              <th>Scope</th>
              <th className="num">Quantity</th>
              <th className="num">CO₂e</th>
              <th>Period</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className="clickable" onClick={() => setOpenId(r.id)}>
                <td><StatusBadge status={r.status} />{r.is_edited && <span className="edited-tag">edited</span>}</td>
                <td>{SOURCE_LABEL[r.source_system] || r.source_system}</td>
                <td>
                  {r.activity_type}
                  {r.description && <div className="muted" style={{ fontSize: 12 }}>{r.description}</div>}
                  {r.flags?.map((f, i) => (
                    <div key={i} className={`flagline ${f.severity === "block" ? "block" : "warn"}`}>
                      <span className="dot" />{f.message}
                    </div>
                  ))}
                </td>
                <td><span className="badge scope">{r.scope}{r.ghg_category ? ` · ${r.ghg_category}` : ""}</span></td>
                <td className="num">{r.quantity ? `${Number(r.quantity).toLocaleString()} ${r.unit}` : "—"}</td>
                <td className="num">{fmtKg(r.co2e_kg)}</td>
                <td className="num muted">{r.period_start || "—"}{r.period_end && r.period_end !== r.period_start ? ` → ${r.period_end}` : ""}</td>
              </tr>
            ))}
            {!loading && rows.length === 0 && (
              <tr><td colSpan={7} className="empty">No rows match these filters.</td></tr>
            )}
          </tbody>
        </table>
      </div>

      {openId && (
        <RecordDrawer
          id={openId}
          onClose={() => setOpenId(null)}
          onChanged={() => { load(); }}
        />
      )}
    </div>
  );
}

function RecordDrawer({ id, onClose, onChanged }) {
  const [rec, setRec] = useState(null);
  const [audit, setAudit] = useState([]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [showEdit, setShowEdit] = useState(false);
  const [editQty, setEditQty] = useState("");
  const [editUnit, setEditUnit] = useState("");

  const refresh = useCallback(async () => {
    const [r, a] = await Promise.all([api.record(id), api.audit(id)]);
    setRec(r);
    setAudit(a);
    setEditQty(r.quantity ?? "");
    setEditUnit(r.unit ?? "");
  }, [id]);

  useEffect(() => { refresh(); }, [refresh]);

  async function run(fn) {
    setBusy(true);
    setErr("");
    try {
      await fn();
      await refresh();
      onChanged();
    } catch (e) {
      setErr(e.data?.detail || e.message || "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  if (!rec) {
    return (
      <>
        <div className="drawer-backdrop" onClick={onClose} />
        <div className="drawer"><p className="muted">Loading…</p></div>
      </>
    );
  }

  const blocking = rec.has_blocking_flag;
  const locked = rec.is_locked;

  return (
    <>
      <div className="drawer-backdrop" onClick={onClose} />
      <div className="drawer">
        <button className="ghost close" onClick={onClose}>Close ✕</button>
        <h2>{rec.activity_type} <StatusBadge status={rec.status} /></h2>
        <div className="muted">{SOURCE_LABEL[rec.source_system] || rec.source_system} · ref {rec.source_ref || "—"}</div>

        {err && <div className="banner err" style={{ marginTop: 14 }}>{err}</div>}

        <dl className="kv">
          <dt>Scope</dt><dd>{rec.scope}{rec.ghg_category ? ` · ${rec.ghg_category}` : ""}</dd>
          <dt>As received</dt><dd>{rec.quantity_original ?? "—"} {rec.unit_original || ""}</dd>
          <dt>Normalized</dt><dd>{rec.quantity ?? "—"} {rec.unit || ""}</dd>
          <dt>Region</dt><dd>{rec.region || "—"}</dd>
          <dt>Period</dt><dd>{rec.period_start || "—"}{rec.period_end ? ` → ${rec.period_end}` : ""}</dd>
          <dt>Emission factor</dt><dd>
            {rec.factor
              ? `${rec.factor.kgco2e_per_unit} kgCO₂e / ${rec.factor.canonical_unit} (${rec.factor.source}, ${rec.factor.region})`
              : "— none selected —"}
          </dd>
          <dt>CO₂e</dt><dd><strong>{fmtKg(rec.co2e_kg)}</strong></dd>
          {rec.is_edited && <><dt>Edited</dt><dd>{rec.edit_count}× (latest {rec.last_edited_at ? new Date(rec.last_edited_at).toLocaleString() : ""})</dd></>}
        </dl>

        {rec.flags?.length > 0 && (
          <>
            <div className="section-title">Flags</div>
            {rec.flags.map((f, i) => (
              <div key={i} className={`flagline ${f.severity === "block" ? "block" : "warn"}`}>
                <span className="dot" /><strong>{f.code}</strong> — {f.message} <span className="muted">({f.severity})</span>
              </div>
            ))}
            {blocking && <p className="muted" style={{ fontSize: 12, marginTop: 8 }}>Blocking flags must be resolved (edit the row) before it can be approved.</p>}
          </>
        )}

        <div className="actions-row">
          {!locked && (
            <button className="primary" disabled={busy || blocking} onClick={() => run(() => api.approve(rec.id))}>
              Approve &amp; lock
            </button>
          )}
          {!locked && (
            <button className="danger" disabled={busy} onClick={() => run(() => api.reject(rec.id, ""))}>
              Reject
            </button>
          )}
          {!locked && (
            <button disabled={busy} onClick={() => setShowEdit((v) => !v)}>
              {showEdit ? "Cancel edit" : "Correct values"}
            </button>
          )}
          {locked && (
            <button disabled={busy} onClick={() => run(() => api.reopen(rec.id))} title="Admin only">
              Reopen (admin)
            </button>
          )}
        </div>

        {showEdit && !locked && (
          <div className="editor">
            <div className="row">
              <div>
                <label>Quantity (normalized)</label>
                <input value={editQty} onChange={(e) => setEditQty(e.target.value)} style={{ width: 130 }} />
              </div>
              <div>
                <label>Unit</label>
                <input value={editUnit} onChange={(e) => setEditUnit(e.target.value)} style={{ width: 100 }} />
              </div>
              <button
                className="primary"
                disabled={busy}
                onClick={() => run(async () => {
                  await api.edit(rec.id, { quantity: editQty, unit: editUnit });
                  setShowEdit(false);
                })}
              >
                Save &amp; recompute
              </button>
            </div>
            <p className="muted" style={{ fontSize: 12, marginTop: 8 }}>
              The original source values are preserved; this records an auditable edit and re-runs the emissions math.
            </p>
          </div>
        )}

        <div className="section-title">Source of truth (raw, verbatim)</div>
        {rec.raw?.parse_error
          ? <div className="banner err">{rec.raw.parse_error}</div>
          : <pre className="raw-json">{JSON.stringify(rec.raw?.payload ?? {}, null, 2)}</pre>}

        <div className="section-title">Audit trail</div>
        {audit.length === 0 && <p className="muted">No events.</p>}
        {audit.map((ev) => (
          <div className="audit-event" key={ev.id}>
            <div><strong>{ev.action}</strong> {ev.actor ? `by ${ev.actor}` : ""}</div>
            <div className="when">{new Date(ev.created_at).toLocaleString()}</div>
            {ev.note && <div className="muted" style={{ fontSize: 12 }}>“{ev.note}”</div>}
          </div>
        ))}
      </div>
    </>
  );
}
